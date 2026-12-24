import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import sessionmaker

from app.adapters.persistence.repositories.dashboards import PgDashboardRepository
from app.adapters.persistence.repositories.pins import PgPinRepository
from app.adapters.persistence.repositories.runs import PgRunRepository

from app.api import support
from app.api.dashboard_changes import DashboardChanges, PgChangeListener
from tests.test_card_api import B
from tests.test_dashboards_api import DashboardApiCase, card, one_tab

D = f"{B}/dashboards"
PG_URL = os.environ.get("TEST_POSTGRES_URL", "")


def frames(body: str) -> list[tuple[str, dict[str, Any]]]:
    found = []
    for block in body.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":") and ": " in line)
        if "event" in fields:
            found.append((fields["event"], json.loads(fields["data"])))
    return found


class TestChangeHub(unittest.TestCase):
    def test_a_change_wakes_the_watchers_of_its_workspace_only(self) -> None:
        changes = DashboardChanges()

        async def watch() -> tuple[bool, bool]:
            with changes.watching("ws1") as mine, changes.watching("ws2") as other:
                threading.Thread(target=changes.notify, args=("ws1",)).start()
                await asyncio.wait_for(mine.wait(), 2)
                return mine.is_set(), other.is_set()

        self.assertEqual(asyncio.run(watch()), (True, False))
        changes.notify("ws1")


class TestFollowingADashboard(DashboardApiCase):
    def follow(self, dashboard: dict[str, Any], change: Any, *, after: float = 0.3, lasting: float = 1.5) -> tuple[str, float]:
        timer = threading.Timer(after, change)
        started = time.monotonic()
        with patch.object(support, "SSE_HEARTBEAT_SECONDS", 30.0), patch.object(support, "SSE_MAX_STREAM_SECONDS", lasting):
            timer.start()
            res = self.client.get(f"{D}/{dashboard['dashboard_id']}/events")
        timer.join()
        self.assertEqual((res.status_code, res.headers["content-type"].split(";")[0]), (200, "text/event-stream"))
        return res.text, time.monotonic() - started

    def notified(self, change: Any) -> Any:
        def made() -> None:
            change()
            self.app.state.api_context.dashboard_changes.notify("ws1")

        return made

    def test_a_card_that_changes_is_named_as_soon_as_the_change_is_told(self) -> None:
        pin = self.pin_to(self.answer()).json()
        renamed = self.notified(lambda: self.app.state.repo_pins.update_pin_state("ws1", pin["pin_id"], {"title": "Renamed"}))
        body, _ = self.follow(self.default(), renamed)
        self.assertTrue(body.startswith("retry: 3000"))
        self.assertEqual(frames(body), [("pins", {"changed": [pin["pin_id"]], "removed": []})])
        self.assertLess(body.index("event: pins"), body.index(": heartbeat"))
        only = self.client.get(f"{B}/pins", params={"dashboard_id": "default", "pin_ids": [pin["pin_id"]]}).json()["pins"]
        self.assertEqual([p["title"] for p in only], ["Renamed"])

    def test_nothing_is_sent_for_another_workspace_or_an_unchanged_dashboard(self) -> None:
        self.pin_to(self.answer())
        body, _ = self.follow(self.default(), lambda: self.app.state.api_context.dashboard_changes.notify("ws1"))
        self.assertEqual(frames(body), [])

    def test_a_saved_arrangement_and_a_card_taken_off_are_both_told(self) -> None:
        run_id = self.answer()
        kept, gone = self.pin_to(run_id).json(), self.pin_to(run_id, part=self.charts(run_id)[0]["evidence_id"]).json()
        dashboard = self.default()
        saved = self.notified(lambda: self.save(dashboard, one_tab(card(kept["pin_id"])), removed_pin_ids=[gone["pin_id"]]))
        body, _ = self.follow(dashboard, saved)
        self.assertEqual(frames(body), [("dashboard", {"layout_version": 2}), ("pins", {"changed": [], "removed": [gone["pin_id"]]})])

    def test_a_deleted_dashboard_ends_the_stream(self) -> None:
        sales = self.create("Sales")
        deleted = self.notified(lambda: self.client.delete(f"{D}/{sales['dashboard_id']}"))
        body, took = self.follow(sales, deleted, lasting=20)
        self.assertEqual(frames(body), [("gone", {})])
        self.assertLess(took, 10)
        self.assertEqual(self.client.get(f"{D}/{sales['dashboard_id']}/events").status_code, 404)

    def test_a_card_built_after_the_list_is_told_when_it_is_ready(self) -> None:
        run_id = self.answer()
        parts = [{"part": chart["evidence_id"], "title": chart["title"]} for chart in self.charts(run_id)]
        made = self.client.post(D, json={"name": "From chat", "from_answer": {"run_id": run_id, "cards": parts}}).json()
        body, _ = self.follow(made, lambda: self.client.get(f"{B}/pins", params={"dashboard_id": made["dashboard_id"]}), lasting=6.0)
        told = frames(body)
        self.assertTrue(told and all(event == "pins" for event, _ in told), body)
        self.assertEqual(sorted({pin_id for _, data in told for pin_id in data["changed"]}), sorted(p["pin_id"] for p in self.pins_on(made)))

    def test_a_run_finishing_in_this_process_wakes_the_stream(self) -> None:
        pin = self.pin_to(self.answer()).json()
        context = self.app.state.api_context

        def finished() -> None:
            self.app.state.repo_pins.update_pin_state("ws1", pin["pin_id"], {"latest_run_id": pin["run_id"]})
            context.publish_api_event(pin["run_id"], "run.finished", {"status": "completed"})

        body, _ = self.follow(self.default(), finished)
        self.assertEqual(frames(body), [("pins", {"changed": [pin["pin_id"]], "removed": []})])


