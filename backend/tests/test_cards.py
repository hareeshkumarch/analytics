import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pyarrow as pa

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.services.card_executor import CardRun, execute_card
from app.application.services.card_spec import build_card_spec
from app.bootstrap.container import build_container
from app.domain.cards import CardSpec
from app.domain.errors import CardRefusedError
from app.domain.query_ir import FilterOperator, FilterPredicate
from tests.support import answer_from, publish_tables

ASKED_AT = "2026-12-22T06:00:00+00:00"
ASKED_ON = date(2026, 12, 22)
NET_SALES = {"alias": "net_sales", "func": "sum", "field_id": "amount"}
NOVEMBER_V_OCTOBER = {
    "operation": "compare_periods",
    "purpose": "Net sales in November 2026 against October 2026",
    "table_id": "orders",
    "date_field": "order_date",
    "metric": NET_SALES,
    "current_start": "2026-11-01",
    "current_end": "2026-11-30",
    "previous_start": "2026-10-01",
    "previous_end": "2026-10-31",
}
CHANGE = {
    "operation": "percent_change",
    "purpose": "Change from October to November 2026",
    "values": [{"evidence_id": 0, "row": 0, "column": "current_value"}, {"evidence_id": 0, "row": 0, "column": "previous_value"}],
}


def orders(until: date, north: int = 100, south: int = 60, **changes: Any) -> pa.Table:
    start = date(2025, 1, 1)
    days = [start + timedelta(days=i) for i in range((until - start).days + 1)]
    rows = [(day, region, Decimal(base + day.month)) for day in days for region, base in (("north", north), ("south", south))]
    columns = {
        "order_date": pa.array([r[0] for r in rows], pa.date32()),
        "region": pa.array([r[1] for r in rows]),
        "amount": pa.array([r[2] for r in rows], pa.decimal128(18, 2)),
        **changes,
    }
    return pa.table({name: column for name, column in columns.items() if column is not None})


