import json
import tempfile
import unittest
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pyarrow.ipc as pa_ipc

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.providers import ToolCallResult
from app.application.services.tool_definitions import RUN_QUERY_TOOL
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.charts import build_answer_charts
from app.bootstrap.container import build_container
from app.domain.query_ir import parse_query_ir
from app.domain.query_parts import QueryIRParseError

ROWS = [
    (date(2026, 1, 5), "north", 40.0), (date(2026, 1, 20), "south", 60.0),
    (date(2026, 2, 3), "north", 120.0), (date(2026, 2, 25), "south", 80.0),
    (date(2026, 3, 9), "north", 100.0), (date(2026, 3, 14), "south", 200.0),
    (date(2026, 4, 1), "north", 50.0), (date(2026, 4, 2), "north", 950.0),
]


def _toolbox(td: str, budget: ToolBudget | None = None) -> AnalyticsToolbox:
    c = build_container(artifact_root=td)
    table = pa.table({"sold_on": [r[0] for r in ROWS], "region": [r[1] for r in ROWS], "amount": [r[2] for r in ROWS]})
    sink = pa.BufferOutputStream()
    with pa_ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    staged = c.artifacts.stage_bytes("job_s", "sales.arrow", sink.getvalue().to_pybytes(), "application/octet-stream")
    c.artifacts.publish_staged("job_s", staged, "art_s__sales")
    snapshot = {
        "snapshot_id": "snap_sales",
        "table_artifacts": {"sales": "art_s__sales"},
        "table_details": [
            {
                "name": "sales",
                "row_count": len(ROWS),
                "columns": [
                    {"name": "sold_on", "type": "date32[day]", "nullable": True},
                    {"name": "region", "type": "string", "nullable": True},
                    {"name": "amount", "type": "double", "nullable": True},
                ],
            }
        ],
    }
    return AnalyticsToolbox(engine=SnapshotQueryEngine(c.artifacts, SqlGlotQueryCompiler()), snapshot=snapshot, semantics=None, budget=budget or ToolBudget(20, 20))


def _box(td: str, tables: dict[str, pa.Table], **options: Any) -> AnalyticsToolbox:
    c = build_container(artifact_root=td)
    details = []
    for name, table in tables.items():
        sink = pa.BufferOutputStream()
        with pa_ipc.new_stream(sink, table.schema) as writer:
            writer.write_table(table)
        staged = c.artifacts.stage_bytes("job_t", f"{name}.arrow", sink.getvalue().to_pybytes(), "application/octet-stream")
        c.artifacts.publish_staged("job_t", staged, f"art_t__{name}")
        columns = [{"name": f.name, "type": str(f.type), "nullable": True} for f in table.schema]
        details.append({"name": name, "row_count": table.num_rows, "columns": columns})
    snapshot = {"snapshot_id": f"snap_{uuid.uuid4().hex}", "table_artifacts": {n: f"art_t__{n}" for n in tables}, "table_details": details}
    return AnalyticsToolbox(
        engine=SnapshotQueryEngine(c.artifacts, SqlGlotQueryCompiler()), snapshot=snapshot, semantics=None, budget=ToolBudget(20, 20), **options
    )


def _run(box: AnalyticsToolbox, query: dict):
    out = box.execute(ToolCallResult("c", "run_query_ir", {"purpose": "p", "table_id": "sales", **query}))
    return out, json.loads(out.content)


