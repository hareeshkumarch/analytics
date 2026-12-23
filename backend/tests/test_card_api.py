import asyncio
import base64
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.adapters.persistence.orm_models import CardResultRow, DashboardCardRow
from app.api.main import create_app
from app.bootstrap.container import build_container
from tests.support import hold_runs_in_queue, save_answered_run

B = "/api/v1/workspaces/ws1"
SALES = {"alias": "net_sales", "func": "sum", "field_id": "amount"}
BY_REGION = {"operation": "aggregate", "purpose": "Net sales by region", "table_id": "orders", "metrics": [SALES], "group_by": ["region"]}
TOTAL = {"operation": "aggregate", "purpose": "Net sales", "table_id": "orders", "metrics": [SALES]}


def order_rows(until: date, amount: int, days: int = 120) -> str:
    dates = [until - timedelta(days=i) for i in range(days)]
    rows = [f"{100 + i},{day},{region},{amount}" for i, day in enumerate(dates) for region in ("north", "south")]
    return "\n".join(["order_id,order_date,region,amount", *rows]) + "\n"


class CardApiCase(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.app = hold_runs_in_queue(create_app(build_container(artifact_root=self._td.name)))
        self.client = TestClient(self.app)
        self.today = datetime.now(timezone.utc).date()

    def tearDown(self) -> None:
        self._td.cleanup()

    def publish(self, rows: str, approve: bool = True) -> dict[str, Any]:
        config = {"format": "csv", "table_name": "orders", "raw_base64": base64.b64encode(rows.encode()).decode("ascii")}
        res = self.client.post(f"{B}/connectors/extract", json={"family": "uploaded_file", "config": config, "selected_tables": ["orders"]}).json()
        if approve:
            self.approve(res)
        return res

    def approve(self, published: dict[str, Any]) -> dict[str, Any]:
        url = f"{B}/semantics/{published['snapshot']['snapshot_id']}/approve"
        return self.client.post(url, json={"expected_version": published["semantics"]["version"]}).json()

    def pin(self, snapshot: dict[str, Any], question: str, calls: list[dict[str, Any]], markdown: str, **changes: Any) -> dict[str, Any]:
        run_id = save_answered_run(self.app, snapshot["snapshot"]["snapshot_id"], question, calls, markdown)
        res = self.client.post(f"{B}/pins", json={"title": question, "question_text": question, "run_id": run_id})
        self.assertEqual(res.status_code, 201, res.text)
        pin = res.json()
        return self.client.patch(f"{B}/pins/{pin['pin_id']}", json=changes).json() if changes else pin

    def total_pin(self, amount: int = 10, **changes: Any) -> dict[str, Any]:
        published = self.publish(order_rows(self.today, amount))
        return self.pin(published, "What are net sales?", [TOTAL, BY_REGION], "Net sales are **{0:net_sales|0|,.0f}** {0} {1}.", **changes)

    def listed(self, pin: dict[str, Any]) -> dict[str, Any]:
        first = next(p for p in self.client.get(f"{B}/pins").json()["pins"] if p["pin_id"] == pin["pin_id"])
        if not first["card_building"]:
            return first
        return next(p for p in self.client.get(f"{B}/pins").json()["pins"] if p["pin_id"] == pin["pin_id"])

    def refresh(self, pin: dict[str, Any], **body: Any) -> Any:
        return self.client.post(f"{B}/pins/{pin['pin_id']}/refresh", json=body or None)

    def results(self, pin: dict[str, Any]) -> list[dict[str, Any]]:
        return self.client.get(f"{B}/cards/{pin['card']['card_id']}/results").json()["results"]

    def run_count(self) -> int:
        return len(self.client.get(f"{B}/runs").json()["runs"])


class TestRerunsWithoutTheAi(CardApiCase):
    def test_pinning_an_answer_keeps_its_queries_and_figures(self) -> None:
        pin = self.total_pin()
        card = pin["card"]
        self.assertTrue(card["repeatable"])
        self.assertEqual((card["result"]["trigger"], card["result"]["headline"]["text"], pin["headline_value"]), ("pin", "2,400", 2400.0))
        for item in (card["result"]["headline"], card["result"]["charts"][0]):
            url = f"{B}/cards/{card['card_id']}/results/{card['result']['result_id']}/evidence/{item['evidence_id']}"
            evidence = self.client.get(url).json()
            self.assertIn("SELECT", evidence["sql"])
            self.assertTrue(evidence["rows"])
        self.assertEqual(self.client.get(url.replace(item["evidence_id"], "ev_000000000000")).status_code, 404)
        again = self.client.post(f"{B}/pins", json={"title": "t", "question_text": "q", "run_id": pin["run_id"]}).json()
        self.assertEqual(again["card"]["card_id"], card["card_id"])

    def test_a_rerun_uses_the_newest_data_and_creates_no_run(self) -> None:
        pin = self.total_pin(alert={"direction": "above", "value": 3000})
        self.assertFalse(pin["alert_triggered"])
        newest = self.publish(order_rows(self.today, 20))["snapshot"]
        self.assertEqual(self.listed(pin)["newer_version"], 2)
        runs = self.run_count()
        with patch.dict(os.environ, {"WORKSPACE_DAILY_RUN_LIMIT": "1"}):
            res = self.refresh(pin)
        self.assertEqual(res.status_code, 202, res.text)
        self.assertEqual(res.json(), {"pin_id": pin["pin_id"], "refresh_run_id": None, "status": "completed", "already_running": False})
        shown = self.listed(pin)
        self.assertEqual((shown["headline_value"], shown["card"]["result"]["headline"]["text"]), (4800.0, "4,800"))
        self.assertEqual((shown["snapshot"]["snapshot_id"], shown["newer_version"], shown["alert_triggered"]), (newest["snapshot_id"], None, True))
        self.assertEqual((shown["latest_run_id"], self.run_count()), (None, runs))
        self.assertEqual([r["trigger"] for r in self.results(pin)], ["manual", "pin"])

    def test_a_scheduled_rerun_is_free_and_not_counted(self) -> None:
        pin = self.total_pin(schedule="daily")
        self.publish(order_rows(self.today, 20))
        runs = self.run_count()
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        self.app.state.repo_pins.update_pin_state("ws1", pin["pin_id"], {"next_run_at": past})
        with patch.dict(os.environ, {"WORKSPACE_DAILY_RUN_LIMIT": "1"}):
            self.assertEqual(asyncio.run(self.app.state.api_context.run_due_pins()), [pin["pin_id"]])
        self.assertEqual([r["trigger"] for r in self.results(pin)], ["schedule", "pin"])
        self.assertEqual((self.listed(pin)["headline_value"], self.run_count()), (4800.0, runs))

    def test_approving_newer_data_reruns_opted_in_cards(self) -> None:
        pin = self.total_pin(auto_refresh=True)
        newest = self.publish(order_rows(self.today, 30), approve=False)
        self.assertEqual(self.approve(newest)["refreshed_pin_ids"], [pin["pin_id"]])
        self.assertEqual([r["trigger"] for r in self.results(pin)], ["new_data", "pin"])
        self.assertEqual(self.listed(pin)["headline_value"], 7200.0)
        self.assertEqual(self.run_count(), 1)

    def test_a_batch_reruns_cards_and_asks_only_what_has_no_saved_queries(self) -> None:
        first = self.total_pin()
        snapshot_id = first["snapshot"]["snapshot_id"]
        old = self.app.state.repo_runs.create_run(
            run_id="run_old", workspace_id="ws1", conversation_id="c", mode="quick", status="completed", question="Old?", snapshot_id=snapshot_id
        )
        legacy = self.client.post(f"{B}/pins", json={"title": "Old", "question_text": "Old?", "run_id": old["run_id"]}).json()
        self.assertEqual((legacy["card"]["repeatable"], legacy["card"]["result"]), (False, None))
        self.publish(order_rows(self.today, 20))
        done = self.client.post(f"{B}/pins/refresh", json={}).json()
        self.assertEqual(done["failed"], [])
        self.assertEqual({r["pin_id"]: r["refresh_run_id"] is None for r in done["refreshed"]}, {first["pin_id"]: True, legacy["pin_id"]: False})
        self.assertEqual(self.client.post(f"{B}/cards/{legacy['card']['card_id']}/execute").status_code, 409)
        self.assertIsNone(self.listed(legacy)["card"]["error"])

    def test_executing_a_card_twice_gives_the_same_hash(self) -> None:
        card_id = self.total_pin()["card"]["card_id"]
        first, second = (self.client.post(f"{B}/cards/{card_id}/execute").json() for _ in range(2))
        self.assertEqual(first["result_hash"], second["result_hash"])
        self.assertNotEqual(first["result_id"], second["result_id"])

    def test_a_filtered_look_is_not_kept(self) -> None:
        pin = self.total_pin()
        url = f"{B}/cards/{pin['card']['card_id']}/execute"
        seen = self.client.post(url, json={"filters": [{"field_id": "region", "op": "eq", "value": "north"}]}).json()
        self.assertEqual((seen["headline"]["text"], seen["trigger"], seen["unfiltered"]), ("1,200", "preview", []))
        self.assertIn("SELECT", seen["evidence"][0]["sql"])
        ignored = self.client.post(url, json={"filters": [{"field_id": "country", "op": "eq", "value": "IN"}]}).json()
        self.assertEqual((ignored["headline"]["text"], ignored["unfiltered"]), ("2,400", ["q1", "q2"]))
        self.assertEqual(len(self.results(pin)), 1)
        self.assertEqual(self.listed(pin)["headline_value"], 2400.0)


class TestRefusalsAndAskingAgain(CardApiCase):
    def test_a_vanished_column_is_explained_and_the_question_can_be_asked_again(self) -> None:
        pin = self.total_pin()
        self.publish(order_rows(self.today, 20).replace("amount", "gross", 1))
        refused = self.refresh(pin)
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(refused.json()["code"], "card_refused")
        self.assertEqual(refused.json()["message"], "Couldn't re-run: column `amount` is no longer in `orders`.")
        shown = self.listed(pin)
        self.assertEqual((shown["card"]["error"], shown["headline_value"]), (refused.json()["message"], 2400.0))
        failed = self.client.post(f"{B}/pins/refresh", json={}).json()["failed"]
        self.assertEqual(failed, [{"pin_id": pin["pin_id"], "detail": refused.json()["message"]}])

        asked = self.refresh(pin, ask_again=True).json()
        self.assertEqual((asked["status"], asked["already_running"]), ("queued", False))
        self.assertTrue(self.refresh(pin, ask_again=True).json()["already_running"])
        self.assertEqual(self.listed(pin)["latest_run_status"], "queued")

    def test_a_newer_answer_replaces_the_saved_queries(self) -> None:
        pin = self.total_pin()
        newest = self.publish(order_rows(self.today, 20))["snapshot"]["snapshot_id"]
        average = {**TOTAL, "metrics": [{"alias": "average_order", "func": "avg", "field_id": "amount"}]}
        run_id = save_answered_run(self.app, newest, "Average order?", [average], "The average order is **{0:average_order|0|.0f}** {0}.")
        self.app.state.repo_pins.update_pin_state("ws1", pin["pin_id"], {"latest_run_id": run_id})
        shown = self.listed(pin)
        self.assertEqual((shown["card"]["card_id"], shown["headline_value"]), (pin["card"]["card_id"], 20.0))
        self.assertEqual(self.refresh(pin).status_code, 202)
        self.assertEqual(self.listed(pin)["headline_value"], 20.0)
        self.assertEqual(self.client.delete(f"{B}/runs/{run_id}").status_code, 200)
        self.assertEqual(self.listed(pin)["headline_value"], 2400.0)

    def test_a_failed_new_answer_stops_showing_once_the_saved_queries_have_run(self) -> None:
        pin = self.total_pin()
        self.app.state.repo_runs.create_run(
            run_id="run_failed",
            workspace_id="ws1",
            conversation_id="c",
            mode="quick",
            status="failed",
            question="What are net sales?",
            snapshot_id=pin["snapshot"]["snapshot_id"],
        )
        self.app.state.repo_pins.update_pin_state("ws1", pin["pin_id"], {"latest_run_id": "run_failed"})
        self.assertEqual(self.listed(pin)["latest_run_status"], "failed")
        self.assertEqual(self.refresh(pin).status_code, 202)
        self.assertIsNone(self.listed(pin)["latest_run_status"])

    def test_an_answer_its_queries_do_not_lead_to_is_never_rerun_as_a_card(self) -> None:
        published = self.publish(order_rows(self.today, 10))
        yearly = {**TOTAL, "filters": [{"field_id": "order_date", "op": "gte", "value": "2020-01-01"}], "purpose": "Net sales"}
        with patch("app.api.card_service.figure_match", return_value=None):
            pin = self.pin(published, "Net sales since 2020?", [yearly], "Net sales are **{0:net_sales|0|,.0f}** {0}.")
        self.assertFalse(pin["card"]["repeatable"])
        self.assertIsNotNone(self.refresh(pin).json()["refresh_run_id"])


class TestCardDates(CardApiCase):
    def monthly_pin(self) -> dict[str, Any]:
        this_month = self.today.replace(day=1)
        self.end = this_month - timedelta(days=1)
        call = {
            **TOTAL,
            "purpose": f"Net sales in {self.end:%B %Y}",
            "period": {"kind": "relative", "unit": "month", "count": 1},
            "filters": [
                {"field_id": "order_date", "op": "gte", "value": self.end.replace(day=1).isoformat()},
                {"field_id": "order_date", "op": "lt", "value": this_month.isoformat()},
            ],
        }
        published = self.publish(order_rows(self.today + timedelta(days=70), 10, days=200))
        return self.pin(published, "What were net sales last month?", [call], "Net sales were **{0:net_sales|0|,.0f}** {0}.")

    def test_dates_roll_on_schedule_and_can_be_held(self) -> None:
        pin = self.monthly_pin()
        card = pin["card"]
        self.assertEqual(card["dates"], {"mode": "rolling", "can_roll": True})
        self.assertEqual(card["result"]["periods"][0]["end"], self.end.isoformat())
        next_month = (self.end + timedelta(days=45)).replace(day=1)
        with patch("app.api.card_service.business_date", return_value=next_month):
            self.assertEqual(self.refresh(pin).status_code, 202)
        rolled = self.listed(pin)["card"]["result"]
        self.assertEqual(rolled["periods"][0]["end"], (next_month - timedelta(days=1)).isoformat())

        url = f"{B}/cards/{card['card_id']}"
        held = self.client.patch(url, json={"dates": "fixed"}).json()
        self.assertEqual((held["dates"]["mode"], held["result"]["trigger"]), ("fixed", "edit"))
        self.assertEqual(held["result"]["periods"], [{**rolled["periods"][0], "label": rolled["periods"][0]["text"]}])
        self.assertEqual(held["result"]["headline"]["text"], rolled["headline"]["text"])
        self.assertEqual(self.refresh(pin).status_code, 202)
        self.assertEqual(self.listed(pin)["card"]["result"]["periods"][0]["end"], rolled["periods"][0]["end"])
        back = self.client.patch(url, json={"dates": "rolling"}).json()
        self.assertEqual(back["result"]["periods"][0]["end"], self.end.isoformat())
        self.assertEqual(self.client.patch(url, json={"dates": "sometimes"}).status_code, 422)

    def test_a_card_without_dates_has_none_to_roll(self) -> None:
        card = self.total_pin()["card"]
        self.assertEqual(card["dates"], {"mode": "none", "can_roll": False})
        self.assertEqual(self.client.patch(f"{B}/cards/{card['card_id']}", json={"dates": "rolling"}).status_code, 409)


class TestCardComparisons(CardApiCase):
    def recent_pin(self) -> dict[str, Any]:
        self.start = (self.today - timedelta(days=6)).isoformat()
        call = {**TOTAL, "filters": [{"field_id": "order_date", "op": "gte", "value": self.start}]}
        published = self.publish(order_rows(self.today, 10))
        return self.pin(published, "Net sales in the last 7 days?", [call], "Net sales are **{0:net_sales|0|,.0f}** {0}.")

    def test_a_new_card_shows_its_change_and_trend_at_once(self) -> None:
        pin = self.recent_pin()
        kpi = pin["card"]["result"]["kpi"]
        before = (self.today - timedelta(days=13)).isoformat(), (self.today - timedelta(days=7)).isoformat()
        self.assertEqual((kpi["start"], kpi["previous"]["start"], kpi["previous"]["end"]), (self.start, *before))
        self.assertEqual((kpi["text"], kpi["previous"]["text"], kpi["change"]["direction"], len(kpi["trend"]["points"])), ("140", "140", "flat", 14))
        self.assertIsNone(pin["card"]["compare"])
        card, result = pin["card"], pin["card"]["result"]
        for evidence_id in (kpi["previous"]["evidence_id"], kpi["trend"]["evidence_id"]):
            found = self.client.get(f"{B}/cards/{card['card_id']}/results/{result['result_id']}/evidence/{evidence_id}")
            self.assertTrue(found.json()["sql"])

    def test_what_a_card_compares_with_can_be_changed(self) -> None:
        pin = self.recent_pin()
        url = f"{B}/cards/{pin['card']['card_id']}"
        changed = self.client.patch(url, json={"compare": {"mode": "none"}}).json()
        self.assertEqual((changed["compare"]["mode"], changed["result"]["kpi"]["previous"], changed["result"]["trigger"]), ("none", None, "edit"))
        baseline = {"mode": "baseline", "start": (self.today - timedelta(days=60)).isoformat(), "end": (self.today - timedelta(days=54)).isoformat()}
        changed = self.client.patch(url, json={"compare": baseline}).json()
        self.assertEqual((changed["compare"], changed["result"]["kpi"]["previous"]["start"]), (baseline, baseline["start"]))
        self.assertEqual(self.listed(pin)["card"]["compare"], baseline)
        self.assertEqual(self.refresh(pin).status_code, 202)
        kpi = self.listed(pin)["card"]["result"]["kpi"]
        self.assertEqual(kpi["compare"], "baseline")
        body = {"run_id": pin["run_id"], "card_id": pin["card"]["card_id"], "format": "html"}
        exported = self.client.get(self.client.post(f"{B}/exports", json=body).json()["download_url"]).text
        self.assertIn(f"About the same as 140, {kpi['period']} compared with {kpi['previous']['period']}.", exported)
        for refused in ({}, {"compare": {"mode": "baseline"}}, {"compare": {**baseline, "end": "2020-01-01"}}, {"compare": {"mode": "never"}}):
            self.assertEqual(self.client.patch(url, json=refused).status_code, 422, refused)


class TestCardStorage(CardApiCase):
    def count(self, row_type: type) -> int:
        with self.app.state.repo_cards._sf() as db:
            return db.scalar(select(func.count()).select_from(row_type))

    def test_an_export_has_the_figures_on_display(self) -> None:
        pin = self.total_pin()
        self.publish(order_rows(self.today, 20))
        body = {"run_id": pin["run_id"], "card_id": pin["card"]["card_id"], "format": "html"}
        before = self.client.get(self.client.post(f"{B}/exports", json=body).json()["download_url"]).text
        self.assertIn("Net sales are", before)
        self.refresh(pin)
        after = self.client.get(self.client.post(f"{B}/exports", json=body).json()["download_url"]).text
        self.assertIn("<strong>4,800</strong>", after)
        self.assertNotIn("<strong>2,400</strong>", after)
        self.assertIn(f"{self.listed(pin)['card']['result']['headline']['evidence_id']}: aggregate, 1 rows", after)
        self.assertEqual(self.client.post(f"{B}/exports", json={**body, "card_id": "card_x"}).status_code, 404)

    def test_history_is_bounded_and_old_evidence_is_dropped(self) -> None:
        pin = self.total_pin()
        url = f"{B}/cards/{pin['card']['card_id']}"
        limits = {"MAX_RESULTS_PER_CARD": 3, "MAX_RESULTS_WITH_EVIDENCE": 2}
        with patch.multiple("app.adapters.persistence.repositories.cards", **limits):
            for _ in range(4):
                self.assertEqual(self.client.post(f"{url}/execute").status_code, 200)
        kept = self.results(pin)
        self.assertEqual([r["trigger"] for r in kept], ["manual"] * 3)
        evidence = [self.client.get(f"{url}/results/{r['result_id']}/evidence/{r['headline']['evidence_id']}").status_code for r in kept]
        self.assertEqual(evidence, [200, 200, 404])

    def test_unpinning_or_deleting_the_run_removes_the_card(self) -> None:
        first = self.total_pin()
        second = self.pin(self.publish(order_rows(self.today, 5)), "Sales?", [TOTAL], "**{0:net_sales|0|,.0f}** {0}")
        self.assertEqual((self.count(DashboardCardRow), self.count(CardResultRow)), (2, 2))
        self.assertEqual(self.client.delete(f"{B}/pins/{first['pin_id']}").status_code, 200)
        self.assertEqual((self.count(DashboardCardRow), self.count(CardResultRow)), (1, 1))
        self.assertEqual(self.client.delete(f"{B}/runs/{second['run_id']}").status_code, 200)
        self.assertEqual((self.count(DashboardCardRow), self.count(CardResultRow)), (0, 0))

    def test_a_dataset_shown_by_a_rerun_card_needs_force_to_delete(self) -> None:
        pin = self.total_pin()
        newest = self.publish(order_rows(self.today, 20))["snapshot"]["snapshot_id"]
        self.refresh(pin)
        self.assertEqual(self.client.delete(f"{B}/snapshots/{newest}").status_code, 409)
        self.assertEqual(self.client.delete(f"{B}/snapshots/{newest}", params={"force": "true"}).status_code, 200)
        self.assertIsNone(self.listed(pin)["snapshot"])
        self.assertEqual(self.refresh(pin).status_code, 202)
        self.assertEqual(self.listed(pin)["headline_value"], 2400.0)


if __name__ == "__main__":
    unittest.main()
