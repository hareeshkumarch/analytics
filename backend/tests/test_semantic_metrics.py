"""Approved metric definitions drive queries: resolution, user metrics, carry-over on re-import (docs/semantic-layer.md)."""

import base64
import json
import tempfile
import unittest
from datetime import date

import pyarrow as pa
import pyarrow.ipc as pa_ipc
import pytest
from fastapi.testclient import TestClient

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.api.main import create_app
from app.application.ports.providers import ToolCallResult
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget, matched_metric_ids
from app.application.services.semantic_metrics import (
    MetricDefinitionError,
    carry_over_definitions,
    definition_polarity,
    metric_parts,
    metric_polarity,
    readable_expression,
    resolve_metric_refs,
)
from app.bootstrap.container import build_container
from app.domain.errors import QueryValidationError
from app.domain.polarity import read_polarity
from app.domain.query_ir import (
    AggregateFunction as F,
    AggregateMetricSpec,
    AggregateQueryIR,
    FilterOperator,
    FilterPredicate,
    QueryIRParseError,
    TrendQueryIR,
    parse_query_ir,
)

# Paid north 100 + paid south 250 = 350 paid; refunded 40; 4 orders.
ROWS = [
    (date(2026, 1, 5), "north", "paid", 100.0),
    (date(2026, 1, 20), "south", "paid", 250.0),
    (date(2026, 2, 3), "north", "refunded", 40.0),
    (date(2026, 2, 9), "south", "pending", None),
]
NET_SALES = {
    "metric_id": "net_sales",
    "display_name": "Net sales",
    "expression": "SUM(amount) WHERE status = 'paid'",
    "grain": "orders",
    "unit": "USD",
    "func": "sum",
    "field_id": "amount",
    "filters": [{"field_id": "status", "op": "eq", "value": "paid"}],
}
ORDER_COUNT = {"metric_id": "orders__row_count", "display_name": "Orders count", "expression": "COUNT(*)", "grain": "orders", "unit": "count"}
GROSS = {"metric_id": "orders__amount__sum", "display_name": "Orders total amount", "expression": "SUM(amount)", "grain": "orders", "unit": "units"}
SEMANTICS = {"semantic_version_id": "sem_1", "approved": True, "metrics": [NET_SALES, ORDER_COUNT, GROSS]}


def _toolbox(td: str, semantics: dict | None = SEMANTICS) -> AnalyticsToolbox:
    c = build_container(artifact_root=td)
    table = pa.table(
        {
            "ordered_on": [r[0] for r in ROWS],
            "region": [r[1] for r in ROWS],
            "status": [r[2] for r in ROWS],
            "amount": [r[3] for r in ROWS],
        }
    )
    sink = pa.BufferOutputStream()
    with pa_ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    staged = c.artifacts.stage_bytes("job_o", "orders.arrow", sink.getvalue().to_pybytes(), "application/octet-stream")
    c.artifacts.publish_staged("job_o", staged, "art_o__orders")
    snapshot = {
        "snapshot_id": "snap_orders",
        "table_artifacts": {"orders": "art_o__orders"},
        "table_details": [
            {
                "name": "orders",
                "row_count": len(ROWS),
                "columns": [
                    {"name": "ordered_on", "type": "date32[day]", "nullable": True},
                    {"name": "region", "type": "string", "nullable": True},
                    {"name": "status", "type": "string", "nullable": True},
                    {"name": "amount", "type": "double", "nullable": True},
                ],
            }
        ],
    }
    engine = SnapshotQueryEngine(c.artifacts, SqlGlotQueryCompiler())
    return AnalyticsToolbox(engine=engine, snapshot=snapshot, semantics=semantics, budget=ToolBudget(20, 20))


def _run(box: AnalyticsToolbox, query: dict):
    out = box.execute(ToolCallResult("c", "run_query_ir", {"purpose": "p", "table_id": "orders", **query}))
    return out, json.loads(out.content)


