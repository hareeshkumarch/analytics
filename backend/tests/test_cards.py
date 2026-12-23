import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pyarrow as pa

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.services.card_executor import CardRun, card_markdown, execute_card
from app.application.services.card_spec import build_card_spec
from app.bootstrap.container import build_container
from app.domain.cards import CardSpec
from app.domain.errors import CardRefusedError
from app.domain.query_ir import FilterOperator, FilterPredicate
from tests.support import answer_from, publish_tables

ASKED_AT = "2026-12-22T06:00:00+00:00"
ASKED_ON = date(2026, 12, 22)
NET_SALES = {"alias": "net_sales", "func": "sum", "field_id": "amount", "polarity": "higher_is_better"}
LAST_MONTH = {"kind": "relative", "unit": "month", "count": 1}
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
    "period": LAST_MONTH,
}
NAMED_NOVEMBER = {**NOVEMBER_V_OCTOBER, "period": {"kind": "fixed", "unit": "month", "count": 1}}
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

    def spec(self, question: str, calls: list[dict[str, Any]], markdown: str, **options: Any) -> CardSpec:
        run, evidence = answer_from(self.engine, self.snapshot, question, calls, markdown, asked_at=ASKED_AT, **options)
        self.markdown = run["answer"]["summary_markdown"]
        spec = build_card_spec(run, evidence, self.snapshot, options.get("semantics"), options.get("business_timezone", "UTC"))
        assert spec is not None
        return spec

    def execute(self, spec: CardSpec, snapshot: dict[str, Any] | None = None, today: date = ASKED_ON, **options: Any) -> CardRun:
        zone = options.pop("business_timezone", "UTC")
        return execute_card(
            spec, snapshot or self.snapshot, options.pop("semantics", None), self.engine, today=today, business_timezone=zone, **options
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

    def test_the_checked_cell_decides_the_headline_and_its_scale(self) -> None:
        run, evidence = answer_from(self.engine, self.snapshot, "Net sales?", [NAMED_NOVEMBER], "Net sales were **₹5.46 thousand** {0}.", asked_at=ASKED_AT)
        self.assertIsNone(build_card_spec(run, evidence, self.snapshot, None, "UTC"))
        cell = {"evidence_id": evidence[0]["evidence_id"], "row": 0, "column": "current_value", "value": "5460", "bold": True}
        run["answer"]["figures"] = [{**cell, "text": "₹5.46 thousand", "power": 3}]
        spec = build_card_spec(run, evidence, self.snapshot, None, "UTC")
        assert spec is not None and spec["headline"] is not None
        self.assertEqual((spec["headline"]["column"], spec["headline"]["style"], spec["headline"].get("power")), ("current_value", "₹5.46 thousand", 3))
        headline = self.execute(spec).result["headline"]
        self.assertEqual((headline["value"], headline["text"]), (5460.0, "₹5.46 thousand"))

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
        self.assertIsNone(build_card_spec(run, old, self.snapshot, None, "UTC"))
        run["answer"]["summary_markdown"] = "Net sales were **₹999,999,999**."
        self.assertIsNone(build_card_spec(run, evidence, self.snapshot, None, "UTC"))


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
        spec = self.spec("What were net sales in November 2026?", [NAMED_NOVEMBER], "**₹{0:current_value|0|,.0f}** {0}")
        self.assertEqual(spec["dates"], {"mode": "fixed", "can_roll": True})
        january = self.publish(orders(date(2027, 1, 3)))
        self.assertEqual(self.execute(spec, january, date(2027, 1, 4)).result["periods"][0]["text"], "Nov 2026")
        spec["dates"]["mode"] = "rolling"
        self.assertEqual(self.execute(spec, january, date(2027, 1, 4)).result["periods"][0]["text"], "Dec 2026")

    def test_a_card_rolls_only_when_every_query_says_its_dates_move_with_today(self) -> None:
        by_region = {**NOVEMBER_V_OCTOBER, "group_by": ["region"], "purpose": "Net sales by region"}
        spec = self.spec("And by region?", [by_region], "North leads with **₹{0:current_value|0|,.0f}** {0}")
        self.assertEqual(spec["dates"]["mode"], "rolling")
        unsaid = {key: value for key, value in by_region.items() if key != "period"}
        self.assertEqual(self.spec("And by region?", [unsaid], "**₹{0:current_value|0|,.0f}** {0}")["dates"]["mode"], "fixed")
        named = {**by_region, "purpose": "Net sales in October 2025", "period": {"kind": "fixed"}}
        both = self.spec("And against October 2025?", [by_region, named], "**₹{0:current_value|0|,.0f}** {0} {1}")
        self.assertEqual(both["dates"]["mode"], "fixed")

    def test_two_filtered_queries_are_read_as_a_period_and_the_one_before(self) -> None:
        def month(first: str, last: str) -> dict[str, Any]:
            bounds = [{"field_id": "order_date", "op": "gte", "value": first}, {"field_id": "order_date", "op": "lte", "value": last}]
            return {
                "operation": "aggregate", "purpose": f"Net sales {first}", "table_id": "orders", "metrics": [NET_SALES], "filters": bounds,
                "period": LAST_MONTH,
            }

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
        imported = {**self.publish(orders(date(2026, 12, 22))), "created_at": "2026-12-22T05:00:00+00:00"}
        self.assertEqual(self.execute(spec, imported).result["notes"], [])
        self.assertEqual(
            self.execute(spec, imported, date(2027, 1, 4)).result["notes"],
            ["The data was imported on 22 Dec 2026, so it may not cover all of Dec 2026."],
        )
        self.assertEqual(
            self.execute(spec, today=date(2027, 1, 4)).result["notes"], ["The data ends on 21 Dec 2026, so it doesn't cover all of Dec 2026."]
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


def sales_between(start: str, end: str | None = None, *filters: dict[str, Any], **changes: Any) -> dict[str, Any]:
    dates = [{"field_id": "order_date", "op": "gte", "value": start}, *([{"field_id": "order_date", "op": "lt", "value": end}] if end else [])]
    return {
        "operation": "aggregate",
        "purpose": "Net sales",
        "table_id": "orders",
        "metrics": [NET_SALES],
        "filters": [*dates, *filters],
        **changes,
    }


def table_of(rows: list[tuple[str, int]], **columns: list[str]) -> pa.Table:
    days, amounts = [date.fromisoformat(day) for day, _ in rows], [Decimal(amount) for _, amount in rows]
    return pa.table({"order_date": pa.array(days, pa.date32()), "amount": pa.array(amounts, pa.decimal128(18, 2)), **columns})


class TestNumberCards(CardCase):
    SALES = "**₹{0:net_sales|0|,.0f}** {0}"

    def number(self, query: dict[str, Any], question: str = "Net sales?", markdown: str = SALES, **options: Any) -> dict[str, Any]:
        self.card = self.spec(question, [query] if isinstance(query, dict) else query, markdown)
        self.result = self.execute(self.card, **options).result
        kpi: dict[str, Any] = self.result["kpi"]
        return kpi

    def told(self, kpi: dict[str, Any]) -> tuple[Any, ...]:
        change = kpi["change"] or {}
        return kpi["period"], (kpi["previous"] or {}).get("period"), change.get("direction"), change.get("text"), change.get("tone")

    def test_month_to_date_is_set_against_the_same_days_of_the_month_before(self) -> None:
        self.snapshot = self.publish(orders(date(2026, 12, 20)))
        kpi = self.number(sales_between("2026-12-01", "2026-12-21"), "Net sales this month so far?", today=date(2026, 12, 20))
        self.assertEqual(self.told(kpi), ("1–20 Dec 2026", "1–20 Nov 2026", "up", "1.1%", "good"))
        self.assertEqual((kpi["text"], kpi["previous"]["text"], kpi["change"]["difference"], kpi["so_far"]), ("₹3,680", "₹3,640", "+₹40", True))
        self.assertEqual(kpi["summary"], "Up 1.1% from ₹3,640, 1–20 Dec 2026 so far compared with 1–20 Nov 2026.")
        trend = kpi["trend"]
        self.assertEqual((trend["grain"], len(trend["points"]), trend["points"][0]["label"]), ("month", 12, "Jan 2026"))
        self.assertEqual([p["label"] for p in trend["points"] if p["current"]], ["Dec 2026"])
        self.assertEqual((trend["points"][-1]["text"], trend["points"][-1]["partial"], trend["points"][-2]["partial"]), ("₹3,680", True, False))
        evidence = {item["evidence_id"]: item for item in self.result["evidence"]}
        previous, history = evidence[kpi["previous"]["evidence_id"]], evidence[trend["evidence_id"]]
        self.assertEqual((previous["rows"], previous["purpose"]), ([[3640]], "Net sales, 1–20 Nov 2026"))
        self.assertEqual((len(history["rows"]), history["truncated"]), (12, False))

    def test_the_whole_month_is_compared_only_when_it_is_over(self) -> None:
        december = sales_between("2026-12-01", "2027-01-01")
        self.snapshot = self.publish(orders(date(2026, 12, 22)))
        self.assertEqual(self.told(self.number(december))[:2], ("1–22 Dec 2026", "1–22 Nov 2026"))
        self.assertEqual(self.told(self.number(sales_between("2026-11-01", "2026-12-01")))[:2], ("Nov 2026", "Oct 2026"))
        planned = self.publish(orders(date(2026, 12, 31)))
        self.assertEqual(self.told(self.execute(self.spec("Net sales?", [december], self.SALES), planned).result["kpi"])[:2], ("Dec 2026", "Nov 2026"))

    def test_leap_days_and_long_spans_are_compared_in_step(self) -> None:
        def said(kind: str, unit: str, count: int = 1) -> dict[str, Any]:
            return {"kind": kind, "unit": unit, "count": count}

        cases = [
            (sales_between("2026-02-01", "2026-03-01", period=said("fixed", "month")), "Feb 2026", "Jan 2026", "month", 12),
            (sales_between("2026-01-01", period=said("relative", "year")), "1 Jan – 22 Dec 2026", "1 Jan – 22 Dec 2025", "month", 24),
            (sales_between("2026-07-01", "2026-10-01", period=said("relative", "quarter")), "Q3 2026", "Q2 2026", "quarter", 7),
            (sales_between("2026-12-14", "2026-12-21", period=said("relative", "week")), "14–20 Dec 2026", "7–13 Dec 2026", "week", 12),
            (sales_between("2026-11-23", "2026-12-23", period=said("relative", "day", 30)), "23 Nov – 22 Dec 2026", "24 Oct – 22 Nov 2026", "day", 60),
            (sales_between("2026-09-24", "2026-12-23", period=said("relative", "day", 90)), "24 Sep – 22 Dec 2026", "26 Jun – 23 Sep 2026", "week", 27),
        ]
        self.snapshot = self.publish(orders(date(2026, 12, 22)))
        questions = ["in February 2026", "this year", "last quarter", "last week", "in the last 30 days", "in the last 90 days"]
        for question, (query, now, then, grain, points) in zip(questions, cases):
            with self.subTest(question):
                kpi = self.number(query, f"Net sales {question}?")
                self.assertEqual(self.told(kpi)[:2], (now, then))
                self.assertEqual((kpi["trend"]["grain"], len(kpi["trend"]["points"])), (grain, points))

    def test_days_without_rows_only_count_as_missing_data_when_that_is_unusual(self) -> None:
        december = sales_between("2026-12-01", "2027-01-01")
        self.assertEqual(self.told(self.number(december))[:2], ("1–21 Dec 2026", "1–21 Nov 2026"))
        stopped = self.publish(orders(date(2026, 12, 10)))
        run = self.execute(self.card, stopped).result
        self.assertEqual(self.told(run["kpi"])[:2], ("1–10 Dec 2026", "1–10 Nov 2026"))
        self.assertEqual(run["notes"], ["The data ends on 10 Dec 2026, so it doesn't cover all of Dec 2026."])
        rare = table_of([(day, 10) for day in ("2026-08-03", "2026-09-21", "2026-10-12", "2026-11-05", "2026-11-19", "2026-12-04")])
        run = self.execute(self.card, self.publish(rare)).result
        self.assertEqual(self.told(run["kpi"])[:4], ("1–22 Dec 2026", "1–22 Nov 2026", "down", "50%"))
        self.assertEqual(run["notes"], [])

    def test_data_that_stopped_before_the_period_gives_no_comparison(self) -> None:
        self.number(sales_between("2026-11-01", "2026-12-01", period=LAST_MONTH), "Net sales last month?")
        later = self.execute(self.card, today=date(2027, 2, 3)).result
        self.assertIsNone(later["kpi"])
        self.assertEqual(later["notes"], ["The data ends on 21 Dec 2026, so it doesn't cover Jan 2027."])

    def test_a_rise_in_refunds_is_bad_news(self) -> None:
        rows = [("2026-11-03", 10), ("2026-11-04", 90), ("2026-12-03", 30), ("2026-12-04", 95)]
        self.snapshot = self.publish(table_of(rows, status=pa.array(["refunded", "paid"] * 2)))
        december = sales_between("2026-12-01", "2027-01-01")
        self.assertEqual(self.told(self.number(december))[2:], ("up", "25%", "good"))
        refunded_only = {"field_id": "status", "op": "eq", "value": "refunded"}
        refunded = sales_between("2026-12-01", "2027-01-01", refunded_only, metrics=[{**NET_SALES, "polarity": "lower_is_better"}])
        kpi = self.number(refunded)
        self.assertEqual((kpi["polarity"], self.told(kpi)[2:]), ("lower_is_better", ("up", "200%", "bad")))
        heads = {**december, "metrics": [{"alias": "visits_logged", "func": "count", "field_id": "*"}]}
        self.assertEqual(self.told(self.number(heads, markdown="**{0:visits_logged|0|,.0f}** {0}"))[2:], ("flat", "", "neutral"))

    def test_what_people_said_about_a_metric_decides_its_colour(self) -> None:
        def semantics(**changes: Any) -> dict[str, Any]:
            metric = {"metric_id": "net", "display_name": "Net sales", "func": "sum", "field_id": "amount", "grain": "orders", **changes}
            return {"approved": True, "semantic_version_id": "sem_1", "metrics": [metric]}

        self.number(sales_between("2026-12-01", "2027-01-01"))
        for polarity, tone in ((None, "good"), ("lower_is_better", "bad"), ("neutral", "neutral")):
            kpi = self.execute(self.card, semantics=semantics(**({"polarity": polarity} if polarity else {}))).result["kpi"]
            self.assertEqual((kpi["polarity"], kpi["change"]["tone"]), (polarity or "higher_is_better", tone))
        rows = [("2026-11-03", 10), ("2026-11-04", 90), ("2026-12-03", 30), ("2026-12-04", 95)]
        self.snapshot = self.publish(table_of(rows, status=pa.array(["refunded", "paid"] * 2)))
        refunded = sales_between("2026-12-01", "2027-01-01", {"field_id": "status", "op": "eq", "value": "refunded"})
        self.number({**refunded, "metrics": [{**NET_SALES, "polarity": "lower_is_better"}]})
        kpi = self.execute(self.card, semantics=semantics(polarity="higher_is_better")).result["kpi"]
        self.assertEqual(kpi["polarity"], "lower_is_better")

    def test_nothing_before_is_new_and_a_small_or_negative_start_has_no_percentage(self) -> None:
        cases = [
            ([], [50], "new", "", "New, up from ₹0"),
            ([0], [0], "flat", "", "About the same as ₹0"),
            ([1], [500], "up", "₹499", "Up ₹499 from ₹1"),
            ([-40], [60], "up", "₹100", "Up ₹100 from -₹40"),
            ([1000], [1000], "flat", "", "About the same as ₹1,000"),
            ([100000], [100030], "flat", "", "About the same as ₹100,000"),
        ]
        for before, now, direction, text, summary in cases:
            rows = [*(("2026-11-05", amount) for amount in before), *(("2026-12-05", amount) for amount in now)]
            history = [("2026-09-01", 1), ("2026-10-01", 1)]
            self.snapshot = self.publish(table_of([*history, *rows]))
            with self.subTest(summary):
                kpi = self.number(sales_between("2026-12-01", "2026-12-23"))
                self.assertEqual((kpi["change"]["direction"], kpi["change"]["text"]), (direction, text))
                self.assertTrue(kpi["summary"].startswith(f"{summary}, "), kpi["summary"])

    def test_a_share_moves_in_points(self) -> None:
        rate = {"alias": "conversion_rate", "func": "avg", "field_id": "amount", "polarity": "higher_is_better"}
        for before, now, expected in ((4, 6, ("up", "2.0 pts", "good")), (0, 3, ("up", "3.0 pts", "good")), (5, 5, ("flat", "", "neutral"))):
            self.snapshot = self.publish(table_of([("2026-10-05", 1), ("2026-11-05", before), ("2026-12-05", now)]))
            query = sales_between("2026-12-01", "2026-12-23", metrics=[rate])
            kpi = self.number(query, markdown="**{0:conversion_rate|0|.1f}%** {0}")
            self.assertEqual(self.told(kpi)[2:], expected)

    def test_a_comparison_the_answer_made_is_kept(self) -> None:
        kpi = self.number(NOVEMBER_V_OCTOBER, markdown="**₹{0:current_value|0|,.0f}** {0}")
        self.assertEqual((self.told(kpi)[:4], kpi["compare"], kpi["answer_compared"]), (("Nov 2026", "Oct 2026", "down", "2.2%"), "answer", True))
        self.assertEqual(kpi["previous"]["evidence_id"], self.result["headline"]["evidence_id"])
        self.assertEqual([item["key"] for item in self.result["evidence"]], ["q1", "kpi_trend"])
        year = {**NOVEMBER_V_OCTOBER, "previous_start": "2025-11-01", "previous_end": "2025-11-30", "purpose": "Against November 2025"}
        self.assertEqual(self.told(self.number(year, markdown="**₹{0:current_value|0|,.0f}** {0}"))[1], "Nov 2025")

    def test_an_unfinished_month_against_a_whole_one_is_put_right_or_pointed_out(self) -> None:
        dates = {"current_start": "2026-12-01", "current_end": "2026-12-31", "previous_start": "2026-11-01", "previous_end": "2026-11-30"}
        december = {**NOVEMBER_V_OCTOBER, **dates, "purpose": "This month against last month"}
        kpi = self.number(december, markdown="**₹{0:current_value|0|,.0f}** {0}")
        self.assertEqual((self.told(kpi)[:4], kpi["note"]), (("1–21 Dec 2026", "1–21 Nov 2026", "up", "1.1%"), None))
        kpi = self.number([december, CHANGE], markdown="**₹{0:current_value|0|,.0f}** {0}, {1:result|0|+.1f}% {1} from ₹{0:previous_value|0|,.0f} {0}")
        self.assertEqual([(f["text"], f["in_kpi"]) for f in self.result["figures"]], [("-29.2%", True), ("₹5,460", False)])
        kpi = self.number([december, CHANGE], markdown="Sales moved **{1:result|0|.1f}%** {1}")
        self.assertEqual(self.told(kpi), ("1–21 Dec 2026", "Nov 2026", "down", "29.2%", "neutral"))
        self.assertEqual((kpi["note"], kpi["is_change"], kpi["text"]), ("This compares 21 days with 30.", True, "₹3,864"))

    def test_a_headline_that_is_a_change_keeps_the_figures_behind_it(self) -> None:
        monthly = {"operation": "trend", "purpose": "Net sales by month", "table_id": "orders", "date_field": "order_date", "metric": NET_SALES}
        for calls, markdown in (
            ([NOVEMBER_V_OCTOBER, CHANGE], "Sales fell **{1:result|0|.1f}%** {1} to ₹{0:current_value|0|,.0f} {0}"),
            ([{**monthly, "grain": "month", "limit": 24}], "Sales fell **{0:growth|22|.1%}** {0} in November"),
        ):
            kpi = self.number(calls, markdown=markdown)
            self.assertEqual((self.told(kpi), kpi["is_change"]), (("Nov 2026", "Oct 2026", "down", "2.2%", "bad"), True))
            self.assertEqual((kpi["text"], kpi["previous"]["text"]), ("₹5,460", "₹5,580"))

    def test_figures_the_comparison_shows_are_marked(self) -> None:
        written = "**₹{0:current_value|0|,.0f}** {0}, {1:result|0|+.1f}% {1} from ₹{0:previous_value|0|,.0f} {0}"
        self.number([NAMED_NOVEMBER, CHANGE], markdown=written)
        self.assertEqual([(f["text"], f["in_kpi"]) for f in self.result["figures"]], [("-2.2%", True), ("₹5,580", True)])
        self.assertNotIn("Change", card_markdown(self.result))
        a_year_before = self.execute({**self.card, "compare": {"mode": "previous_year"}}).result
        self.assertEqual([f["in_kpi"] for f in a_year_before["figures"]], [False, False])
        self.assertIn("- Change, vs Oct 2026: **-2.2%**", card_markdown(a_year_before))
        self.number([NAMED_NOVEMBER, CHANGE], markdown="Sales fell **{1:result|0|.1f}%** {1} to ₹{0:current_value|0|,.0f} {0}")
        self.assertEqual([(f["text"], f["in_kpi"]) for f in self.result["figures"]], [("₹5,460", True)])

    def test_one_group_and_a_sum_of_groups_compare_with_themselves(self) -> None:
        by_region = sales_between("2026-11-01", "2026-12-01", group_by=["region"])
        kpi = self.number(by_region, markdown="The south sold **₹{0:net_sales|1|,.0f}** {0}")
        self.assertEqual((kpi["label"], kpi["text"], kpi["previous"]["text"]), ("Net sales, south", "₹2,130", "₹2,170"))
        total = {"operation": "sum", "purpose": "All regions", "values": [{"evidence_id": 0, "row": row, "column": "net_sales"} for row in (0, 1)]}
        kpi = self.number([by_region, total], markdown="Sales total **₹{1:result|0|,.0f}** {1}")
        self.assertEqual((kpi["text"], kpi["previous"]["text"]), ("₹5,460", "₹5,580"))

    def test_another_comparison_can_be_chosen(self) -> None:
        self.number(sales_between("2026-11-01", "2026-12-01"))
        for compare, then in (
            ({"mode": "previous_year"}, "Nov 2025"),
            ({"mode": "previous_period"}, "Oct 2026"),
            ({"mode": "answer"}, "Oct 2026"),
            ({"mode": "baseline", "start": "2026-04-01", "end": "2026-04-30"}, "Apr 2026"),
        ):
            kpi = self.execute({**self.card, "compare": compare}).result["kpi"]
            self.assertEqual(kpi["previous"]["period"], then)
            self.assertIsNone(kpi["note"])
        launch_week = self.execute({**self.card, "compare": {"mode": "baseline", "start": "2026-04-06", "end": "2026-04-12"}}).result["kpi"]
        self.assertEqual((launch_week["note"], launch_week["change"]["tone"]), ("This compares 30 days with 7.", "neutral"))
        alone = self.execute({**self.card, "compare": {"mode": "none"}}).result["kpi"]
        self.assertEqual((alone["previous"], alone["change"], alone["summary"], len(alone["trend"]["points"])), (None, None, "", 12))

    def test_dates_the_data_does_not_reach_are_not_compared(self) -> None:
        self.snapshot = self.publish(orders(date(2026, 12, 22)).filter(pa.compute.field("order_date") >= date(2026, 11, 10)))
        kpi = self.number(sales_between("2026-12-01", "2026-12-23"))
        self.assertEqual((kpi["change"], kpi["trend"]), (None, None))
        self.assertEqual(kpi["note"], "The data starts on 10 Nov 2026, too late to compare with 1–22 Nov 2026.")
        ahead = self.execute({**self.card, "compare": {"mode": "baseline", "start": "2027-01-01", "end": "2027-01-31"}}).result["kpi"]
        self.assertEqual(ahead["note"], "The data ends on 22 Dec 2026, before the end of Jan 2027.")

    def test_figures_without_one_metric_and_one_period_have_no_comparison(self) -> None:
        everything = {**sales_between("2026-12-01"), "filters": []}
        self.assertIsNone(self.number(everything))
        by_region = sales_between("2026-11-01", "2026-12-01", group_by=["region"])
        self.assertIsNone(self.number(by_region, markdown="There are **2** regions {0}"))
        monthly = {"operation": "trend", "purpose": "By month", "table_id": "orders", "date_field": "order_date", "metric": NET_SALES, "limit": 10}
        self.assertIsNone(self.number(monthly, markdown="October 2026 was best at **₹{0:net_sales|7|,.0f}** {0}"))

    def test_a_page_filter_narrows_the_comparison_too(self) -> None:
        self.number(sales_between("2026-11-01", "2026-12-01"))
        north = [FilterPredicate("region", FilterOperator.EQ, "north")]
        kpi = self.execute(self.card, extra_filters=north).result["kpi"]
        self.assertEqual((kpi["text"], kpi["previous"]["text"], kpi["trend"]["points"][-1]["text"]), ("₹3,330", "₹3,410", "₹3,330"))

    def test_a_failed_comparison_leaves_the_card_standing(self) -> None:
        self.number(sales_between("2026-11-01", "2026-12-01"))
        run = self.engine.run

        def broken(snapshot: dict[str, Any], ir: Any, *args: Any, **options: Any) -> Any:
            if ir.purpose != "Net sales":
                raise RuntimeError("out of memory")
            return run(snapshot, ir, *args, **options)

        with patch.object(self.engine, "run", broken), self.assertLogs("app.application.services.card_kpi", "ERROR"):
            result = self.execute(self.card).result
        self.assertEqual((result["headline"]["text"], result["kpi"]), ("₹5,460", None))

    def test_days_are_counted_in_the_business_time_zone(self) -> None:
        zone = "Pacific/Kiritimati"
        sold = [(datetime(2026, month, 1, hour, tzinfo=timezone.utc) - timedelta(days=1), month) for month in range(8, 13) for hour in (9, 11, 23)]
        columns = {
            "order_date": pa.array([moment for moment, _ in sold], pa.timestamp("us", tz="UTC")),
            "amount": pa.array([Decimal(month) for _, month in sold], pa.decimal128(18, 2)),
        }
        self.snapshot = self.publish(pa.table(columns))
        card = self.spec("Net sales?", [sales_between("2026-11-01", "2026-12-01")], self.SALES, business_timezone=zone)
        kpi = self.execute(card, today=date(2026, 12, 1), business_timezone=zone).result["kpi"]
        self.assertEqual((kpi["text"], kpi["previous"]["text"]), ("₹34", "₹31"))
        self.assertEqual([p["text"] for p in kpi["trend"]["points"]], ["₹25", "₹28", "₹31", "₹34"])


class TestExtraFilters(CardCase):
    def test_a_page_filter_narrows_every_query_that_has_the_column(self) -> None:
        spec = self.spec("Net sales last month?", [NOVEMBER_V_OCTOBER], "**₹{0:current_value|0|,.0f}** {0}")
        north = self.execute(spec, extra_filters=[FilterPredicate("region", FilterOperator.EQ, "north")])
        self.assertEqual((north.result["headline"]["value"], north.result["unfiltered"]), (30 * 111.0, []))
        other = self.execute(spec, extra_filters=[FilterPredicate("channel", FilterOperator.EQ, "web")])
        self.assertEqual((other.result["headline"]["value"], other.result["unfiltered"]), (5460.0, ["q1"]))


if __name__ == "__main__":
    unittest.main()
