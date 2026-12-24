from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import update

from app.adapters.persistence.orm_models import CardResultRow
from tests.live_support import B, LiveCase
from tests.support import hold_runs_in_queue, save_answered_run

ORDERS = "CREATE TABLE orders (id bigint PRIMARY KEY, region text, amount bigint); INSERT INTO orders VALUES (1, 'north', 10), (2, 'south', 20)"


class TestLiveCards(LiveCase):
    TABLES = ORDERS

    def setUp(self) -> None:
        super().setUp()
        hold_runs_in_queue(self.app)
        self.connected = self.connect("orders")
        self.approve(self.connected)
        self.total = {
            "operation": "aggregate",
            "purpose": "Net sales",
            "table_id": self.named("orders"),
            "metrics": [{"alias": "net_sales", "func": "sum", "field_id": "amount"}],
        }

    def pin(self) -> dict[str, Any]:
        self.run_id = save_answered_run(
            self.app, self.connected["snapshot"]["snapshot_id"], "What are net sales?", [self.total], "Net sales are **{0:net_sales|0|,.0f}** {0}."
        )
        res = self.client.post(f"{B}/pins", json={"title": "Net sales", "question_text": "What are net sales?", "run_id": self.run_id})
        self.assertEqual(res.status_code, 201, res.text)
        pinned: dict[str, Any] = res.json()
        return pinned

    def shown(self) -> dict[str, Any]:
        self.client.get(f"{B}/pins")
        (pin,) = self.client.get(f"{B}/pins").json()["pins"]
        found: dict[str, Any] = pin["card"]["result"]
        return found

    def grow_old(self) -> None:
        with self.app.state.session_factory() as db, db.begin():
            db.execute(update(CardResultRow).values(executed_at=datetime.now(timezone.utc) - timedelta(minutes=5)))
        self.app.state.api_context.cards._live_tries.clear()

    def results(self, pin: dict[str, Any]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = self.client.get(f"{B}/cards/{pin['card']['card_id']}/results").json()["results"]
        return found

    def test_a_card_reads_the_database_again_when_it_is_opened_later(self) -> None:
        pin = self.pin()
        self.admin.execute("INSERT INTO orders VALUES (3, 'north', 70)")
        self.assertEqual(self.shown()["headline"]["text"], "30")
        self.grow_old()
        self.assertEqual(self.shown()["headline"]["text"], "100")
        self.assertEqual([result["trigger"] for result in self.results(pin)], ["open", "pin"])

    def test_unchanged_figures_only_get_a_newer_time(self) -> None:
        pin = self.pin()
        self.grow_old()
        before = self.results(pin)[0]["executed_at"]
        self.assertEqual(self.shown()["headline"]["text"], "30")
        (only,) = self.results(pin)
        self.assertGreater(only["executed_at"], before)

    def test_a_card_keeps_its_last_figures_while_the_database_is_away(self) -> None:
        self.pin()
        self.admin.execute("ALTER TABLE orders RENAME TO moved")
        self.grow_old()
        self.assertEqual(self.shown()["headline"]["text"], "30")
        (pin,) = self.client.get(f"{B}/pins").json()["pins"]
        self.assertIn("live database", pin["card"]["error"])

    def test_the_evidence_says_when_and_what_was_read(self) -> None:
        self.pin()
        (listed,) = self.client.get(f"{B}/runs/{self.run_id}/evidence").json()["items"]
        evidence = self.client.get(f"{B}/runs/{self.run_id}/evidence/{listed['evidence_id']}").json()
        self.assertTrue(evidence["read_at"])
        self.assertIn("SUM", evidence["live_reads"][0])

    def test_the_health_page_lists_what_can_be_live(self) -> None:
        health = self.client.get("/api/v1/health").json()
        self.assertEqual(health["live_connectors"], ["postgresql"])
        self.assertEqual(health["database_ports"]["postgresql"], [5432])
