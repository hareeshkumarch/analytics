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

    def test_converted_amounts_add_up_but_ratios_do_not(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = lookup_box(td)
            summed = box.execute(ToolCallResult("c", "run_query_ir", BY_SEGMENT))
            rate = {"number": 83.25, "label": "rupees per US dollar"}
            converted = [
                box.execute(
                    ToolCallResult(
                        "c", "calculate", {"operation": operation, "purpose": "In dollars", "values": [{"evidence_id": summed.evidence["evidence_id"], "row": row, "column": "revenue"}, rate]}
                    )
                ).evidence
                for operation in ("convert", "ratio")
                for row in range(2)
            ]
            self.assertEqual([item["additive_columns"] for item in converted], [["result"], ["result"], [], []])
            self.assertEqual(converted[0]["rows"], converted[2]["rows"])
            total = self._sum(box, converted[0]["evidence_id"], "result", 1)
            both = box.execute(
                ToolCallResult("c", "calculate", {"operation": "sum", "purpose": "Both", "values": [{"evidence_id": item["evidence_id"], "row": 0, "column": "result"} for item in converted[:2]]})
            )
            self.assertFalse(total.is_error or both.is_error, both.content)
            refused = box.execute(
                ToolCallResult("c", "calculate", {"operation": "sum", "purpose": "Both", "values": [{"evidence_id": item["evidence_id"], "row": 0, "column": "result"} for item in converted[2:]]})
            )
            self.assertEqual(json.loads(refused.content)["code"], "NON_ADDITIVE_ROLLUP")
            averaged = box.execute(
                ToolCallResult("c", "run_query_ir", {**BY_SEGMENT, "purpose": "Typical order", "metrics": [{"alias": "typical", "func": "avg", "field_id": "amount"}]})
            )
            typical = box.execute(
                ToolCallResult(
                    "c", "calculate", {"operation": "convert", "purpose": "In dollars", "values": [{"evidence_id": averaged.evidence["evidence_id"], "row": 0, "column": "typical"}, rate]}
                )
            )
            self.assertEqual(typical.evidence["additive_columns"], [])


class TestFixedNumbers(unittest.TestCase):
    def _calc(self, box, operation: str, values: list):
        return box.execute(ToolCallResult("c", "calculate", {"operation": operation, "purpose": "Per day", "values": values}))

    def test_a_total_per_day_divides_by_the_days_the_code_counts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = lookup_box(td)
            whole = box.execute(ToolCallResult("c", "run_query_ir", {**BY_SEGMENT, "purpose": "All revenue", "lookups": [], "group_by": []}))
            total = whole.evidence["rows"][0][0]
            cell = {"evidence_id": whole.evidence["evidence_id"], "row": 0, "column": "revenue"}
            per_day = self._calc(box, "ratio", [cell, {"days": {"start": "2026-02-01", "end": "2026-02-28"}}])
            self.assertFalse(per_day.is_error, per_day.content)
            self.assertAlmostEqual(float(per_day.evidence["rows"][0][0]), total / 28, places=9)
            self.assertEqual(per_day.evidence["constants"], [{"position": 1, "value": "28", "label": "days from 2026-02-01 to 2026-02-28"}])
            self.assertIn("28 (days from 2026-02-01 to 2026-02-28)", per_day.evidence["sql"])
            gaps = self._calc(box, "difference", [{"days": {"start": "2026-03-01", "end": "2026-03-31"}}, {"number": 29, "label": "days with sales"}])
            self.assertEqual(gaps.evidence["rows"][0][0], "2")

    def test_fixed_numbers_are_checked_in_code(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = lookup_box(td)
            for value in ({"days": {"start": "2026-03-31", "end": "2026-03-01"}}, {"days": {"start": "March"}}, {"number": 7}, {"number": "seven", "label": "a week"}):
                with self.subTest(value=value):
                    refused = self._calc(box, "sum", [value, {"number": 1, "label": "one"}])
                    self.assertEqual(json.loads(refused.content)["code"], "INVALID_ARGUMENT")


if __name__ == "__main__":
    unittest.main()
