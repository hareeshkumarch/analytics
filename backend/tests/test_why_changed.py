import json
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pyarrow as pa

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.providers import ToolCallResult
from app.application.services.tool_definitions import EXPLAIN_CHANGE_TOOL
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.charts import build_answer_charts
from app.application.services.why_changed import SMALL_SEGMENTS, Segment, decompose, drivers
from app.bootstrap.container import build_container
from tests.support import publish_tables

D = Decimal


def _orders() -> pa.Table:
    rows: list[tuple[date, str, str, float, int]] = []
    for month_start, north_amount in ((date(2026, 10, 1), 100.0), (date(2026, 11, 1), 200.0)):
        for region in ("north", "south", "east", "west"):
            for channel in ("web", "store"):
                for n in range(10):
                    amount = north_amount if region == "north" else 100.0
                    rows.append((month_start + timedelta(days=n), region, channel, amount, 1 if channel == "web" else 0))
    day, region, channel, amount, converted = zip(*rows)
    return pa.table(
        {
            "order_date": pa.array(day, pa.date32()),
            "region": list(region),
            "channel": list(channel),
            "amount": list(amount),
            "converted": list(converted),
        }
    )


def _people() -> pa.Table:
    return pa.table(
        {
            "order_date": pa.array([date(2026, 10, 3)] * 30 + [date(2026, 11, 3)] * 30, pa.date32()),
            "customer": [f"Person {n}" for n in range(60)],
            "amount": [10.0] * 30 + [12.0] * 30,
        }
    )


CHANGE = {
    "purpose": "Why sales rose in November",
    "table_id": "orders",
    "date_field": "order_date",
    "metric": {"alias": "sales", "func": "sum", "field_id": "amount"},
    "dimensions": ["region", "channel"],
    "current_start": "2026-11-01",
    "current_end": "2026-11-30",
    "previous_start": "2026-10-01",
    "previous_end": "2026-10-31",
}


class TestDecomposition(unittest.TestCase):
    def test_a_ratio_splits_exactly_into_mix_and_rate(self) -> None:
        segments = [Segment("a", D(30), D(20), D(100), D(50)), Segment("b", D(10), D(30), D(100), D(150))]
        verdict = decompose("ratio", "plan", segments, D("0.02"))
        self.assertEqual((verdict.previous, verdict.current), (D("0.2"), D("0.25")))
        self.assertEqual(verdict.shift_effect + verdict.rate_effect, verdict.change)
        self.assertEqual(sum((s.effect for s in verdict.segments), D(0)), verdict.change)
        self.assertTrue(verdict.explains)
        self.assertLess(verdict.shift_effect, 0)

    def test_a_total_splits_exactly_into_volume_and_rate(self) -> None:
        segments = [Segment("a", D(100), D(300), D(10), D(20)), Segment("b", D(50), D(40), D(5), D(5)), Segment("new", D(0), D(7), D(0), D(1))]
        verdict = decompose("total", "region", segments, D(0))
        self.assertEqual(verdict.change, D(197))
        self.assertEqual(sum((s.effect for s in verdict.segments), D(0)), D(197))
        first = next(s for s in verdict.segments if s.label == "a")
        self.assertEqual((first.shift_effect, first.rate_effect), (D(125), D(75)))
        self.assertEqual(verdict.segments[0].label, "a")
        self.assertEqual(next(s for s in verdict.segments if s.label == "new").shift_effect, D(7))

    def test_an_even_change_is_ruled_out_and_tiny_segments_are_pooled(self) -> None:
        segments = [Segment(f"s{n}", D(100), D(110), D(10), D(10)) for n in range(5)]
        segments += [Segment("tiny1", D(1), D(50), D(1), D(1)), Segment("tiny2", D(1), D(1), D(1), D(1))]
        verdict = decompose("total", "store", segments, D("0.05"))
        self.assertIn(SMALL_SEGMENTS, [s.label for s in verdict.segments])
        self.assertNotIn("tiny1", [s.label for s in verdict.segments])
        even = decompose("total", "store", segments[:5], D(0))
        self.assertFalse(even.explains)
        self.assertTrue(even.finding.startswith("ruled out"))
        self.assertEqual(drivers([even]), [])

    def test_no_change_has_nothing_to_explain(self) -> None:
        verdict = decompose("total", "x", [Segment("a", D(5), D(5), D(1), D(1))], D(0))
        self.assertEqual(verdict.finding, "no change to explain")
        self.assertFalse(verdict.explains)