class CardCase(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.container = build_container(artifact_root=self._td.name)
        self.engine = SnapshotQueryEngine(self.container.artifacts, SqlGlotQueryCompiler())
        self.snapshot = self.publish(orders(date(2026, 12, 21)))

    def tearDown(self) -> None:
        self._td.cleanup()

    def publish(self, table: pa.Table, name: str = "orders", **snapshot: Any) -> dict[str, Any]:
        return publish_tables(self.container, {name: table}, **snapshot)

    def spec(self, question: str, calls: list[dict[str, Any]], markdown: str, *, earlier: tuple[str, ...] = (), **options: Any) -> CardSpec:
        run, evidence = answer_from(self.engine, self.snapshot, question, calls, markdown, asked_at=ASKED_AT, **options)
        self.markdown = run["answer"]["summary_markdown"]
        spec = build_card_spec(run, evidence, self.snapshot, options.get("semantics"), [question, *earlier], options.get("business_timezone", "UTC"))
        assert spec is not None
        return spec

    def execute(self, spec: CardSpec, snapshot: dict[str, Any] | None = None, today: date = ASKED_ON, **options: Any) -> CardRun:
        return execute_card(
            spec, snapshot or self.snapshot, options.pop("semantics", None), self.engine, today=today, business_timezone="UTC", **options
        )


class TestCardShowsTheAnswersFigures(CardCase):
    def test_comparison_headline_change_and_chart(self) -> None:
        spec = self.spec(
            "What were net sales last month compared with the month before?",
            [NOVEMBER_V_OCTOBER, CHANGE],
            "Net sales were **₹{0:current_value|0|,.2f}** {0}, down {1:result|0|.1f}% on October's ₹{0:previous_value|0|,.2f} {1} {0}.",
        )
        card = self.execute(spec)
        headline = card.result["headline"]
        self.assertIn(f"**{headline['text']}**", self.markdown)
        self.assertEqual((headline["label"], headline["value"]), ("Net sales", 5460.0))
        change, previous = card.result["figures"]
        self.assertEqual((change["label"], change["detail"], change["text"]), ("Change", "vs the month before", "-2.2%"))
        self.assertTrue(change["change"] and change["percent"])
        self.assertEqual((previous["label"], previous["text"]), ("Net sales, the month before", "₹5,580.00"))
        self.assertEqual([c["currency"] for c in card.result["charts"]], ["INR"])
        self.assertEqual([p["text"] for p in card.result["periods"]], ["Nov 2026", "Oct 2026"])

    def test_every_figure_and_chart_names_evidence_with_its_query_and_rows(self) -> None:
        spec = self.spec(
            "What were net sales last month?", [NOVEMBER_V_OCTOBER, CHANGE], "**₹{0:current_value|0|,.0f}** {0}, {1:result|0|.1f}% {1}."
        )
        result = self.execute(spec).result
        evidence = {item["evidence_id"]: item for item in result["evidence"]}
        shown = [result["headline"], *result["figures"], *result["charts"]]
        self.assertEqual(len(shown), 3)
        for item in shown:
            found = evidence[item["evidence_id"]]
            self.assertTrue(found["sql"] and found["rows"])
        self.assertIn("query_ir", evidence[result["headline"]["evidence_id"]])

    def test_executing_twice_gives_the_same_result_hash(self) -> None:
        spec = self.spec("Net sales last month?", [NOVEMBER_V_OCTOBER], "**₹{0:current_value|0|,.0f}** {0}")
        first, second = self.execute(spec), self.execute(spec)
        self.assertEqual(first.result_hash, second.result_hash)
        self.assertEqual(first.result["headline"], second.result["headline"])
        newer = self.publish(orders(date(2026, 12, 21), north=200))
        self.assertNotEqual(self.execute(spec, newer).result_hash, first.result_hash)

    def test_an_answer_without_query_definitions_cannot_be_repeated(self) -> None:
        run, evidence = answer_from(self.engine, self.snapshot, "Sales?", [NOVEMBER_V_OCTOBER], "**₹{0:current_value|0|,.0f}** {0}", asked_at=ASKED_AT)
        old = [{k: v for k, v in item.items() if k != "query_ir"} for item in evidence]
        self.assertIsNone(build_card_spec(run, old, self.snapshot, None, ["Sales?"], "UTC"))
        run["answer"]["summary_markdown"] = "Net sales were **₹999,999,999**."
        self.assertIsNone(build_card_spec(run, evidence, self.snapshot, None, ["Sales?"], "UTC"))


class TestCardFollowsTheCalendar(CardCase):
    def test_last_month_rolls_to_the_new_last_month(self) -> None:
        spec = self.spec(
            "What were net sales last month?", [NOVEMBER_V_OCTOBER, CHANGE], "**₹{0:current_value|0|,.0f}** {0}, {1:result|0|.1f}% {1}."
        )
        self.assertEqual(spec["dates"], {"mode": "rolling", "can_roll": True})
        january = self.publish(orders(date(2027, 1, 3)))
        card = self.execute(spec, january, date(2027, 1, 4))
        self.assertEqual([p["text"] for p in card.result["periods"]], ["Dec 2026", "Nov 2026"])
        self.assertEqual(card.result["headline"]["value"], 31 * (100 + 60 + 24))
        self.assertEqual(card.result["charts"][0]["title"], "Net sales, Dec 2026 against Nov 2026")
        self.assertEqual(card.result["figures"][0]["text"], "+4.5%")

    def test_named_months_stay_where_they_are_until_the_card_is_switched(self) -> None:
        spec = self.spec("What were net sales in November 2026?", [NOVEMBER_V_OCTOBER], "**₹{0:current_value|0|,.0f}** {0}")
        self.assertEqual(spec["dates"], {"mode": "fixed", "can_roll": True})
        january = self.publish(orders(date(2027, 1, 3)))
        self.assertEqual(self.execute(spec, january, date(2027, 1, 4)).result["periods"][0]["text"], "Nov 2026")
        spec["dates"]["mode"] = "rolling"
        self.assertEqual(self.execute(spec, january, date(2027, 1, 4)).result["periods"][0]["text"], "Dec 2026")

    def test_a_follow_up_takes_its_period_from_the_question_before(self) -> None:
        by_region = {**NOVEMBER_V_OCTOBER, "group_by": ["region"], "purpose": "Net sales by region"}
        spec = self.spec("And by region?", [by_region], "North leads with **₹{0:current_value|0|,.0f}** {0}", earlier=("Net sales last month?",))
        self.assertEqual(spec["dates"]["mode"], "rolling")
        self.assertEqual(self.spec("And by region?", [by_region], "**₹{0:current_value|0|,.0f}** {0}")["dates"]["mode"], "fixed")

    def test_two_filtered_queries_are_read_as_a_period_and_the_one_before(self) -> None:
        def month(first: str, last: str) -> dict[str, Any]:
            bounds = [{"field_id": "order_date", "op": "gte", "value": first}, {"field_id": "order_date", "op": "lte", "value": last}]
            return {"operation": "aggregate", "purpose": f"Net sales {first}", "table_id": "orders", "metrics": [NET_SALES], "filters": bounds}

        change = {**CHANGE, "values": [{"evidence_id": 0, "row": 0, "column": "net_sales"}, {"evidence_id": 1, "row": 0, "column": "net_sales"}]}
        spec = self.spec(
            "How did net sales change last month?",
            [month("2026-11-01", "2026-11-30"), month("2026-10-01", "2026-10-31"), change],
            "Net sales fell **{2:result|0|.1f}%** {2} to ₹{0:net_sales|0|,.0f} {0} from ₹{1:net_sales|0|,.0f} {1}.",
        )
        self.assertEqual(spec["dates"]["mode"], "rolling")
        card = self.execute(spec, self.publish(orders(date(2027, 1, 3))), date(2027, 1, 4))
        self.assertEqual((card.result["headline"]["label"], card.result["headline"]["detail"]), ("Change", "vs the month before"))
        self.assertEqual([f["value"] for f in card.result["figures"]], [5704.0, 5460.0])

    def test_an_unexplained_start_date_keeps_every_date_fixed(self) -> None:
        since_launch = {
            "operation": "trend", "purpose": "Sales since launch", "table_id": "orders", "date_field": "order_date", "metric": NET_SALES,
            "filters": [{"field_id": "order_date", "op": "gte", "value": "2026-03-17"}],
        }
        spec = self.spec("Net sales last month and since launch?", [NOVEMBER_V_OCTOBER, since_launch], "**₹{0:current_value|0|,.0f}** {0} {1}")
        self.assertEqual(spec["dates"], {"mode": "fixed", "can_roll": False})

    def test_data_imported_before_the_period_ended_is_pointed_out(self) -> None:
        spec = self.spec("Net sales last month?", [NOVEMBER_V_OCTOBER], "**₹{0:current_value|0|,.0f}** {0}")
        imported = {**self.snapshot, "created_at": "2026-12-22T05:00:00+00:00"}
        self.assertEqual(self.execute(spec, imported).result["notes"], [])
        self.assertEqual(
            self.execute(spec, imported, date(2027, 1, 4)).result["notes"],
            ["The data was imported on 22 Dec 2026, so it may not cover all of Dec 2026."],
        )


class TestWhichRowACardFollows(CardCase):
    BY_REGION = {
        "operation": "aggregate", "purpose": "Net sales by region", "table_id": "orders", "metrics": [NET_SALES], "group_by": ["region"],
        "order_by": [{"field_id": "net_sales", "direction": "desc"}],
    }
    MONTHLY = {"operation": "trend", "purpose": "Monthly net sales", "table_id": "orders", "date_field": "order_date", "metric": NET_SALES}

    def test_the_leader_is_whoever_leads_now(self) -> None:
        spec = self.spec("Which region sells most?", [self.BY_REGION], "North leads with **₹{0:net_sales|0|,.0f}** {0}")
        self.assertEqual(self.execute(spec).result["headline"]["detail"], "north")
        self.assertEqual(self.execute(spec, self.publish(orders(date(2026, 12, 21), south=500))).result["headline"]["detail"], "south")

    def test_a_named_group_is_followed_by_name(self) -> None:
        spec = self.spec("How much does the south sell?", [self.BY_REGION], "The south sold **₹{0:net_sales|1|,.0f}** {0}")
        moved = self.execute(spec, self.publish(orders(date(2026, 12, 21), south=500)))
        self.assertEqual((moved.result["headline"]["detail"], moved.result["headline"]["row"]), ("south", 0))
        only_north = self.publish(orders(date(2026, 12, 21)).filter(pa.compute.field("region") == "north"))
        gone = self.execute(spec, only_north).result["headline"]
        self.assertEqual((gone["detail"], gone["text"], gone["value"]), ("south", "No data", None))

    def test_the_latest_and_the_best_month_move_with_the_data(self) -> None:
        spec = self.spec("How are sales trending?", [self.MONTHLY], "The latest month is **₹{0:net_sales|23|,.0f}** {0}")
        later = self.publish(orders(date(2027, 1, 31)))
        self.assertEqual(self.execute(spec).result["headline"]["detail"], "Dec 2026")
        self.assertEqual(self.execute(spec, later).result["headline"]["detail"], "Jan 2027")
        best = self.spec("Which month was best?", [self.MONTHLY], "October 2026 was best at **₹{0:net_sales|21|,.0f}** {0}")
        self.assertEqual(self.execute(best).result["headline"]["detail"], "Oct 2026")

    def test_a_total_over_rows_covers_whatever_rows_there_are(self) -> None:
        total = {"operation": "sum", "purpose": "All regions", "values": [{"evidence_id": 0, "row": row, "column": "net_sales"} for row in (0, 1)]}
        spec = self.spec("Total sales?", [self.BY_REGION, total], "Sales total **₹{1:result|0|,.0f}** {1}")
        self.assertEqual(self.execute(spec).result["headline"]["detail"], "total")
        only_north = self.publish(orders(date(2026, 12, 21)).filter(pa.compute.field("region") == "north"))
        self.assertLess(self.execute(spec, only_north).result["headline"]["value"], self.execute(spec).result["headline"]["value"])

    def test_a_row_count_and_a_share_keep_their_style(self) -> None:
        spec = self.spec("How many regions are there?", [self.BY_REGION], "There are **2** regions {0}")
        self.assertEqual(self.execute(spec).result["headline"]["text"], "2")
        growth = {**self.MONTHLY, "purpose": "Growth by month"}
        spec = self.spec("How fast are sales growing?", [growth], "Sales fell **{0:growth|22|.1%}** {0} in November")
        self.assertEqual(self.execute(spec).result["headline"]["text"], "-2.2%")

    def test_a_change_from_nothing_has_no_percentage(self) -> None:
        counted = {**NOVEMBER_V_OCTOBER, "metric": {"alias": "orders", "func": "count", "field_id": "*"}}
        only_december = self.publish(orders(date(2026, 12, 31)).filter(pa.compute.field("order_date") >= date(2026, 12, 1)))
        for query, shown in ((counted, "n/a"), (NOVEMBER_V_OCTOBER, "No data")):
            spec = self.spec("Orders last month?", [query, CHANGE], "Down **{1:result|0|.1f}%** {1}")
            headline = self.execute(spec, only_december, date(2027, 1, 4)).result["headline"]
            self.assertEqual((headline["label"], headline["text"], headline["value"]), ("Change", shown, None))


class TestWhenACardCannotBeRepeated(CardCase):
    def setUp(self) -> None:
        super().setUp()
        self.card = self.spec("Net sales last month?", [NOVEMBER_V_OCTOBER], "**₹{0:current_value|0|,.0f}** {0}")

    def refusal(self, snapshot: dict[str, Any], **options: Any) -> str:
        with self.assertRaises(CardRefusedError) as caught:
            self.execute(self.card, snapshot, **options)
        self.assertEqual(caught.exception.http_status, 409)
        return str(caught.exception)

    def test_a_missing_column_table_or_changed_type_is_named(self) -> None:
        table = orders(date(2026, 12, 21))
        self.assertEqual(
            self.refusal(self.publish(table.drop_columns(["amount"]))), "Couldn't re-run: column `amount` is no longer in `orders`."
        )
        self.assertEqual(self.refusal(self.publish(table, "sales")), "Couldn't re-run: table `orders` is no longer in this dataset.")
        as_text = table.set_column(2, "amount", pa.array(["1"] * table.num_rows))
        self.assertEqual(
            self.refusal(self.publish(as_text)), "Couldn't re-run: column `amount` in `orders` was a number and is now text."
        )
        self.assertIn("missing files for orders", self.refusal({**self.snapshot, "unavailable_tables": ["orders"]}))

    def test_a_definition_that_was_removed_is_named(self) -> None:
        def semantics(field: str = "amount", metric_id: str = "net") -> dict[str, Any]:
            metric = {"metric_id": metric_id, "display_name": "Net sales", "func": "sum", "field_id": field, "grain": "orders"}
            return {"approved": True, "semantic_version_id": f"sem_{metric_id}_{field}", "metrics": [metric]}

        defined = {**NOVEMBER_V_OCTOBER, "metric": {"alias": "sales", "metric_id": "net"}}
        self.card = self.spec("Net sales last month?", [defined], "**₹{0:current_value|0|,.0f}** {0}", semantics=semantics())
        first = self.execute(self.card, semantics=semantics())
        self.assertEqual(first.result["headline"]["label"], "Net sales")
        self.assertEqual(
            self.refusal(self.snapshot, semantics=semantics(metric_id="gross")),
            "Couldn't re-run: the definition `net` is no longer approved for this dataset.",
        )
        table = orders(date(2026, 12, 21))
        both = self.publish(table.append_column("net_amount", table["amount"]))
        changed = self.execute(self.card, both, semantics=semantics("net_amount"), previous_definitions=first.result["definitions"])
        self.assertEqual(changed.result["notes"], ["Net sales is now SUM(net_amount); it was SUM(amount)."])


class TestExtraFilters(CardCase):
    def test_a_page_filter_narrows_every_query_that_has_the_column(self) -> None:
        spec = self.spec("Net sales last month?", [NOVEMBER_V_OCTOBER], "**₹{0:current_value|0|,.0f}** {0}")
        north = self.execute(spec, extra_filters=[FilterPredicate("region", FilterOperator.EQ, "north")])
        self.assertEqual((north.result["headline"]["value"], north.result["unfiltered"]), (30 * 111.0, []))
        other = self.execute(spec, extra_filters=[FilterPredicate("channel", FilterOperator.EQ, "web")])
        self.assertEqual((other.result["headline"]["value"], other.result["unfiltered"]), (5460.0, ["q1"]))


if __name__ == "__main__":
    unittest.main()
