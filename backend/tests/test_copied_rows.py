import json
import tempfile
import unittest
from typing import Any

import pyarrow as pa

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.providers import ToolCallResult
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.tool_evidence import copied_rows_notes
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.bootstrap.container import build_container
from app.domain.models import RunMode
from app.domain.providers import ProviderId
from tests.support import publish_tables
from tests.test_direct_answers import ScriptedAnalyst

ORDERS = pa.table(
    {
        "order_id": ["00101", "00102", "00102", "00103"],
        "status": ["paid", "paid", "paid", "cancelled"],
        "amount": [1000.0, 2000.0, 2000.0, 1500.0],
    }
)
STATUSES = pa.table({"status": ["paid", "cancelled"], "kind": ["sale", "void"]})
PAID = {
    "operation": "aggregate",
    "purpose": "Paid order value",
    "table_id": "orders",
    "metrics": [{"alias": "paid", "func": "sum", "field_id": "amount"}],
    "filters": [{"field_id": "status", "op": "eq", "value": "paid"}],
}
NOTE = "Table orders has 1 row that is an exact copy of another row; a sum, count or average taken straight from it counts each copy again."


def _box(td: str) -> AnalyticsToolbox:
    container = build_container(artifact_root=td)
    engine = SnapshotQueryEngine(container.artifacts, SqlGlotQueryCompiler())
    return AnalyticsToolbox(engine=engine, snapshot=publish_tables(container, {"orders": ORDERS, "statuses": STATUSES}), semantics=None, budget=ToolBudget(8, 6))


class TestCopiedRows(unittest.TestCase):
    def test_a_sum_over_copied_rows_says_so_to_the_model(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            summed = box.execute(ToolCallResult("c", "run_query_ir", PAID))
            distinct = box.execute(
                ToolCallResult("c", "run_query_ir", {**PAID, "purpose": "Orders", "metrics": [{"alias": "orders", "func": "count_distinct", "field_id": "order_id"}]})
            )
        self.assertEqual(summed.evidence["copied_rows"], {"table": "orders", "rows": 1})
        self.assertIn("exact copy of another row, and this result counts each copy", json.loads(summed.content)["note"])
        self.assertNotIn("copied_rows", distinct.evidence)

    def test_distinct_rows_counts_each_copy_once(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            once = box.execute(ToolCallResult("c", "run_query_ir", {**PAID, "distinct_rows": True}))
            joined = box.execute(
                ToolCallResult(
                    "c", "run_query_ir",
                    {**PAID, "distinct_rows": True, "group_by": ["statuses.kind"], "lookups": [{"table_id": "statuses", "on": "status", "key": "status"}]},
                )
            )
            refused = box.execute(ToolCallResult("c", "run_query_ir", {**PAID, "distinct_rows": "yes"}))
        self.assertFalse(once.is_error, once.content)
        self.assertEqual(once.evidence["rows"][0][0], 3000.0)
        self.assertNotIn("copied_rows", once.evidence)
        self.assertTrue(once.evidence["query_ir"]["distinct_rows"])
        self.assertIn("SELECT DISTINCT *", once.evidence["sql"])
        self.assertFalse(joined.is_error, joined.content)
        self.assertEqual(joined.evidence["rows"], [["sale", 3000.0]])
        self.assertEqual(json.loads(refused.content)["failed_fields"], ["distinct_rows"])

    def test_queries_without_it_keep_their_shape(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            summed = _box(td).execute(ToolCallResult("c", "run_query_ir", PAID))
        self.assertNotIn("distinct_rows", summed.evidence["query_ir"])
        self.assertEqual(summed.evidence["rows"][0][0], 5000.0)

    def test_a_figure_worked_out_from_copied_rows_carries_the_note(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            summed = box.execute(ToolCallResult("c", "run_query_ir", PAID))
            cell = {"evidence_id": summed.evidence["evidence_id"], "row": 0, "column": "paid"}
            halved = box.execute(ToolCallResult("c", "calculate", {"operation": "ratio", "purpose": "Half", "values": [cell, {"number": 2, "label": "two"}]}))
        evidence = [summed.evidence, halved.evidence]
        self.assertEqual(copied_rows_notes(evidence, [halved.evidence["evidence_id"]]), [NOTE])
        self.assertEqual(copied_rows_notes(evidence, []), [])

    def test_the_answer_keeps_the_note_in_view(self) -> None:
        def turn(results: list[dict[str, Any]], can_query: bool) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
            if not results and can_query:
                return "", [("run_query_ir", PAID)]
            return f"Paid orders came to **5,000** [{results[-1]['evidence_id']}].", []

        with tempfile.TemporaryDirectory() as td:
            container = build_container(artifact_root=td)
            container.providers.register(ScriptedAnalyst(turn))
            container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            answer = InvestigationOrchestrator(container).execute_local(
                run_id="run_copies", workspace_id="ws1", question="What was paid order value?", mode=RunMode.QUICK, snapshot_id="snap1",
                snapshot=publish_tables(container, {"orders": ORDERS}),
            )
        self.assertIn(NOTE, answer.limitations)
