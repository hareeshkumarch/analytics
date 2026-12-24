import tempfile
import unittest
from collections import Counter
from pathlib import Path

from app.evaluation import suite
from app.evaluation.case_types import Trap
from app.evaluation.players import ScriptedSeat
from app.evaluation.subscriptions import SubscriptionShape, build_subscription_cases, build_subscriptions, subscription_plays

WAREHOUSE = build_subscriptions(shape=SubscriptionShape(accounts=300, resynced_invoices=20))
CASES = build_subscription_cases(WAREHOUSE)


class TestSubscriptionWarehouse(unittest.TestCase):
    def test_the_traps_are_in_the_data(self) -> None:
        subscriptions = WAREHOUSE.rows("subscriptions")
        invoices = WAREHOUSE.rows("invoices")
        self.assertTrue(any(row["ended_on"] is None for row in subscriptions))
        self.assertGreater(len(subscriptions), len(WAREHOUSE.rows("accounts")))
        self.assertEqual(len({row["currency"] for row in subscriptions}), 3)
        self.assertEqual(len(invoices) - len({row["invoice_id"] for row in invoices}), 20)
        self.assertEqual(set(Counter(row["status"] for row in invoices)), {"paid", "open", "void"})

    def test_every_case_has_a_play_and_its_own_traps(self) -> None:
        self.assertEqual({turn for case in CASES for turn in case.turns} - set(subscription_plays()), set())
        self.assertTrue({Trap.OPEN_ENDED, Trap.CURRENCY} <= {case.trap for case in CASES})
        self.assertEqual(len({case.case_id for case in CASES}), len(CASES))

    def test_careful_play_passes_through_the_app(self) -> None:
        with tempfile.TemporaryDirectory() as td, suite._client(ScriptedSeat(subscription_plays()), Path(td)) as client:
            records = suite.run_suite(client, WAREHOUSE, CASES, Path(td), 1, 1)
        self.assertEqual({record.case_id: record.reasons for record in records if not record.passed}, {})