class TestMetricParts:
    @pytest.mark.parametrize(
        "definition, expected",
        [
            ({"expression": "SUM(amount)"}, (F.SUM, "amount")),
            ({"expression": "COUNT(DISTINCT fee_id)"}, (F.COUNT_DISTINCT, "fee_id")),
            ({"expression": "COUNT(*)"}, (F.COUNT, "*")),
            ({"expression": "SUM(Amount (INR))"}, (F.SUM, "Amount (INR)")),
            ({"expression": "avg( price )"}, (F.AVG, "price")),
            ({"func": "max", "field_id": "amount", "expression": "anything"}, (F.MAX, "amount")),
        ],
    )
    def test_reads_structured_and_older_definitions(self, definition: dict, expected: tuple) -> None:
        assert metric_parts(definition) == expected

    @pytest.mark.parametrize("expression", ["SUM(a) / SUM(b)", "SUM(*)", "AVG(DISTINCT a)", "amount", "", "SUM( )"])
    def test_refuses_what_it_cannot_compute(self, expression: str) -> None:
        with pytest.raises(MetricDefinitionError):
            metric_parts({"expression": expression})

    def test_long_whitespace_is_parsed_in_linear_time(self) -> None:
        import time

        started = time.perf_counter()
        for text in ("SUM(" + " " * 20000 + "x", "SUM(" + " " * 20000 + "x" + " " * 20000 + ")"):
            try:
                metric_parts({"expression": text})
            except MetricDefinitionError:
                pass
        assert time.perf_counter() - started < 0.5  # the old pattern took ~10s at 2,000 spaces

    def test_readable_expression(self) -> None:
        filters = (FilterPredicate("status", FilterOperator.EQ, "paid"), FilterPredicate("region", FilterOperator.IN, ["n", "s"]))
        assert readable_expression(F.SUM, "amount", filters) == "SUM(amount) WHERE status = 'paid' AND region IN ('n', 's')"
        assert readable_expression(F.COUNT, "*") == "COUNT(*)"


UP, DOWN, NEITHER = "higher_is_better", "lower_is_better", "neutral"


class TestPolarity:
    @pytest.mark.parametrize(
        ("name", "table", "expected"),
        [
            ("Net sales", "orders", UP),
            ("Orders total amount (INR)", "orders", UP),
            ("Orders count", "orders", UP),
            ("conversion_rate", "visits", UP),
            ("Refunded amount", "orders", DOWN),
            ("Refunds total amount (INR)", "refunds", DOWN),
            ("total", "refunds", DOWN),
            ("Churned customers", "customers", DOWN),
            ("Average days to deliver", "orders", DOWN),
            ("Sales after refunds", "orders", UP),
            ("Net revenue excluding cancelled orders", "orders", UP),
            ("Orders total discount", "orders", NEITHER),
            ("Average temperature", "readings", NEITHER),
            ("Latest value", "readings", NEITHER),
        ],
    )
    def test_a_name_tells_whether_a_rise_is_good(self, name: str, table: str, expected: str) -> None:
        assert read_polarity(name, table) == expected

    def test_counting_only_unwanted_rows_turns_it_around(self) -> None:
        refunded = FilterPredicate("status", FilterOperator.EQ, "refunded")
        assert metric_polarity("Orders", "orders", ()) == UP
        assert metric_polarity("Orders", "orders", (refunded,)) == DOWN
        assert metric_polarity("Orders", "orders", (FilterPredicate("status", FilterOperator.IN, ("paid", "cancelled")),)) == DOWN
        assert metric_polarity("Orders", "orders", (FilterPredicate("status", FilterOperator.NEQ, "refunded"),)) == UP

    def test_what_people_set_wins(self) -> None:
        assert definition_polarity(NET_SALES) == UP
        assert definition_polarity({**NET_SALES, "polarity": NEITHER}) == NEITHER
        assert definition_polarity({**NET_SALES, "filters": "status = paid"}) == UP