@unittest.skipUnless(PG_URL, "set TEST_POSTGRES_URL to run against a real PostgreSQL")
class TestChangesFromAnyProcess(unittest.TestCase):
    def setUp(self) -> None:
        self.name = f"stitch_changes_{uuid.uuid4().hex[:8]}"
        self.admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        with self.admin.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {self.name}"))
        self.url = make_url(PG_URL).set(database=self.name)
        env = {**os.environ, "DATABASE_URL": self.url.render_as_string(hide_password=False)}
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=Path(__file__).parents[1], env=env, check=True, capture_output=True)
        self.engine = create_engine(self.url)

    def tearDown(self) -> None:
        self.engine.dispose()
        with self.admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {self.name} WITH (FORCE)"))
        self.admin.dispose()

    def test_a_write_from_another_connection_reaches_the_listener(self) -> None:
        changes = DashboardChanges()
        listener = PgChangeListener(self.url.set(drivername="postgresql").render_as_string(hide_password=False), changes)
        sf = sessionmaker(bind=self.engine)
        runs, dashboards, pins = PgRunRepository(sf), PgDashboardRepository(sf), PgPinRepository(sf)
        writes = {
            "a run is asked": lambda: runs.create_run(run_id="run_1", workspace_id="ws_pg", conversation_id="c1", mode="quick", status="queued", question="q"),
            "the run finishes": lambda: self._execute("UPDATE runs SET status = 'completed' WHERE run_id = 'run_1'"),
            "the run is touched": lambda: self._execute("UPDATE runs SET question = 'q2' WHERE run_id = 'run_1'"),
            "a dashboard is made": lambda: dashboards.create_dashboard("ws_pg", "Sales"),
            "a pin is made": lambda: pins.create_pin("pin_1", "ws_pg", "Sales", "q", "run_1"),
        }

        async def listen() -> dict[str, bool]:
            await listener.start()
            woken = {}
            try:
                with changes.watching("ws_pg") as mine:
                    await asyncio.sleep(0.5)
                    for what, write in writes.items():
                        mine.clear()
                        write()
                        try:
                            await asyncio.wait_for(mine.wait(), 2)
                            woken[what] = True
                        except TimeoutError:
                            woken[what] = False
            finally:
                await listener.stop()
            return woken

        told = asyncio.run(listen())
        self.assertEqual(
            told, {"a run is asked": False, "the run finishes": True, "the run is touched": False, "a dashboard is made": True, "a pin is made": True}
        )

    def _execute(self, statement: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(text(statement))


if __name__ == "__main__":
    unittest.main()
