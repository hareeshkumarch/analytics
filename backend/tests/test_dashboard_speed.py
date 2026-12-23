import asyncio
import unittest
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

from sqlalchemy import update

from app.adapters.persistence.orm_models import CardResultRow
from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.api.card_service import CardWarmer, ShownAnswer
from tests.support import save_answered_run
from tests.test_card_api import BY_REGION, SALES, TOTAL, B, order_rows
from tests.test_dashboards_api import DashboardApiCase

WEEK = {"kind": "relative", "unit": "day", "count": 7}


class _Cards:
    def __init__(self) -> None:
        self.built: list[str] = []

    def build(self, workspace_id: str, pin_id: str, answer: ShownAnswer) -> None:
        self.built.append(pin_id)

    def rerun(self, card: dict[str, Any], trigger: str) -> None:
        raise RuntimeError("the data went away")


class TestCardWarmer(unittest.TestCase):
    def test_a_pin_is_worked_on_once_and_set_free_whatever_happens(self) -> None:
        cards = _Cards()
        changed: list[str] = []
        warmer = CardWarmer(cards, 2, changed.append)  # type: ignore[arg-type]
        self.assertEqual(warmer.claim(["pin_a", "pin_b"]), {"pin_a", "pin_b"})
        self.assertEqual(warmer.claim(["pin_b", "pin_c"]), {"pin_c"})
        self.assertEqual(warmer.working(), {"pin_a", "pin_b", "pin_c"})
        answer = ShownAnswer(None, "")
        asyncio.run(warmer.warm("ws1", {"pin_a": answer, "pin_c": answer}, {"pin_b": {"card_id": "card_b"}}))
        self.assertEqual(sorted(cards.built), ["pin_a", "pin_c"])
        self.assertEqual(warmer.working(), frozenset())
        self.assertEqual(changed, ["ws1", "ws1", "ws1"])


class TestOpeningADashboard(DashboardApiCase):
    def twelve_cards(self) -> dict[str, Any]:
        self.snapshot_id = self.publish(order_rows(self.today, 10))["snapshot"]["snapshot_id"]
        calls = [{**BY_REGION, "purpose": f"Sales from {n}", "filters": [{"field_id": "amount", "op": "gte", "value": n - 100}]} for n in range(12)]
        run_id = save_answered_run(self.app, self.snapshot_id, "Sales?", calls, " ".join("{%d}" % n for n in range(12)))
        parts = [item["evidence_id"] for item in self.app.state.repo_evidence.list_run(run_id)]
        cards = [{"part": part, "title": f"Card {n}"} for n, part in enumerate(parts)]
        made = self.client.post(f"{B}/dashboards", json={"name": "Twelve", "from_answer": {"run_id": run_id, "cards": cards}})
        self.assertEqual(made.status_code, 201, made.text)
        return dict(made.json())

    def opened(self, dashboard: dict[str, Any]) -> list[dict[str, Any]]:
        res = self.client.get(f"{B}/pins", params={"dashboard_id": dashboard["dashboard_id"]})
        self.assertEqual(res.status_code, 200, res.text)
        return list(res.json()["pins"])

    def test_the_list_runs_no_query_and_hands_every_missing_card_to_the_background(self) -> None:
        dashboard = self.twelve_cards()
        queries = []
        original = SnapshotQueryEngine.run

        def counted(engine: SnapshotQueryEngine, *args: Any, **kwargs: Any) -> Any:
            queries.append(args)
            return original(engine, *args, **kwargs)

        with patch.object(SnapshotQueryEngine, "run", counted), patch.object(CardWarmer, "warm", new_callable=AsyncMock) as warm:
            pins = self.opened(dashboard)
        self.assertEqual(queries, [])
        self.assertEqual({(p["card"] is None, p["card_building"]) for p in pins}, {(True, True)})
        (workspace_id, builds, reruns), _ = warm.call_args
        self.assertEqual((workspace_id, sorted(builds), reruns), ("ws1", sorted(p["pin_id"] for p in pins), {}))

    def test_cards_appear_once_built_and_the_next_open_reads_them_without_building(self) -> None:
        dashboard = self.twelve_cards()
        first = self.opened(dashboard)
        self.assertTrue(all(p["card_building"] for p in first))
        second = self.opened(dashboard)
        self.assertEqual({(p["card"] is not None, p["card_building"]) for p in second}, {(True, False)})
        with patch.object(CardWarmer, "warm", new_callable=AsyncMock) as warm:
            third = self.opened(dashboard)
        warm.assert_not_called()
        self.assertEqual([p["card"]["result"]["result_id"] for p in third], [p["card"]["result"]["result_id"] for p in second])

    def week_pin(self) -> dict[str, Any]:
        published = self.publish(order_rows(self.today, 10))
        week = [{"field_id": "order_date", "op": "gte", "value": (self.today - timedelta(days=6)).isoformat()}]
        call = {**TOTAL, "metrics": [SALES], "purpose": "Sales in the last 7 days", "filters": week, "period": WEEK}
        return self.pin(published, "Sales this week?", [call], "Sales were **{0:net_sales|0|,.0f}** {0}.")

    def figured_yesterday(self, pin: dict[str, Any]) -> None:
        result = self.listed(pin)["card"]["result"]
        with self.app.state.repo_cards._sf() as db, db.begin():
            row = db.get(CardResultRow, result["result_id"])
            stored = dict(row.result_json)
            db.execute(
                update(CardResultRow)
                .where(CardResultRow.result_id == result["result_id"])
                .values(result_json={**stored, "as_of": (self.today - timedelta(days=1)).isoformat()})
            )

    def test_a_card_that_follows_the_calendar_catches_up_after_the_day_has_changed(self) -> None:
        pin = self.week_pin()
        self.assertEqual(pin["card"]["dates"]["mode"], "rolling")
        self.figured_yesterday(pin)
        shown = next(p for p in self.client.get(f"{B}/pins").json()["pins"] if p["pin_id"] == pin["pin_id"])
        self.assertEqual((shown["card_building"], shown["card"]["result"]["result_id"]), (True, pin["card"]["result"]["result_id"]))
        caught_up = self.listed(pin)
        self.assertEqual((caught_up["card_building"], caught_up["card"]["result"]["trigger"]), (False, "open"))
        self.assertEqual(self.results(pin)[0]["trigger"], "open")

    def test_fixed_dates_and_todays_figures_are_left_alone(self) -> None:
        pin = self.week_pin()
        with patch.object(CardWarmer, "warm", new_callable=AsyncMock) as warm:
            self.listed(pin)
        warm.assert_not_called()
        fixed = self.client.patch(f"{B}/cards/{pin['card']['card_id']}", json={"dates": "fixed"})
        self.assertEqual(fixed.status_code, 200, fixed.text)
        self.figured_yesterday(pin)
        with patch.object(CardWarmer, "warm", new_callable=AsyncMock) as warm:
            self.assertFalse(self.listed(pin)["card_building"])
        warm.assert_not_called()


if __name__ == "__main__":
    unittest.main()