class TestResolve:
    def test_metric_id_becomes_the_approved_aggregate_and_filters(self) -> None:
        ir = parse_query_ir({"operation": "aggregate", "table_id": "orders", "metrics": [{"alias": "net", "metric_id": "net_sales"}], "group_by": ["region"]})
        resolved, used = resolve_metric_refs(ir, SEMANTICS)
        assert used == ["net_sales"]
        assert isinstance(resolved, AggregateQueryIR)
        assert resolved.metrics[0] == AggregateMetricSpec("net", F.SUM, "amount", "net_sales")
        assert resolved.filters == (FilterPredicate("status", FilterOperator.EQ, "paid"),)

    def test_single_metric_operations_and_default_alias(self) -> None:
        ir = parse_query_ir({"operation": "trend", "table_id": "orders", "date_field": "ordered_on", "metric": {"metric_id": "net_sales"}})
        resolved, _ = resolve_metric_refs(ir, SEMANTICS)
        assert isinstance(resolved, TrendQueryIR)
        assert (resolved.metric.alias, resolved.metric.field_id) == ("net_sales", "amount")
        assert len(resolved.filters) == 1

    @pytest.mark.parametrize(
        "query, semantics, message",
        [
            ({"metrics": [{"alias": "x", "metric_id": "nope"}]}, SEMANTICS, "Unknown metric_id"),
            ({"table_id": "refunds", "metrics": [{"alias": "x", "metric_id": "net_sales"}]}, SEMANTICS, "set table_id to 'orders'"),
            ({"metrics": [{"alias": "x", "metric_id": "net_sales"}]}, {**SEMANTICS, "approved": False}, "not approved"),
            (
                {"metrics": [{"alias": "net", "metric_id": "net_sales"}, {"alias": "gross", "metric_id": "orders__amount__sum"}]},
                SEMANTICS,
                "different built-in filters",
            ),
        ],
    )
    def test_refusals_name_the_fix(self, query: dict, semantics: dict, message: str) -> None:
        ir = parse_query_ir({"operation": "aggregate", "table_id": "orders", **query})
        with pytest.raises(QueryIRParseError, match=message):
            resolve_metric_refs(ir, semantics)

    def test_metric_id_and_func_together_are_refused(self) -> None:
        with pytest.raises(QueryIRParseError, match="not both"):
            parse_query_ir({"operation": "aggregate", "table_id": "orders", "metrics": [{"alias": "x", "metric_id": "net_sales", "func": "sum", "field_id": "amount"}]})

    def test_plain_queries_are_untouched(self) -> None:
        ir = parse_query_ir({"operation": "aggregate", "table_id": "orders", "metrics": [{"alias": "x", "func": "sum", "field_id": "amount"}]})
        assert resolve_metric_refs(ir, SEMANTICS) == (ir, [])

    def test_a_plain_sum_is_not_labelled_as_a_filtered_metric(self) -> None:
        plain = parse_query_ir({"operation": "aggregate", "table_id": "orders", "metrics": [{"alias": "x", "func": "sum", "field_id": "amount"}]})
        assert matched_metric_ids(plain, SEMANTICS) == ["orders__amount__sum"]
        paid = parse_query_ir({**{"operation": "aggregate", "table_id": "orders"}, "metrics": [{"alias": "x", "func": "sum", "field_id": "amount"}], "filters": [{"field_id": "status", "op": "eq", "value": "paid"}]})
        assert matched_metric_ids(paid, SEMANTICS) == ["net_sales"]  # the most specific match, not also the gross total
        by_id = parse_query_ir({"operation": "aggregate", "table_id": "orders", "metrics": [{"alias": "x", "metric_id": "net_sales"}]})
        resolved, _ = resolve_metric_refs(by_id, SEMANTICS)
        assert matched_metric_ids(resolved, SEMANTICS) == ["net_sales"]