class TestEvidenceNumbers(unittest.TestCase):
    def test_decimal_amounts_reach_evidence_as_numbers_with_their_currency(self) -> None:
        amounts = pa.array([Decimal("1234567.50"), Decimal("10.25"), Decimal("0.25")], pa.decimal128(38, 2))
        with tempfile.TemporaryDirectory() as td:
            box = _box(td, {"sales": pa.table({"region": ["north", "south", "north"], "amount": amounts})})
            box.snapshot["table_details"][0]["columns"][1]["currency"] = "INR"
            out, _ = _run(
                box,
                {
                    "operation": "aggregate",
                    "metrics": [{"alias": "revenue", "func": "sum", "field_id": "amount"}],
                    "group_by": ["region"],
                    "order_by": [{"field_id": "revenue", "direction": "desc"}],
                },
            )
            self.assertEqual(out.evidence["rows"], [["north", 1234567.75], ["south", 10.25]])
            self.assertEqual(out.evidence["currencies"], {"revenue": "INR"})

    def test_spread_results_keep_the_columns_currency(self) -> None:
        amounts = pa.array([Decimal("100.00"), Decimal("250.00"), Decimal("900.00")], pa.decimal128(38, 2))
        with tempfile.TemporaryDirectory() as td:
            box = _box(td, {"sales": pa.table({"region": ["north", "south", "north"], "amount": amounts})})
            box.snapshot["table_details"][0]["columns"][1]["currency"] = "INR"
            for query, column in (
                ({"operation": "percentiles", "field_id": "amount", "percentiles": [0.5]}, "p50"),
                ({"operation": "outliers", "field_id": "amount"}, "upper_bound"),
                ({"operation": "distribution", "field_id": "amount", "buckets": 2}, "bucket_max"),
            ):
                out, _ = _run(box, query)
                self.assertEqual(out.evidence["currencies"].get(column), "INR", query["operation"])

    def test_ids_beyond_javascripts_safe_integers_reach_evidence_as_text(self) -> None:
        ids = pa.array([9007199254740993, 9007199254740993, 12, 12], pa.int64())
        with tempfile.TemporaryDirectory() as td:
            box = _box(td, {"sales": pa.table({"account_id": ids, "amount": [1.0, 2.0, 3.0, 4.0]})}, raw_record_egress=True)
            out, _ = _run(
                box,
                {
                    "operation": "aggregate",
                    "metrics": [{"alias": "total", "func": "sum", "field_id": "amount"}],
                    "group_by": ["account_id"],
                    "order_by": [{"field_id": "total", "direction": "asc"}],
                },
            )
            self.assertEqual(out.evidence["rows"], [["9007199254740993", 3.0], [12, 7.0]])


