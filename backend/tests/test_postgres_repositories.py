import os
import subprocess
import sys
import threading
import unittest
import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import sessionmaker

from app.adapters.persistence.orm_models import Base
from app.adapters.persistence.repositories.budgets import PgBudgetLedger
from app.adapters.persistence.repositories.cards import PgCardRepository
from app.adapters.persistence.repositories.dashboards import PgDashboardRepository
from app.adapters.persistence.repositories.pins import PgPinRepository
from app.adapters.persistence.repositories.runs import PgRunRepository
from app.adapters.persistence.repositories.tool_executions import PgToolExecutionLedger
from app.adapters.persistence.repositories.workspace_settings import PgWorkspaceSettings
from app.application.ports.tools import ToolExecution
from app.domain.errors import ValidationError, VersionConflictError

PG_URL = os.environ.get("TEST_POSTGRES_URL", "")


@unittest.skipUnless(PG_URL, "set TEST_POSTGRES_URL to run against a real PostgreSQL")
class TestRepositoriesOnPostgres(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        engine = create_engine(PG_URL)
        Base.metadata.create_all(engine)
        cls.sf = sessionmaker(bind=engine)

    def _run(self) -> str:
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        PgRunRepository(self.sf).create_run(run_id=run_id, workspace_id="ws_pg", conversation_id=f"c_{run_id}", mode="quick", status="queued", question="q")
        return run_id

    def test_tool_execution_ledger_round_trip(self) -> None:
        run_id = self._run()
        ledger = PgToolExecutionLedger(self.sf)
        ledger.record(ToolExecution("tex_" + uuid.uuid4().hex[:12], run_id, "t1", "run_query_ir", "1", "abc", "failed", "TIMEOUT", 15000, None))
        (row,) = ledger.list_for_runs([run_id])
        self.assertEqual((row.status, row.error_code, row.duration_ms), ("failed", "TIMEOUT", 15000))
        self.assertIsNotNone(row.created_at.tzinfo)

    def test_runs_sharing_a_timestamp_page_by_run_id(self) -> None:
        from app.adapters.persistence.orm_models import RunRow

        repo = PgRunRepository(self.sf)
        ws = f"ws_{uuid.uuid4().hex[:8]}"
        ids = [f"run_{uuid.uuid4().hex[:12]}" for _ in range(3)]
        for run_id in ids:
            repo.create_run(run_id=run_id, workspace_id=ws, conversation_id=f"c_{run_id}", mode="quick", status="queued", question="q")
        with self.sf() as db, db.begin():
            same = db.get(RunRow, ids[0]).created_at
            for run_id in ids[1:]:
                db.get(RunRow, run_id).created_at = same
        first = repo.list_runs(ws, limit=1)[0]
        rest = repo.list_runs(ws, before=same, before_run_id=first["run_id"])
        self.assertEqual(sorted([first["run_id"], *(r["run_id"] for r in rest)]), sorted(ids))

    def test_workspace_timezone(self) -> None:
        settings = PgWorkspaceSettings(self.sf)
        ws = f"ws_{uuid.uuid4().hex[:8]}"
        self.assertEqual(settings.get_business_timezone(ws), "UTC")
        self.assertEqual(settings.set_business_timezone(ws, "Asia/Kolkata"), "Asia/Kolkata")
        self.assertEqual(settings.get_business_timezone(ws), "Asia/Kolkata")
        with self.assertRaises(ValidationError):
            settings.set_business_timezone(ws, "Nowhere/Land")

    def _all_at_once(self, count: int, work) -> list:
        together, done = threading.Barrier(count), []

        def run() -> None:
            together.wait()
            try:
                done.append(work())
            except VersionConflictError as exc:
                done.append(exc)

        threads = [threading.Thread(target=run) for _ in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return done

    def test_a_workspace_gets_one_default_dashboard(self) -> None:
        ws, dashboards = f"ws_{uuid.uuid4().hex[:8]}", PgDashboardRepository(self.sf)
        found = self._all_at_once(4, lambda: dashboards.list_dashboards(ws))
        self.assertEqual(len({d["dashboard_id"] for listed in found for d in listed}), 1)
        self.assertEqual(len(dashboards.list_dashboards(ws)), 1)

    def test_only_one_of_two_edits_made_at_once_is_saved(self) -> None:
        dashboards = PgDashboardRepository(self.sf)
        made = dashboards.create_dashboard("ws_pg", f"Sales {uuid.uuid4().hex[:6]}")
        layout = {"tabs": [{"tab_id": "t", "name": "", "sections": [{"section_id": "s", "title": "", "collapsed": False, "items": []}]}]}
        found = self._all_at_once(2, lambda: dashboards.save_layout("ws_pg", made["dashboard_id"], 1, layout))
        self.assertEqual(sorted(type(item).__name__ for item in found), ["VersionConflictError", "dict"])
        saved = dashboards.get_dashboard("ws_pg", made["dashboard_id"])
        self.assertEqual((saved["layout"], saved["layout_version"]), (layout, 2))
        restored = dashboards.restore_version("ws_pg", made["dashboard_id"], 1, 2)
        self.assertEqual((restored["layout"], [v["version"] for v in dashboards.list_versions("ws_pg", made["dashboard_id"])]), (None, [2, 1]))

    def test_another_dashboard_can_become_the_default(self) -> None:
        ws, dashboards = f"ws_{uuid.uuid4().hex[:8]}", PgDashboardRepository(self.sf)
        first, second = dashboards.get_dashboard(ws, "default"), dashboards.create_dashboard(ws, "Sales")
        dashboards.update_dashboard(ws, second["dashboard_id"], {"is_default": True})
        self.assertEqual(dashboards.get_dashboard(ws, "default")["dashboard_id"], second["dashboard_id"])
        self.assertTrue(dashboards.delete_dashboard(ws, first["dashboard_id"]))

    def test_a_pin_gets_one_card_which_keeps_its_results(self) -> None:
        run_id, pin_id = self._run(), f"pin_{uuid.uuid4().hex[:10]}"
        pins, cards = PgPinRepository(self.sf), PgCardRepository(self.sf)
        pins.create_pin(pin_id=pin_id, workspace_id="ws_pg", title="t", question_text="q", run_id=run_id)
        together = threading.Barrier(4)
        built: list[str] = []

        def build() -> None:
            together.wait()
            card = cards.save_card(workspace_id="ws_pg", pin_id=pin_id, run_id=run_id, source_id="src", spec={"queries": []})
            built.append(card["card_id"])

        threads = [threading.Thread(target=build) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((len(built), len(set(built))), (4, 1))

        card = cards.get_card("ws_pg", built[0])
        kept = {"snapshot_id": "snap", "trigger": "manual", "result": {"headline": None}, "result_hash": "h", "duration_ms": 1}
        first, second = (cards.add_result(card, evidence=[{"evidence_id": name}], **kept) for name in ("ev_1", "ev_2"))
        listed = cards.list_results("ws_pg", card["card_id"], 10)
        self.assertEqual([r["result_id"] for r in listed], [second["result_id"], first["result_id"]])
        self.assertEqual(cards.get_evidence("ws_pg", card["card_id"], first["result_id"]), [{"evidence_id": "ev_1"}])
        self.assertEqual(cards.get_card("ws_pg", card["card_id"])["result"]["result_id"], second["result_id"])
        self.assertTrue(cards.update_spec(card["card_id"], card["spec_version"], {"queries": [], "edited": True}))
        self.assertFalse(cards.update_spec(card["card_id"], card["spec_version"], {"queries": []}))
        self.assertIsNone(cards.add_result(card, evidence=[], **kept))
        self.assertTrue(pins.delete_pin("ws_pg", pin_id))
        self.assertIsNone(cards.get_card("ws_pg", card["card_id"]))
        self.assertEqual(cards.list_results("ws_pg", card["card_id"], 10), [])

    def test_budget_release_and_ceiling(self) -> None:
        run_id = self._run()
        ledger = PgBudgetLedger(self.sf)
        failed = ledger.reserve(run_id, "op1", "a1", 4000, Decimal("1.50"), False, Decimal("2.00"))
        ledger.release_unresolved(failed.reservation_id, "timeout")
        ledger.reserve(run_id, "op2", "a2", 4000, Decimal("1.50"), False, Decimal("2.00"))
        totals = ledger.get_run_totals(run_id)
        self.assertEqual((totals["total_tokens"], Decimal(str(totals["total_cost_usd"])), totals["incomplete"]), (4000, Decimal("1.50"), True))

    def test_parallel_reservations_cannot_overdraw_the_token_budget(self) -> None:
        import threading

        from app.domain.errors import BudgetExhaustedError
        from app.domain.limits import QUICK_BUDGET_LIMITS

        run_id = self._run()
        ledger = PgBudgetLedger(self.sf)
        limit = QUICK_BUDGET_LIMITS.total_tokens - QUICK_BUDGET_LIMITS.finalization_reserve_tokens
        size = limit // 3 + 1
        granted: list[int] = []
        lock = threading.Lock()

        def take(i: int) -> None:
            try:
                ledger.reserve(run_id, f"op{i}", f"a{i}", size, None, False, None)
            except BudgetExhaustedError:
                return
            with lock:
                granted.append(i)

        threads = [threading.Thread(target=take, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(granted), 2)
        self.assertLessEqual(int(str(ledger.get_run_totals(run_id)["total_tokens"])), limit)

    def test_parallel_runs_with_one_idempotency_key_create_one_run(self) -> None:
        import threading

        from app.domain.errors import IdempotencyKeyTaken

        repo = PgRunRepository(self.sf)
        key = uuid.uuid4().hex
        workspace = f"ws_{uuid.uuid4().hex[:8]}"
        barrier = threading.Barrier(4)
        created: list[str] = []
        taken: list[str] = []
        lock = threading.Lock()

        def create(i: int) -> None:
            run_id = f"run_{uuid.uuid4().hex[:12]}"
            barrier.wait()
            try:
                repo.create_run(
                    run_id=run_id, workspace_id=workspace, conversation_id=f"c_{run_id}", mode="quick", status="queued",
                    question="q", idempotency_key=key, payload_hash="h", response={"run_id": run_id},
                )
            except IdempotencyKeyTaken:
                with lock:
                    taken.append(run_id)
                return
            with lock:
                created.append(run_id)

        threads = [threading.Thread(target=create, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((len(created), len(taken)), (1, 3))
        self.assertEqual([r["run_id"] for r in repo.list_runs(workspace, limit=10)], created)
        self.assertEqual(repo.get_idempotent_response(key, 24), ("h", 202, {"run_id": created[0]}))


@unittest.skipUnless(PG_URL, "set TEST_POSTGRES_URL to run against a real PostgreSQL")
class TestDashboardsMigration(unittest.TestCase):
    def setUp(self) -> None:
        self.name = f"stitch_migration_{uuid.uuid4().hex[:8]}"
        self.admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        self._execute(f"CREATE DATABASE {self.name}")
        self.url = make_url(PG_URL).set(database=self.name).render_as_string(hide_password=False)
        self.engine = create_engine(self.url)
        self.sf = sessionmaker(bind=self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self._execute(f"DROP DATABASE {self.name} WITH (FORCE)")
        self.admin.dispose()

    def _execute(self, statement: str) -> None:
        with self.admin.connect() as connection:
            connection.execute(text(statement))

    def _migrate(self, direction: str, revision: str) -> None:
        env = {**os.environ, "DATABASE_URL": self.url}
        subprocess.run(
            [sys.executable, "-m", "alembic", direction, revision], cwd=Path(__file__).parents[1], env=env, check=True, capture_output=True
        )

    def _pin_ids(self) -> list[str]:
        with self.engine.connect() as connection:
            return list(connection.scalars(text("SELECT pin_id FROM pins ORDER BY created_at DESC")))

    def test_pins_keep_their_order_on_a_default_dashboard(self) -> None:
        self._migrate("upgrade", "0019_dashboard_cards")
        runs = PgRunRepository(self.sf)
        for i, ws in enumerate(["ws_a", "ws_b", "ws_a", "ws_a"]):
            runs.create_run(run_id=f"run_{i}", workspace_id=ws, conversation_id=f"c_{i}", mode="quick", status="completed", question="q")
        with self.engine.begin() as connection:
            for i, ws in enumerate(["ws_a", "ws_b", "ws_a", "ws_a"]):
                connection.execute(
                    text(
                        "INSERT INTO pins (pin_id, workspace_id, title, question_text, run_id, version, artifact_json, created_at) "
                        "VALUES (:pin, :ws, 't', 'q', :run, 1, '{\"schedule\": \"daily\"}', now() + make_interval(mins => :i))"
                    ),
                    {"pin": f"pin_{i}", "ws": ws, "run": f"run_{i}", "i": i * 7 % 4},
                )
        before = self._pin_ids()

        self._migrate("upgrade", "head")
        self.assertEqual(self._pin_ids(), before)
        dashboards, pins = PgDashboardRepository(self.sf), PgPinRepository(self.sf)
        for ws in ("ws_a", "ws_b"):
            (only,) = dashboards.list_dashboards(ws)
            on_it = [pin["pin_id"] for pin in pins.list_pins(ws, only["dashboard_id"])]
            self.assertEqual((only["name"], only["is_default"]), ("Dashboard", True))
            self.assertEqual(on_it, [pin["pin_id"] for pin in pins.list_pins(ws)])
            self.assertEqual(on_it, [pin_id for pin_id in before if (pin_id == "pin_1") == (ws == "ws_b")])
        self.assertEqual({pin["schedule"] for pin in pins.list_pins("ws_a")}, {"daily"})

        sales = dashboards.create_dashboard("ws_a", "Sales")
        pins.create_pin("pin_again", "ws_a", "t", "q", "run_0", dashboard_id=sales["dashboard_id"])
        pins.create_pin("pin_part", "ws_a", "t", "q", "run_0", part="ev_1")
        PgCardRepository(self.sf).save_card(workspace_id="ws_a", pin_id="pin_part", run_id="run_0", source_id="s", spec=None)
        self._migrate("downgrade", "0019_dashboard_cards")
        self.assertEqual(self._pin_ids(), before)
        self._migrate("upgrade", "head")
        self.assertEqual(self._pin_ids(), before)


if __name__ == "__main__":
    unittest.main()