class TestCompilerRowCount(unittest.TestCase):
    def test_star_counts_rows_and_only_with_count(self) -> None:
        schemas_snapshot = {"table_details": [{"name": "t", "row_count": 1, "columns": [{"name": "d", "type": "date32[day]"}, {"name": "a", "type": "double"}]}]}
        from app.adapters.query.snapshot_engine import table_schemas

        schemas = table_schemas(schemas_snapshot)
        compiled = SqlGlotQueryCompiler().compile(AggregateQueryIR(table_id="t", metrics=(AggregateMetricSpec("n", F.COUNT, "*"),)), schemas)
        self.assertIn("COUNT(1)", compiled.sql)
        with self.assertRaisesRegex(QueryValidationError, "can only be counted"):
            SqlGlotQueryCompiler().compile(AggregateQueryIR(table_id="t", metrics=(AggregateMetricSpec("n", F.SUM, "*"),)), schemas)
        with self.assertRaisesRegex(QueryValidationError, "not resolved"):
            SqlGlotQueryCompiler().compile(AggregateQueryIR(table_id="t", metrics=(AggregateMetricSpec("n", F.SUM, "", "m1"),)), schemas)


class TestToolRunsApprovedMetrics(unittest.TestCase):
    def test_metric_id_query_computes_the_approved_figure_and_records_it(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _toolbox(td)
            out, payload = _run(box, {"operation": "aggregate", "metrics": [{"alias": "net", "metric_id": "net_sales"}]})
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["rows"], [[350.0]])  # paid only: the built-in filter was applied
            self.assertIn("net_sales", out.evidence["metric_ids"])
            out, payload = _run(box, {"operation": "aggregate", "metrics": [{"alias": "orders", "metric_id": "orders__row_count"}]})
            self.assertEqual(payload["rows"], [[4]])
            out, payload = _run(
                box,
                {"operation": "compare_periods", "date_field": "ordered_on", "metric": {"alias": "n", "metric_id": "orders__row_count"},
                 "current_start": "2026-02-01", "current_end": "2026-03-01", "previous_start": "2026-01-01", "previous_end": "2026-02-01"},
            )
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["rows"], [[2, 2]])

    def test_bad_reference_is_a_free_to_fix_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _toolbox(td)
            out, payload = _run(box, {"operation": "aggregate", "metrics": [{"alias": "x", "metric_id": "made_up"}]})
            self.assertTrue(out.is_error)
            self.assertEqual(payload["status"], "failed")
            self.assertIn("Unknown metric_id", payload["safe_message"])
            self.assertIn("not counted against the budget", payload["safe_message"])

    def test_inspect_schema_lists_metric_ids_and_filters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = _toolbox(td).execute(ToolCallResult("c", "inspect_schema", {}))
            listed = {m["metric_id"]: m for m in json.loads(out.content)["metric_definitions"]}
            self.assertEqual(listed["net_sales"]["filters"], NET_SALES["filters"])
            self.assertEqual(listed["net_sales"]["table"], "orders")


SETTLED_FILTER = {"field_id": "status", "op": "in", "value": ["paid", "refunded"]}
SETTLED = {"metric_id": "settled", "display_name": "Settled", "grain": "orders", "func": "sum", "field_id": "amount", "filters": [SETTLED_FILTER]}
SETTLED_SEMANTICS = {**SEMANTICS, "metrics": [*SEMANTICS["metrics"], SETTLED]}


