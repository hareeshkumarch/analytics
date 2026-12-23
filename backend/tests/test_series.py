import json
import tempfile
import unittest
from datetime import date, timedelta

import pyarrow as pa

from app.application.ports.providers import ToolCallResult
from app.application.services.charts import build_answer_charts
from app.domain.query_ir import parse_query_ir, query_ir_to_dict
from app.domain.series import anomalies, forecast, next_period
from tests.test_lookups import _publish
from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.bootstrap.container import build_container

DAYS = [date(2026, 1, 1) + timedelta(days=n) for n in range(120)]
SALES = pa.table(
    {
        "sold_on": DAYS,
        "amount": [100.0 + (n % 7) * 10 + (400.0 if n == 90 else 0.0) for n in range(120)],
    }
)
MONTHLY = {
    "operation": "forecast",
    "purpose": "Sales for the next 3 months",
    "table_id": "sales",
    "date_field": "sold_on",
    "metric": {"alias": "sales", "func": "sum", "field_id": "amount"},
    "grain": "week",
    "horizon": 3,
}


def _box(td: str) -> AnalyticsToolbox:
    container = build_container(artifact_root=td)
    snapshot = _publish(container, {"sales": SALES})
    snapshot["table_details"][0]["columns"][0]["type"] = "date32[day]"
    return AnalyticsToolbox(engine=SnapshotQueryEngine(container.artifacts, SqlGlotQueryCompiler()), snapshot=snapshot, semantics=None, budget=ToolBudget(8, 6))


class TestSeriesMaths(unittest.TestCase):
    def test_periods_step_by_calendar(self) -> None:
        self.assertEqual(next_period(date(2026, 11, 1), "month", 3), date(2027, 2, 1))
        self.assertEqual(next_period(date(2026, 10, 1), "quarter", 1), date(2027, 1, 1))
        self.assertEqual(next_period(date(2026, 12, 28), "week", 1), date(2027, 1, 4))

    def test_the_method_that_tested_best_is_used(self) -> None:
        line = [10.0 * n for n in range(1, 13)]
        ahead = forecast(line, 2, 12)
        assert ahead is not None
        self.assertEqual(ahead.method, "trend line")
        self.assertEqual([round(v) for v in ahead.values], [130, 140])
        self.assertEqual(ahead.backtest_error, 0.0)
        weekly = [1.0, 5.0, 9.0, 1.0, 5.0, 9.0, 1.0, 5.0, 9.0, 1.0, 5.0, 9.0]
        cycled = forecast(weekly, 3, 3)
        assert cycled is not None
        self.assertEqual(cycled.method, "same period last season")
        self.assertEqual(cycled.values, [1.0, 5.0, 9.0])
        self.assertIsNone(forecast([1.0, 2.0, 3.0], 1, 12))

    def test_a_spike_is_flagged_against_the_periods_before(self) -> None:
        found = anomalies([10.0, 11.0, 9.0, 10.0, 12.0, 10.0, 11.0, 40.0, 10.0])
        self.assertEqual([item.unusual for item in found], [False] * 7 + [True, False])
        self.assertIsNone(found[0].expected)


class TestSeriesQueries(unittest.TestCase):
    def test_a_forecast_continues_the_series_with_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = _box(td).execute(ToolCallResult("c", "run_query_ir", MONTHLY))
            self.assertFalse(out.is_error, out.content)
            evidence = out.evidence
            self.assertEqual(evidence["columns"], ["period", "sales", "forecast", "lower", "upper", "method", "backtest_error"])
            ahead = evidence["rows"][-3:]
            self.assertTrue(all(row[1] is None and row[3] <= row[2] <= row[4] for row in ahead))
            self.assertEqual(evidence["additive_columns"], ["sales", "forecast"])
            chart = build_answer_charts([evidence], {evidence["evidence_id"]})[0]
            self.assertEqual(chart.y_fields, ("sales", "forecast", "lower", "upper"))
            self.assertEqual(query_ir_to_dict(parse_query_ir(MONTHLY))["horizon"], 3)

    def test_unusual_days_are_marked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            query = {**MONTHLY, "operation": "anomalies", "purpose": "Unusual days", "grain": "day"}
            query.pop("horizon")
            out = _box(td).execute(ToolCallResult("c", "run_query_ir", query))
            self.assertFalse(out.is_error, out.content)
            unusual = [row[0] for row in out.evidence["rows"] if row[4]]
            self.assertEqual(unusual, ["2026-04-01"])

    def test_too_short_a_series_is_refused_with_the_fix(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = _box(td).execute(ToolCallResult("c", "run_query_ir", {**MONTHLY, "grain": "year"}))
            envelope = json.loads(out.content)
            self.assertEqual(envelope["code"], "INVALID_ARGUMENT")
            self.assertIn("at least 4 periods", envelope["safe_message"])


if __name__ == "__main__":
    unittest.main()
