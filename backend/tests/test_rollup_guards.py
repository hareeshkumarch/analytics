import json
import tempfile
import unittest

from app.application.ports.providers import ToolCallResult
from tests.test_lookups import BY_SEGMENT, lookup_box


class TestRollupGuards(unittest.TestCase):
    def _sum(self, box, evidence_id: str, column: str, rows: int):
        values = [{"evidence_id": evidence_id, "row": row, "column": column} for row in range(rows)]
        return box.execute(ToolCallResult("c", "calculate", {"operation": "sum", "purpose": "Overall", "values": values}))

    def test_averages_per_group_are_not_added_into_a_total(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = lookup_box(td)
            averaged = box.execute(
                ToolCallResult("c", "run_query_ir", {**BY_SEGMENT, "purpose": "Typical order", "metrics": [{"alias": "typical", "func": "avg", "field_id": "amount"}]})
            )
            refused = self._sum(box, averaged.evidence["evidence_id"], "typical", 3)
            self.assertTrue(refused.is_error)
            self.assertEqual(json.loads(refused.content)["code"], "NON_ADDITIVE_ROLLUP")
            distinct = box.execute(
                ToolCallResult(
                    "c", "run_query_ir", {**BY_SEGMENT, "purpose": "Buyers", "metrics": [{"alias": "buyers", "func": "count_distinct", "field_id": "customer_id"}]}
                )
            )
            self.assertEqual(json.loads(self._sum(box, distinct.evidence["evidence_id"], "buyers", 3).content)["code"], "NON_ADDITIVE_ROLLUP")

    def test_sums_per_group_still_add_up_and_stay_addable(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = lookup_box(td)
            summed = box.execute(ToolCallResult("c", "run_query_ir", BY_SEGMENT))
            total = self._sum(box, summed.evidence["evidence_id"], "revenue", len(summed.evidence["rows"]))
            self.assertFalse(total.is_error, total.content)
            self.assertEqual(total.evidence["additive_columns"], ["result"])
            again = self._sum(box, total.evidence["evidence_id"], "result", 1)
            self.assertFalse(again.is_error, again.content)


if __name__ == "__main__":
    unittest.main()