class TestInFilters(unittest.TestCase):
    def test_in_filter_query_runs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _toolbox(td)
            for value, expected in ((["north", "south"], 390.0), (["south"], 250.0)):
                out, payload = _run(
                    box,
                    {"operation": "aggregate", "metrics": [{"alias": "x", "func": "sum", "field_id": "amount"}],
                     "filters": [{"field_id": "region", "op": "in", "value": value}]},
                )
                self.assertFalse(out.is_error, payload)
                self.assertEqual(payload["rows"], [[expected]])

    def test_an_approved_in_metric_leaves_other_queries_on_its_table_working(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _toolbox(td, SETTLED_SEMANTICS)
            out, payload = _run(box, {"operation": "aggregate", "metrics": [{"alias": "n", "func": "count", "field_id": "*"}]})
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["rows"], [[4]])
            out, payload = _run(box, {"operation": "aggregate", "metrics": [{"alias": "s", "metric_id": "settled"}]})
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["rows"], [[390.0]])
            self.assertIn("settled", out.evidence["metric_ids"])

    def test_a_malformed_stored_metric_only_fails_itself(self) -> None:
        broken = {**SETTLED, "metric_id": "broken", "filters": [{"field_id": "status", "op": "in", "value": [["paid"]]}]}
        with tempfile.TemporaryDirectory() as td:
            box = _toolbox(td, {**SEMANTICS, "metrics": [*SEMANTICS["metrics"], broken]})
            out, payload = _run(box, {"operation": "aggregate", "metrics": [{"alias": "x", "func": "sum", "field_id": "amount"}]})
            self.assertFalse(out.is_error, payload)
            self.assertEqual(payload["rows"], [[390.0]])
            out, payload = _run(box, {"operation": "aggregate", "metrics": [{"alias": "b", "metric_id": "broken"}]})
            self.assertTrue(out.is_error)
            self.assertIn("can't be computed", payload["safe_message"])

    def test_a_query_with_the_same_in_filter_is_matched_to_the_metric(self) -> None:
        ir = parse_query_ir({"operation": "aggregate", "table_id": "orders", "metrics": [{"alias": "x", "func": "sum", "field_id": "amount"}], "filters": [SETTLED_FILTER]})
        assert matched_metric_ids(ir, SETTLED_SEMANTICS) == ["settled"]

    def test_in_values_are_bound_as_parameters(self) -> None:
        compiled = _compile_status_in(["paid", "x'); DROP TABLE orders; --"])
        self.assertIn("IN (?, ?)", compiled.sql)
        self.assertNotIn("DROP", compiled.sql)
        self.assertEqual(list(compiled.parameters), ["paid", "x'); DROP TABLE orders; --"])

    def test_bad_in_values_are_refused_with_the_fix(self) -> None:
        for value, message in (
            ([], "non-empty list"),
            ("paid", "non-empty list"),
            (["paid", None], "is_null"),
            (["paid", ["refunded"]], "text, numbers or booleans"),
            (["paid", 1], "one kind"),
        ):
            with self.subTest(value=value), self.assertRaisesRegex(QueryValidationError, message):
                _compile_status_in(value)


def _compile_status_in(value: object):
    from app.adapters.query.snapshot_engine import table_schemas

    schemas = table_schemas({"table_details": [{"name": "orders", "row_count": 1, "columns": [{"name": "status", "type": "string"}]}]})
    ir = AggregateQueryIR(
        table_id="orders",
        metrics=(AggregateMetricSpec("n", F.COUNT, "*"),),
        filters=(FilterPredicate("status", FilterOperator.IN, value),),
    )
    return SqlGlotQueryCompiler().compile(ir, schemas)


def _tables(**tables: list[str]) -> list[dict]:
    return [{"name": name, "columns": [{"name": c} for c in cols]} for name, cols in tables.items()]


class TestCarryOver:
    PROPOSED = [
        {"metric_id": "orders__amount__sum", "expression": "SUM(amount)", "grain": "orders"},
        {"metric_id": "orders__tax__sum", "expression": "SUM(tax)", "grain": "orders"},
        {"metric_id": "orders__fee__sum", "expression": "SUM(fee)", "grain": "orders"},
    ]

    def test_keeps_what_still_fits_adds_new_columns_and_respects_removals(self) -> None:
        previous = [
            {**self.PROPOSED[0], "display_name": "Gross sales"},  # renamed by the user
            NET_SALES,  # user metric with a filter
            {"metric_id": "custom_gone", "func": "sum", "field_id": "discount", "grain": "orders"},  # column dropped
        ]
        old = _tables(orders=["amount", "status", "tax", "discount"])  # tax existed but its proposal was removed
        new = _tables(orders=["amount", "status", "tax", "fee"])  # fee is new
        result = carry_over_definitions(self.PROPOSED, previous, old, new)
        ids = [m["metric_id"] for m in result]
        assert ids == ["orders__amount__sum", "net_sales", "orders__fee__sum"]
        assert result[0]["display_name"] == "Gross sales"

    def test_first_import_is_just_the_proposals(self) -> None:
        assert carry_over_definitions(self.PROPOSED, None, None, _tables(orders=["amount"])) == self.PROPOSED