class TestExplainChangeTool(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.container = build_container(artifact_root=self._td.name)

    def tearDown(self) -> None:
        self._td.cleanup()

    def _box(self, table: pa.Table, raw: bool = False) -> AnalyticsToolbox:
        return AnalyticsToolbox(
            engine=SnapshotQueryEngine(self.container.artifacts, SqlGlotQueryCompiler()),
            snapshot=publish_tables(self.container, {"orders": table}),
            semantics=None,
            budget=ToolBudget(20, 20),
            raw_record_egress=raw,
            definitions=(EXPLAIN_CHANGE_TOOL,),
        )

    def _explain(self, box: AnalyticsToolbox, **changes: Any) -> tuple[bool, dict[str, Any], Any]:
        out = box.execute(ToolCallResult("c", EXPLAIN_CHANGE_TOOL.name, {**CHANGE, **changes}))
        return out.is_error, json.loads(out.content), out.evidence

    def test_it_finds_the_driver_and_rules_out_the_even_column(self) -> None:
        failed, payload, evidence = self._explain(self._box(_orders()))
        self.assertFalse(failed, payload)
        self.assertEqual(payload["kind"], "total")
        found = {h["dimension"]: h["finding"] for h in payload["hypotheses"]}
        self.assertEqual(found["region"], "explains: concentrated in north")
        self.assertTrue(found["channel"].startswith("ruled out"))
        rows = [dict(zip(evidence["columns"], row)) for row in evidence["rows"]]
        overall = next(r for r in rows if r["dimension"] == "region" and r["segment"] == "(all)")
        self.assertEqual((D(overall["previous"]), D(overall["current"]), D(overall["effect"])), (D(8000), D(10000), D(2000)))
        driver = [r for r in rows if r["finding"] == "driver"]
        self.assertEqual([(r["dimension"], r["segment"]) for r in driver], [("region", "north")])
        self.assertEqual((D(driver[0]["rate_effect"]), D(driver[0]["shift_effect"]), D(driver[0]["beyond_size"])), (D(2000), D(0), D(1500)))
        self.assertEqual(evidence["operation"], "explain_change")
        self.assertIs(evidence["rows_withheld"], False)
        self.assertGreaterEqual(evidence["sql"].count("SELECT"), 4)
        chart = build_answer_charts([evidence], {evidence["evidence_id"]})
        self.assertEqual(chart, ())

    def test_an_average_is_a_ratio_with_a_mix_and_a_rate_effect(self) -> None:
        failed, payload, evidence = self._explain(self._box(_orders()), metric={"alias": "aov", "func": "avg", "field_id": "amount"})
        self.assertFalse(failed, payload)
        self.assertEqual(payload["kind"], "ratio")
        rows = [dict(zip(evidence["columns"], row)) for row in evidence["rows"]]
        overall = next(r for r in rows if r["dimension"] == "region" and r["segment"] == "(all)")
        self.assertEqual((D(overall["previous"]), D(overall["current"])), (D(100), D(125)))
        self.assertEqual(D(overall["shift_effect"]) + D(overall["rate_effect"]), D(25))

    def test_a_rate_built_from_two_columns_uses_per(self) -> None:
        failed, payload, evidence = self._explain(
            self._box(_orders()), metric={"alias": "conversions", "func": "sum", "field_id": "converted"}, per={"func": "count", "field_id": "*"}
        )
        self.assertFalse(failed, payload)
        overall = dict(zip(evidence["columns"], evidence["rows"][0]))
        self.assertEqual((D(overall["previous"]), D(overall["current"]), D(overall["effect"])), (D("0.5"), D("0.5"), D(0)))
        self.assertEqual(payload["hypotheses"][0]["finding"], "no change to explain")

    def test_wrong_requests_get_named_errors_and_cost_nothing(self) -> None:
        box = self._box(_orders())
        cases = [
            ({"dimensions": []}, "dimensions"),
            ({"dimensions": ["a", "b", "c", "d", "e", "f", "g"]}, "dimensions"),
            ({"metric": {"alias": "top", "func": "max", "field_id": "amount"}}, "metric"),
            ({"per": {"func": "avg", "field_id": "amount"}}, "per"),
            ({"min_share": 0.9}, "min_share"),
            ({"dimensions": ["no_such_column"]}, None),
        ]
        for changes, field in cases:
            failed, payload, _ = self._explain(box, **changes)
            self.assertTrue(failed, changes)
            if field:
                self.assertIn(field, payload["failed_fields"], payload)
        self.assertEqual(box.budget.used_analytical, 0)

    def test_values_of_single_records_stay_with_the_person(self) -> None:
        failed, payload, evidence = self._explain(self._box(_people()), dimensions=["customer"])
        self.assertFalse(failed, payload)
        self.assertTrue(payload["rows_withheld"])
        self.assertNotIn("rows", payload)
        self.assertNotIn("Person 1", json.dumps(payload))
        self.assertTrue(evidence["rows_withheld"])
        _, shown, _ = self._explain(self._box(_people(), raw=True), dimensions=["customer"])
        self.assertIn("rows", shown)

    def test_drivers_chart_shows_the_effects(self) -> None:
        _, _, evidence = self._explain(self._box(_orders()), dimensions=["region"])
        evidence = {**evidence, "rows": [*evidence["rows"], ["region", "south", "2000", "2000", "20", "20", "-100", "-200", "-300", "-800", "driver"]]}
        chart = build_answer_charts([evidence], {evidence["evidence_id"]})[0]
        self.assertEqual(chart.chart_type, "bar")
        self.assertEqual(chart.y_fields, ("shift_effect", "rate_effect"))
        self.assertEqual(chart.rows[0][0], "region: north")


if __name__ == "__main__":
    unittest.main()
