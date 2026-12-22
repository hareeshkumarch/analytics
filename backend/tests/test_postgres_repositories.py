import os
import unittest
import uuid
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.adapters.persistence.orm_models import Base
from app.adapters.persistence.pg_repositories import (
    PgBudgetLedger,
    PgCardRepository,
    PgPinRepository,
    PgRunRepository,
    PgToolExecutionLedger,
    PgWorkspaceSettings,
)
from app.application.ports.tools import ToolExecution
from app.domain.errors import ValidationError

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

    def test_a_pin_gets_one_card_which_keeps_its_results(self) -> None:
        import threading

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


if __name__ == "__main__":
    unittest.main()