class TestDefinitionsApi(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(build_container(artifact_root=self._td.name)))
        self.snap = self.client.post("/api/v1/workspaces/ws1/samples/inr_acceptance/import").json()["snapshot"]
        self.path = f"/api/v1/workspaces/ws1/semantics/{self.snap['snapshot_id']}"

    def tearDown(self) -> None:
        self._td.cleanup()

    def _add(self, metric: dict) -> object:
        version = self.client.get(self.path).json()["version"]
        return self.client.patch(self.path, json={"expected_version": version, "add_metrics": [metric]})

    def test_users_add_a_filtered_metric_and_it_is_stored_structured(self) -> None:
        res = self._add({"display_name": "Paid order value", "table": "orders", "func": "sum", "field_id": "amount_inr",
                         "filters": [{"field_id": "status", "op": "eq", "value": "paid"}], "currency": "inr"})
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertFalse(body["approved"])
        added = next(m for m in body["metrics"] if m["display_name"] == "Paid order value")
        self.assertTrue(added["metric_id"].startswith("custom_"))
        self.assertEqual((added["func"], added["field_id"], added["currency"], added["unit"]), ("sum", "amount_inr", "INR", "INR"))
        self.assertEqual(added["expression"], "SUM(amount_inr) WHERE status = 'paid'")
        rows = self._add({"display_name": "Orders", "table": "orders", "func": "count", "field_id": "*"})
        self.assertEqual(rows.status_code, 200, rows.text)
        inherited = self._add({"display_name": "Refunded value", "table": "refunds", "func": "sum", "field_id": "amount_inr"}).json()
        refunded = next(m for m in inherited["metrics"] if m["display_name"] == "Refunded value")
        self.assertEqual((refunded["currency"], refunded["unit"]), ("INR", "INR"))  # from the column detected at import

    def test_invalid_metrics_are_refused_with_the_reason(self) -> None:
        for metric, reason in [
            ({"display_name": "Bad", "table": "orders", "func": "sum", "field_id": "status"}, "numeric column"),
            ({"display_name": "Bad", "table": "orders", "func": "sum", "field_id": "nope"}, "Unknown field_id"),
            ({"display_name": "Bad", "table": "nope", "func": "count", "field_id": "*"}, "Unknown table_id"),
            ({"display_name": "Bad", "table": "orders", "func": "sum", "field_id": "amount_inr", "filters": [{"field_id": "status", "op": "in", "value": "paid"}]}, "non-empty list"),
            ({"display_name": "Bad", "table": "orders", "func": "count_distinct", "field_id": "*"}, "can only be counted"),
        ]:
            res = self._add(metric)
            self.assertEqual(res.status_code, 422, res.text)
            self.assertIn(reason, res.text)

    def test_people_can_say_whether_a_rise_is_good(self) -> None:
        def polarities() -> dict[str, str]:
            return {m["display_name"]: m["polarity"] for m in self.client.get(self.path).json()["metrics"]}

        read = polarities()
        self.assertEqual((read["Orders total amount (INR)"], read["Refunds total amount (INR)"]), (UP, DOWN))
        res = self._add({"display_name": "Late orders", "table": "orders", "func": "count", "field_id": "*", "polarity": NEITHER})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(polarities()["Late orders"], NEITHER)
        sem = self.client.get(self.path).json()
        orders = next(m for m in sem["metrics"] if m["display_name"] == "Orders total amount (INR)")
        edit = {"metric_id": orders["metric_id"], "display_name": "Order cost", "polarity": NEITHER}
        body = {"expected_version": sem["version"], "metrics": [edit]}
        self.assertEqual(self.client.patch(self.path, json=body).json()["metrics"][0]["polarity"], NEITHER)
        self.assertEqual(polarities()["Order cost"], NEITHER)
        renamed = {"expected_version": sem["version"] + 1, "metrics": [{**edit, "display_name": "Order value", "polarity": None}]}
        self.assertEqual(self.client.patch(self.path, json=renamed).status_code, 200)
        self.assertEqual(polarities()["Order value"], NEITHER)
        again = self.client.post("/api/v1/workspaces/ws1/samples/inr_acceptance/import").json()["snapshot"]
        carried = self.client.get(f"/api/v1/workspaces/ws1/semantics/{again['snapshot_id']}").json()["metrics"]
        self.assertEqual(next(m["polarity"] for m in carried if m["display_name"] == "Late orders"), NEITHER)
        wrong = {**renamed, "metrics": [{**edit, "polarity": "sideways"}]}
        self.assertEqual(self.client.patch(self.path, json=wrong).status_code, 422)

    def test_reimport_carries_user_metrics_and_renames_over(self) -> None:
        self._add({"display_name": "Paid order value", "table": "orders", "func": "sum", "field_id": "amount_inr",
                   "filters": [{"field_id": "status", "op": "eq", "value": "paid"}]})
        again = self.client.post("/api/v1/workspaces/ws1/samples/inr_acceptance/import").json()["snapshot"]
        metrics = self.client.get(f"/api/v1/workspaces/ws1/semantics/{again['snapshot_id']}").json()["metrics"]
        self.assertIn("Paid order value", [m["display_name"] for m in metrics])
        self.assertEqual(len([m for m in metrics if m["expression"] == "SUM(amount_inr)" and m["grain"] == "orders"]), 1)