class TestCohortRetention(unittest.TestCase):
    VISITS = pa.table(
        {
            "customer": ["a", "a", "b", "b", "c", "c", "a", "d"],
            "visited_on": [date(2025, 1, 5), date(2025, 2, 7), date(2025, 1, 20), date(2025, 3, 1), date(2025, 2, 2), date(2025, 2, 9), date(2025, 3, 3), None],
        }
    )
    QUERY = {"operation": "cohort_retention", "table_id": "visits", "entity_field": "customer", "date_field": "visited_on", "grain": "month", "periods": 3}

    def _visits(self, td: str, query: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
        box = _box(td, {"visits": self.VISITS})
        out = box.execute(ToolCallResult("c", "run_query_ir", {"purpose": "p", **query}))
        return out, json.loads(out.content)

    def test_each_cohort_counts_who_came_back_each_month(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out, payload = self._visits(td, self.QUERY)
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["columns"], ["cohort", "period_number", "cohort_size", "active_count", "retention"])
            self.assertEqual(
                [(r[0][:7], *r[1:]) for r in payload["rows"]],
                [("2025-01", 0, 2, 2, 1.0), ("2025-01", 1, 2, 1, 0.5), ("2025-01", 2, 2, 2, 1.0), ("2025-02", 0, 1, 1, 1.0), ("2025-02", 1, 1, 0, 0.0)],
            )

    def test_two_visits_in_one_month_count_the_customer_once(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, payload = self._visits(td, {**self.QUERY, "filters": [{"field_id": "customer", "op": "eq", "value": "c"}]})
            self.assertEqual([(r[0][:7], *r[1:]) for r in payload["rows"]], [("2025-02", 0, 1, 1, 1.0)])

    def test_cohorts_can_be_picked_without_hiding_earlier_visits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, picked = self._visits(td, {**self.QUERY, "cohorts_from": "2025-02-01"})
            self.assertEqual([(r[0][:7], *r[1:]) for r in picked["rows"]], [("2025-02", 0, 1, 1, 1.0), ("2025-02", 1, 1, 0, 0.0)])
            _, filtered = self._visits(td, {**self.QUERY, "filters": [{"field_id": "visited_on", "op": "gte", "value": "2025-02-01"}]})
            self.assertEqual((filtered["rows"][0][0][:7], filtered["rows"][0][2]), ("2025-02", 2))
            failed, payload = self._visits(td, {**self.QUERY, "cohorts_from": "2025-03-01", "cohorts_to": "2025-01-01"})
            self.assertTrue(failed.is_error, payload)

    def test_bad_arguments_name_the_field(self) -> None:
        for bad, field in (({"grain": "year"}, "grain"), ({"periods": 0}, "periods"), ({"periods": True}, "periods"), ({"metric": {"alias": "x", "func": "sum", "field_id": "y"}}, "metric")):
            with self.assertRaises(QueryIRParseError) as ctx:
                parse_query_ir({"purpose": "p", **self.QUERY, **bad})
            self.assertEqual(ctx.exception.failed_fields, (field,))


class TestFunnel(unittest.TestCase):
    EVENTS = pa.table(
        {
            "user": ["a", "a", "b", "b", "c", "c", "d", "d", "e", "f"],
            "kind": ["view", "purchase", "purchase", "view", "view", "purchase", "view", "purchase", "login", "purchase"],
            "at": [
                "2026-03-01T10:00:00Z",
                "2026-03-01T11:00:00Z",
                "2026-03-01T09:00:00Z",
                "2026-03-01T10:00:00Z",
                "2026-03-01T12:00:00+05:30",
                "2026-03-01T07:00:00Z",
                "2026-03-01T10:00:00Z",
                "2026-03-11T10:00:00Z",
                "2026-03-01T10:00:00Z",
                None,
            ],
        }
    )
    QUERY = {"operation": "funnel", "table_id": "events", "entity_field": "user", "step_field": "kind", "date_field": "at", "steps": ["view", "purchase"]}

    def _events(self, td: str, query: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
        box = _box(td, {"events": self.EVENTS})
        out = box.execute(ToolCallResult("c", "run_query_ir", {"purpose": "p", **query}))
        return out, json.loads(out.content)

    def test_steps_count_only_in_order_comparing_times_as_instants(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out, payload = self._events(td, self.QUERY)
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["columns"][:5], ["step_number", "step", "entities", "conversion_from_start", "conversion_from_previous"])
            self.assertEqual([r[:5] for r in payload["rows"]], [[1, "view", 4, 1.0, None], [2, "purchase", 3, 0.75, 0.75]])
            self.assertEqual(payload["rows"][0][5], 0)

    def test_a_window_drops_steps_reached_too_late(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, payload = self._events(td, {**self.QUERY, "within_days": 7})
            self.assertEqual([r[:3] for r in payload["rows"]], [[1, "view", 4], [2, "purchase", 2]])

    def test_filters_narrow_who_enters_the_funnel(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, payload = self._events(td, {**self.QUERY, "filters": [{"field_id": "user", "op": "in", "value": ["a", "b"]}]})
            self.assertEqual([r[:3] for r in payload["rows"]], [[1, "view", 2], [2, "purchase", 1]])

    def test_bad_arguments_name_the_field(self) -> None:
        for bad, field in (
            ({"steps": ["view"]}, "steps"),
            ({"steps": ["view", "view"]}, "steps"),
            ({"steps": ["view", 3]}, "steps"),
            ({"within_days": -1}, "within_days"),
            ({"within_days": True}, "within_days"),
            ({"grain": "month"}, "grain"),
        ):
            with self.assertRaises(QueryIRParseError) as ctx:
                parse_query_ir({"purpose": "p", **self.QUERY, **bad})
            self.assertEqual(ctx.exception.failed_fields, (field,))


class TestTrend(unittest.TestCase):
    QUERY = {"operation": "trend", "date_field": "sold_on", "metric": {"alias": "revenue", "func": "sum", "field_id": "amount"}, "grain": "month", "window": 2}

    def test_monthly_values_moving_average_change_and_growth(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out, payload = _run(_toolbox(td), self.QUERY)
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["columns"], ["period", "revenue", "moving_average", "change", "growth", "running_total"])
            rows = payload["rows"]
            self.assertEqual([r[0][:7] for r in rows], ["2026-01", "2026-02", "2026-03", "2026-04"])
            self.assertEqual([r[1] for r in rows], [100.0, 200.0, 300.0, 1000.0])
            self.assertEqual([r[2] for r in rows], [100.0, 150.0, 250.0, 650.0])
            self.assertEqual([r[3] for r in rows], [None, 100.0, 100.0, 700.0])
            self.assertEqual(rows[1][4], 1.0)
            self.assertAlmostEqual(rows[3][4], 700 / 300)
            self.assertEqual([r[5] for r in rows], [100.0, 300.0, 600.0, 1600.0])

    def test_an_average_has_no_running_total(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, payload = _run(_toolbox(td), {**self.QUERY, "metric": {"alias": "revenue", "func": "avg", "field_id": "amount"}})
            self.assertNotIn("running_total", payload["columns"])

    def test_a_trend_is_charted_as_a_line_with_its_moving_average(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out, payload = _run(_toolbox(td), self.QUERY)
            charts = build_answer_charts([out.evidence], {payload["evidence_id"]})
            self.assertEqual(len(charts), 1)
            self.assertEqual((charts[0].chart_type, charts[0].x_field, charts[0].y_fields), ("line", "period", ("revenue", "moving_average")))

    def test_filters_apply_and_bad_arguments_name_the_field(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, north = _run(_toolbox(td), {**self.QUERY, "filters": [{"field_id": "region", "op": "eq", "value": "north"}]})
            self.assertEqual([r[1] for r in north["rows"]], [40.0, 120.0, 100.0, 1000.0])
        for bad, field in (({"grain": "fortnight"}, "grain"), ({"window": 0}, "window"), ({"group_by": ["region"]}, "group_by")):
            with self.assertRaises(QueryIRParseError) as ctx:
                parse_query_ir({"purpose": "p", "table_id": "sales", **self.QUERY, **bad})
            self.assertEqual(ctx.exception.failed_fields, (field,))

    def test_a_month_with_no_sales_is_a_period_of_its_own(self) -> None:
        sales = pa.table({"sold_on": [date(2026, 1, 5), date(2026, 3, 9)], "amount": [100.0, 300.0]})
        with tempfile.TemporaryDirectory() as td:
            box = _box(td, {"sales": sales})
            _, total = _run(box, self.QUERY)
            self.assertEqual(
                [(r[0][:7], *r[1:]) for r in total["rows"]],
                [("2026-01", 100.0, 100.0, None, None, 100.0), ("2026-02", 0.0, 50.0, -100.0, -1.0, 100.0), ("2026-03", 300.0, 150.0, 300.0, None, 400.0)],
            )
            _, average = _run(box, {**self.QUERY, "metric": {"alias": "revenue", "func": "avg", "field_id": "amount"}})
            self.assertEqual([r[1:4] for r in average["rows"]], [[100.0, 100.0, None], [None, 100.0, None], [300.0, 300.0, None]])

    def test_growth_from_a_loss_is_measured_against_its_size(self) -> None:
        sales = pa.table({"sold_on": [date(2026, 1, 5), date(2026, 2, 5), date(2026, 3, 5)], "amount": [-100.0, -50.0, 50.0]})
        with tempfile.TemporaryDirectory() as td:
            _, payload = _run(_box(td, {"sales": sales}), self.QUERY)
            self.assertEqual([r[4] for r in payload["rows"]], [None, 0.5, 2.0])

    def test_a_trend_can_start_from_a_date_while_earlier_periods_feed_its_average(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out, payload = _run(_toolbox(td), {**self.QUERY, "starting_from": "2026-03-01"})
            self.assertFalse(out.is_error, payload)
            self.assertEqual([(r[0][:7], r[1], r[2]) for r in payload["rows"]], [("2026-03", 300.0, 250.0), ("2026-04", 1000.0, 650.0)])
            self.assertNotIn("running_total", payload["columns"])

    def test_a_long_daily_trend_keeps_the_most_recent_days(self) -> None:
        first = date(2023, 1, 1)
        days = [first + timedelta(days=i) for i in range(1100)]
        sales = pa.table({"sold_on": days, "amount": [float(i) for i in range(1100)]})
        with tempfile.TemporaryDirectory() as td:
            out, payload = _run(_box(td, {"sales": sales}), {**self.QUERY, "grain": "day"})
            self.assertEqual(payload["status"], "partial")
            self.assertEqual(payload["row_count"], 1000)
            self.assertEqual([r[0][:10] for r in payload["rows"]][-2:], [days[-2].isoformat(), days[-1].isoformat()])
            self.assertEqual(payload["rows"][0][0][:10], days[-50].isoformat())
            self.assertEqual(payload["rows"][-1][1:], [1099.0, 1098.5, 1.0, 1 / 1098, 1099 * 1100 / 2])
            self.assertIn("most recent 50 periods", payload["note"])
            self.assertEqual(out.evidence["rows"][-1][0][:10], days[-1].isoformat())
            _, early = _run(_box(td, {"sales": sales}), {**self.QUERY, "grain": "day", "starting_from": "2023-03-01", "limit": 3})
            self.assertEqual([r[0][:10] for r in early["rows"]], ["2023-03-01", "2023-03-02", "2023-03-03"])
            self.assertIn("first 3 periods from starting_from", early["note"])

    def test_text_dates_are_read_in_the_business_time_zone_and_unreadable_ones_counted(self) -> None:
        sales = pa.table(
            {
                "sold_on": ["2026-01-31T23:00:00+05:30", "2026-02-01T01:00:00+05:30", "2026-02-01T00:30:00+00:00", "soon", None],
                "amount": [10.0, 20.0, 40.0, 80.0, 160.0],
            }
        )
        with tempfile.TemporaryDirectory() as td:
            out, payload = _run(_box(td, {"sales": sales}, business_timezone="Asia/Kolkata"), self.QUERY)
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["columns"], ["period", "revenue", "moving_average", "change", "growth", "running_total", "unreadable_dates"])
            self.assertEqual([(r[0][:7], r[1], r[6]) for r in payload["rows"]], [("2026-01", 10.0, 1), ("2026-02", 60.0, 1)])

    def test_a_text_date_column_with_no_readable_date_is_an_error_not_an_empty_trend(self) -> None:
        sales = pa.table({"sold_on": ["31/01/2026", "02/02/2026"], "amount": [10.0, 20.0]})
        compare = {
            "operation": "compare_periods", "date_field": "sold_on", "metric": {"alias": "revenue", "func": "sum", "field_id": "amount"},
            "current_start": "2026-02-01", "current_end": "2026-02-28", "previous_start": "2026-01-01", "previous_end": "2026-01-31",
        }
        with tempfile.TemporaryDirectory() as td:
            box = _box(td, {"sales": sales})
            for query in (self.QUERY, compare):
                out, payload = _run(box, query)
                self.assertTrue(out.is_error, payload)
                self.assertIn("None of the 2 values of date_field could be read as a date", payload["safe_message"])


class TestContributionBreakdown(unittest.TestCase):
    def test_each_region_carries_its_share_of_the_whole_even_past_the_limit(self) -> None:
        query = {"operation": "contribution_breakdown", "metric": {"alias": "revenue", "func": "sum", "field_id": "amount"}, "dimension_field": "region", "limit": 1}
        with tempfile.TemporaryDirectory() as td:
            _, payload = _run(_toolbox(td), query)
            self.assertEqual(payload["columns"], ["region", "revenue", "share"])
            self.assertEqual(payload["rows"][0][:2], ["north", 1260.0])
            self.assertAlmostEqual(payload["rows"][0][2], 1260 / 1600)
            _, average = _run(_toolbox(td), {**query, "metric": {"alias": "revenue", "func": "avg", "field_id": "amount"}})
            self.assertNotIn("share", average["columns"])


class TestComparePeriods(unittest.TestCase):
    def test_the_prompt_example_covers_march_without_the_first_of_april(self) -> None:
        _, found, rest = RUN_QUERY_TOOL.description.partition("Example, this March against last March: ")
        self.assertTrue(found and rest.startswith("{"))
        example = json.loads(rest[: rest.index("}\n") + 1])
        query = {
            **{k: v for k, v in example.items() if k.endswith(("_start", "_end"))},
            "operation": "compare_periods",
            "date_field": "sold_on",
            "metric": {"alias": "revenue", "func": "sum", "field_id": "amount"},
        }
        with tempfile.TemporaryDirectory() as td:
            out, payload = _run(_toolbox(td), query)
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["rows"], [[300.0, 0.0]])

    def test_grouped_periods_list_the_groups_active_in_them_largest_first(self) -> None:
        idle = [f"C{i:04d}" for i in range(1500)]
        active = {"A1": 5.0, "A2": 50.0, "A3": 20.0, "A4": 1.0, "A5": 0.0}
        customers = [*idle, *active, "A5"]
        sold_on = [date(2024, 6, 1)] * len(idle) + [date(2026, 3, 10)] * 4 + [date(2026, 2, 10), date(2025, 3, 3)]
        amounts = [1.0] * len(idle) + [*active.values(), 7.0]
        sales = pa.table({"customer": customers, "sold_on": sold_on, "amount": amounts})
        query = {
            "operation": "compare_periods", "date_field": "sold_on", "metric": {"alias": "revenue", "func": "sum", "field_id": "amount"},
            "group_by": ["customer"], "limit": 3,
            "current_start": "2026-01-01", "current_end": "2026-03-31", "previous_start": "2025-01-01", "previous_end": "2025-03-31",
        }
        with tempfile.TemporaryDirectory() as td:
            out, payload = _run(_box(td, {"sales": sales}, raw_record_egress=True), query)
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["rows"], [["A2", 50.0, 0.0], ["A3", 20.0, 0.0], ["A1", 5.0, 0.0]])
            _, every = _run(_box(td, {"sales": sales}, raw_record_egress=True), {**query, "limit": 50})
            self.assertEqual([r[0] for r in every["rows"]], ["A2", "A3", "A1", "A4", "A5"])
            self.assertEqual(every["rows"][-1], ["A5", 0.0, 7.0])

    def test_distinct_counts_compare_without_counting_anyone_twice(self) -> None:
        sales = pa.table(
            {
                "customer": ["A", "A", "B", "A", "C", "C"],
                "sold_on": [date(2026, 3, 1), date(2026, 3, 9), date(2026, 3, 20), date(2025, 3, 2), date(2025, 3, 4), date(2025, 3, 30)],
                "amount": [1.0] * 6,
            }
        )
        query = {
            "operation": "compare_periods", "date_field": "sold_on", "metric": {"alias": "buyers", "func": "count_distinct", "field_id": "customer"},
            "current_start": "2026-03-01", "current_end": "2026-03-31", "previous_start": "2025-03-01", "previous_end": "2025-03-31",
        }
        with tempfile.TemporaryDirectory() as td:
            out, payload = _run(_box(td, {"sales": sales}), query)
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["rows"], [[2, 2]])


class TestReconciliationLookup(unittest.TestCase):
    def test_mismatches_come_first_and_are_counted_over_every_key(self) -> None:
        keys = [f"K{i:05d}" for i in range(3000)]
        mismatched = {"K00007": 5.0, "K01500": -2.0, "K02999": 40.0}
        tables = {
            "ledger": pa.table({"key": keys, "amount": [10.0] * len(keys)}),
            "bank": pa.table({"key": keys, "amount": [10.0 - mismatched.get(k, 0.0) for k in keys]}),
        }
        with tempfile.TemporaryDirectory() as td:
            box = _box(td, tables, raw_record_egress=True)
            query = {
                "operation": "reconciliation_lookup", "purpose": "p", "left_table_id": "ledger", "right_table_id": "bank",
                "left_key": "key", "right_key": "key", "left_amount_field": "amount", "right_amount_field": "amount",
            }
            out = box.execute(ToolCallResult("c", "run_query_ir", query))
            payload = json.loads(out.content)
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["columns"], ["match_key", "left_total", "right_total", "variance", "mismatched_keys", "keys_compared"])
            self.assertEqual([(r[0], r[3]) for r in payload["rows"][:4]], [("K02999", 40.0), ("K00007", 5.0), ("K01500", -2.0), ("K00000", 0.0)])
            self.assertEqual((payload["rows"][0][4], payload["rows"][0][5]), (3, 3000))

    def _reconcile(self, td: str, ledger: pa.Table, bank: pa.Table) -> tuple[Any, dict]:
        box = _box(td, {"ledger": ledger, "bank": bank}, raw_record_egress=True)
        query = {
            "operation": "reconciliation_lookup", "purpose": "p", "left_table_id": "ledger", "right_table_id": "bank",
            "left_key": "key", "right_key": "key", "left_amount_field": "amount", "right_amount_field": "amount",
        }
        out = box.execute(ToolCallResult("c", "run_query_ir", query))
        return out, json.loads(out.content)

    def test_a_text_amount_is_refused_as_an_invalid_argument(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out, payload = self._reconcile(
                td, pa.table({"key": ["a"], "amount": ["10"]}), pa.table({"key": ["a"], "amount": [10.0]})
            )
            self.assertTrue(out.is_error)
            self.assertEqual((payload["code"], payload["failed_fields"]), ("INVALID_ARGUMENT", ["left_amount_field"]))
            self.assertNotIn("Binder", payload["safe_message"])

    def test_a_number_key_matches_the_same_key_stored_as_text(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out, payload = self._reconcile(
                td, pa.table({"key": [1, 2], "amount": [10.0, 5.0]}), pa.table({"key": ["1", "3"], "amount": [10.0, 7.0]})
            )
            self.assertFalse(out.is_error, payload)
            self.assertEqual(
                sorted(tuple(r[:4]) for r in payload["rows"]), [("1", 10.0, 10.0, 0.0), ("2", 5.0, 0.0, 5.0), ("3", 0.0, 7.0, -7.0)]
            )


class TestOutputColumnNames(unittest.TestCase):
    def test_metric_aliases_that_collide_are_refused(self) -> None:
        cases = [
            {"metrics": [{"alias": "region", "func": "sum", "field_id": "amount"}], "group_by": ["region"]},
            {"metrics": [{"alias": "total", "func": "sum", "field_id": "amount"}, {"alias": "Total", "func": "max", "field_id": "amount"}]},
        ]
        with tempfile.TemporaryDirectory() as td:
            box = _toolbox(td)
            for query in cases:
                out, payload = _run(box, {"operation": "aggregate", **query})
                self.assertTrue(out.is_error, query)
                self.assertEqual(payload["code"], "INVALID_ARGUMENT")
                self.assertIn("metrics", payload["failed_fields"])
                self.assertIn("two columns named", payload["safe_message"])


class TestCalculatePrecision(unittest.TestCase):
    def test_a_tiny_result_keeps_its_significant_digits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td, {"sales": pa.table({"region": ["north", "south"], "amount": [4e-11, 1.0]})})
            _, totals = _run(box, {
                "operation": "aggregate", "metrics": [{"alias": "total", "func": "sum", "field_id": "amount"}],
                "group_by": ["region"], "order_by": [{"field_id": "region", "direction": "asc"}],
            })
            ref = {"evidence_id": totals["evidence_id"], "row": 0, "column": "total"}
            out = box.execute(ToolCallResult("c", "calculate", {"operation": "sum", "purpose": "p", "values": [ref]}))
            self.assertFalse(out.is_error, out.content)
            self.assertEqual(json.loads(out.content)["result"], "0.00000000004")

class TestPercentiles(unittest.TestCase):
    def test_overall_and_per_group(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _toolbox(td)
            out, overall = _run(box, {"operation": "percentiles", "field_id": "amount", "percentiles": [0.5, 0.9]})
            self.assertFalse(out.is_error, overall)
            self.assertEqual(overall["columns"], ["p50", "p90", "value_count"])
            self.assertEqual(overall["rows"][0][0], 90.0)
            self.assertEqual(overall["rows"][0][2], 8)
            _, grouped = _run(box, {"operation": "percentiles", "field_id": "amount", "percentiles": [0.5], "group_by": ["region"]})
            self.assertEqual(grouped["rows"], [["north", 100.0, 5], ["south", 80.0, 3]])

    def test_text_columns_and_bad_percentiles_are_refused_without_charge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            budget = ToolBudget(5, 5)
            out, payload = _run(_toolbox(td, budget), {"operation": "percentiles", "field_id": "region"})
            self.assertTrue(out.is_error)
            self.assertEqual(payload["failed_fields"], ["field_id"])
            self.assertIn("needs a numeric column", payload["safe_message"])
        with self.assertRaises(QueryIRParseError) as ctx:
            parse_query_ir({"operation": "percentiles", "purpose": "p", "table_id": "sales", "field_id": "amount", "percentiles": [50]})
        self.assertEqual(ctx.exception.failed_fields, ("percentiles",))


class TestOutliers(unittest.TestCase):
    def test_counts_values_beyond_the_interquartile_fences(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _toolbox(td)
            out, payload = _run(box, {"operation": "outliers", "field_id": "amount"})
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["columns"], ["q1", "q3", "lower_bound", "upper_bound", "outlier_count", "value_count", "min_value", "max_value"])
            row = dict(zip(payload["columns"], payload["rows"][0]))
            self.assertEqual((row["outlier_count"], row["value_count"], row["max_value"]), (1, 8, 950.0))
            self.assertLess(row["upper_bound"], 950.0)
            _, grouped = _run(box, {"operation": "outliers", "field_id": "amount", "group_by": ["region"]})
            by_region = {r[0]: dict(zip(grouped["columns"], r)) for r in grouped["rows"]}
            self.assertEqual((by_region["north"]["outlier_count"], by_region["south"]["outlier_count"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