class TestUploadReimport(unittest.TestCase):
    def test_a_removed_proposal_stays_removed_and_new_columns_get_one(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            client = TestClient(create_app(build_container(artifact_root=td)))

            def extract(csv: str) -> dict:
                body = {"family": "uploaded_file", "source_id": "src_sales", "config": {"format": "csv", "raw_base64": base64.b64encode(csv.encode()).decode(), "table_name": "sales"}, "selected_tables": ["sales"]}
                res = client.post("/api/v1/workspaces/ws1/connectors/extract", json=body)
                self.assertEqual(res.status_code, 201, res.text)
                return res.json()["snapshot"]

            first = extract("id,amount,cost\n1,10.5,3\n2,20,4\n")
            path = f"/api/v1/workspaces/ws1/semantics/{first['snapshot_id']}"
            sem = client.get(path).json()
            self.assertIn("SUM(cost)", [m["expression"] for m in sem["metrics"]])
            cost = next(m["metric_id"] for m in sem["metrics"] if m["expression"] == "SUM(cost)")
            client.patch(path, json={"expected_version": sem["version"], "remove_metric_ids": [cost]})
            second = extract("id,amount,cost,price\n1,10.5,3,9\n2,20,4,8\n")
            metrics = client.get(f"/api/v1/workspaces/ws1/semantics/{second['snapshot_id']}").json()
            expressions = [m["expression"] for m in metrics["metrics"]]
            self.assertNotIn("SUM(cost)", expressions)
            self.assertIn("SUM(price)", expressions)
            self.assertEqual(metrics["carried_over_from"], first["snapshot_id"])

    def test_column_names_that_look_like_sql_still_import_and_resolve(self) -> None:
        # Proposals carry func/field_id, so these names are never parsed back out of "SUM(...)".
        headers = ["Distinct sales", "Amount (INR", "Sales)", 'amount"']
        csv = "id," + ",".join('"' + h.replace('"', '""') + '"' for h in headers) + "\n1,10,20,30,40\n2,11,21,31,41\n"
        with tempfile.TemporaryDirectory() as td:
            client = TestClient(create_app(build_container(artifact_root=td)))
            body = {"family": "uploaded_file", "source_id": "src_odd", "config": {"format": "csv", "raw_base64": base64.b64encode(csv.encode()).decode(), "table_name": "odd"}, "selected_tables": ["odd"]}
            res = client.post("/api/v1/workspaces/ws1/connectors/extract", json=body)
            self.assertEqual(res.status_code, 201, res.text)
            metrics = client.get(f"/api/v1/workspaces/ws1/semantics/{res.json()['snapshot']['snapshot_id']}").json()["metrics"]
            sums = {m["field_id"]: m["func"] for m in metrics if m.get("func") == "sum"}
            self.assertEqual(sorted(sums), sorted(headers))
            for metric in metrics:
                self.assertEqual(metric_parts(metric), (F(metric["func"]), metric["field_id"]))
