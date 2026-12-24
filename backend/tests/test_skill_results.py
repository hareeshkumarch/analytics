import json
import random
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pyarrow as pa

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.providers import ToolCallResult
from app.application.services.answer_check import AnswerCheck, Draft
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.card_executor import execute_card
from app.application.services.card_spec import build_card_spec
from app.application.services.charts import build_answer_charts
from app.application.services.query_guide import OPERATIONS, PARAMETER_LIST
from app.application.services.semantic_metrics import resolve_metric_refs
from app.application.services.tool_definitions import RUN_QUERY_SCHEMA
from app.application.services.tool_evidence import method_notes
from app.bootstrap.container import build_container
from app.domain.query_ir import SUPPORTED_KEYS, parse_query_ir
from app.domain.skill_ir import DEFAULT_PAIRS, SKILL_KEYS
from app.domain.skills import SKILLS
from tests.support import answer_from, publish_tables

REVENUE = {"alias": "revenue", "func": "sum", "field_id": "amount"}
QUERIES: dict[str, dict[str, Any]] = {
    "compare_groups": {"group_field": "channel", "groups": ["web", "store"], "entity_field": "order_id", "metric": REVENUE},
    "correlation": {
        "metrics": [REVENUE, {"alias": "orders", "func": "count", "field_id": "*"}, {"alias": "buyers", "func": "count_distinct", "field_id": "customer"}],
        "date_field": "day",
        "grain": "week",
    },
    "concentration": {"entity_field": "customer", "metric": REVENUE},
    "rfm_segments": {"entity_field": "customer", "date_field": "day", "metric": REVENUE},
    "bought_together": {"basket_field": "customer", "item_field": "product"},
    "time_between": {"between": "next", "date_field": "day", "entity_field": "customer", "group_by": ["channel"]},
    "new_vs_returning": {"entity_field": "customer", "date_field": "day", "metric": REVENUE},
    "what_if": {"metric": REVENUE, "dimension_field": "channel", "changes": [{"driver": "volume", "value": "web", "percent": 10}]},
    "adjusted_effects": {"factors": ["channel", "product"], "metric": {"alias": "revenue", "func": "avg", "field_id": "amount"}},
    "lifetime_value": {"entity_field": "customer", "date_field": "day", "metric": REVENUE},
    "season_pattern": {"date_field": "day", "metric": REVENUE},
}


def sales(until: date = date(2026, 6, 30)) -> pa.Table:
    rng = random.Random(6)
    start = date(2026, 1, 1)
    rows = [
        (
            f"o{n}",
            f"c{rng.randrange(60)}",
            start + timedelta(days=rng.randrange((until - start).days + 1)),
            rng.choice(("web", "store")),
            rng.choice(("tea", "cup", "pot")),
            Decimal(rng.randrange(500, 9000)) / 100,
        )
        for n in range(900)
    ]
    rows.append(("o900", "c1", until, "web", "tea", Decimal("5.00")))
    names = ("order_id", "customer", "day", "channel", "product", "amount")
    table = pa.table({name: [row[at] for row in rows] for at, name in enumerate(names)})
    return table.set_column(5, "amount", table["amount"].cast(pa.decimal128(12, 2)))


class ResultCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.container = build_container(artifact_root=folder.name)
        self.engine = SnapshotQueryEngine(self.container.artifacts, SqlGlotQueryCompiler())
        self.snapshot = publish_tables(self.container, {"sales": sales()})

    def ask(self, operation: str, **query: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        box = AnalyticsToolbox(engine=self.engine, snapshot=self.snapshot, semantics=None, budget=ToolBudget(5, 5))
        arguments = {"operation": operation, "purpose": f"{operation} test", "table_id": "sales", **(query or QUERIES[operation])}
        outcome = box.execute(ToolCallResult("c", "run_query_ir", arguments))
        self.assertFalse(outcome.is_error, outcome.content)
        assert outcome.evidence is not None
        return json.loads(outcome.content), outcome.evidence


class TestToolGuide(unittest.TestCase):
    def test_every_operation_says_what_it_answers_and_what_it_takes(self) -> None:
        self.assertEqual(OPERATIONS.keys(), SUPPORTED_KEYS.keys())
        self.assertEqual(set(SKILLS), set(SKILL_KEYS))
        self.assertEqual(len(PARAMETER_LIST.splitlines()), len(SUPPORTED_KEYS))
        self.assertEqual(RUN_QUERY_SCHEMA["properties"]["operation"]["enum"], list(OPERATIONS))
        openings = [text.split(":")[0].split(",")[0] for text in OPERATIONS.values()]
        self.assertEqual(len(set(openings)), len(openings))

    def test_every_parameter_is_offered_and_every_offered_one_is_used(self) -> None:
        offered = set(RUN_QUERY_SCHEMA["properties"]) - {"operation", "purpose", "filters", "limit", "period"}
        self.assertEqual(offered, set().union(*SUPPORTED_KEYS.values()))


class TestSkillEvidence(ResultCase):
    def test_the_model_gets_the_reading_and_the_person_the_assumption(self) -> None:
        for operation in SKILLS:
            with self.subTest(operation):
                payload, evidence = self.ask(operation)
                self.assertEqual(payload["reads"], SKILLS[operation].reads)
                self.assertEqual(evidence["method"], SKILLS[operation].assumes)
                self.assertEqual(method_notes([evidence], [evidence["evidence_id"]])[-1], SKILLS[operation].assumes)
                self.assertEqual(method_notes([evidence], []), [])
                self.assertLessEqual(set(evidence["percent_columns"]), set(evidence["columns"]))
                self.assertLessEqual(set(evidence["currencies"]), set(evidence["columns"]))
                self.assertLessEqual(set(evidence["additive_columns"]), set(evidence["columns"]))

    def test_every_money_column_named_in_the_facts_exists(self) -> None:
        for operation, column in (("compare_groups", "difference"), ("concentration", "revenue"), ("rfm_segments", "average_per_entity"), ("new_vs_returning", "revenue_from_new"), ("what_if", "scenario"), ("adjusted_effects", "adjusted_difference"), ("lifetime_value", "value_so_far")):
            with self.subTest(operation):
                self.assertEqual(self.ask(operation)[1]["currencies"][column], "INR")

    def test_nested_shares_and_scenarios_can_not_be_added_up(self) -> None:
        for operation in ("concentration", "what_if", "compare_groups", "adjusted_effects", "lifetime_value"):
            self.assertEqual(self.ask(operation)[1]["additive_columns"], [])
        self.assertIn("revenue_from_new", self.ask("new_vs_returning")[1]["additive_columns"])

    def test_the_check_reads_rates_in_points_and_knows_what_the_result_says_of_itself(self) -> None:
        query = {**QUERIES["adjusted_effects"], "success": [{"field_id": "amount", "op": "gt", "value": 50}]}
        del query["metric"]
        _, first = self.ask("adjusted_effects", **query)
        _, second = self.ask("adjusted_effects", **{**query, "factors": query["factors"][::-1]})
        gap = Decimal(str(first["rows"][0][first["columns"].index("adjusted_difference")])) * 100
        text = f"It is **{abs(gap):.1f}%** [{first['evidence_id']}], with a 95% range."
        draft = Draft(text, [{**item, "rows_withheld": False} for item in (first, second)])
        check = AnswerCheck(dataset="<dataset></dataset>", question="Does it matter?", turns=(), today=date(2026, 7, 2))
        self.assertIn(f"how to read it: {SKILLS['adjusted_effects'].guide}", check.message(draft))
        self.assertIn("fractions of one:", check.message(draft))
        names = [f"{item['evidence_id']}" for item in (first, second)]
        self.assertEqual(len(set(names)), 2)
        same = next(row for row, values in enumerate(second["rows"]) if values[:2] == first["rows"][0][:2])
        entry = {"baseline": [], "power_of_ten": 0, "percent": True, "reads": "fall" if gap < 0 else "value"}
        report = {
            "numbers": [{"number": 1, "source": "cell", "cells": [f"E2.r{same}.adjusted_difference"], **entry}, {"number": 2, "source": "dataset", "cells": [], **entry}],
            "passages": [{"passage": n, "verdict": "right", "problem": ""} for n in range(1, len(draft.passages) + 1)],
            "answered": "fully",
            "missing": "",
            "criteria": [],
            "follow_ups": [],
        }
        self.assertEqual(check.read(report, draft, final=True).problems, ())

    def test_cautions_reach_the_model(self) -> None:
        payload, evidence = self.ask("new_vs_returning")
        self.assertIn("The data starts", payload["note"])
        self.assertEqual(evidence["cautions"], ["The data starts in the month of 2026-01-01, so everyone there counts as new, and the next few months still count some earlier ones as new."])

    def test_the_strongest_pairs_are_a_whole_answer(self) -> None:
        payload, evidence = self.ask("bought_together", basket_field="day", item_field="customer", min_baskets=3)
        self.assertEqual((payload["status"], evidence["truncated"], evidence["row_count"]), ("success", False, DEFAULT_PAIRS))
        self.assertIn("top or first list", payload["note"])

    def test_a_group_that_names_single_records_is_withheld(self) -> None:
        payload, evidence = self.ask("compare_groups", group_field="order_id", groups=["o1", "o2"], metric={"alias": "a", "func": "avg", "field_id": "amount"})
        self.assertTrue(evidence["rows_withheld"])
        self.assertEqual(payload["rows"], [])
        self.assertNotIn("too few", payload["note"])

    def test_approved_metrics_work_in_every_skill_that_takes_one(self) -> None:
        semantics = {
            "approved": True,
            "metrics": [{"metric_id": "net", "display_name": "Net", "expression": "sum(amount)", "grain": "sales", "func": "sum", "field_id": "amount", "filters": []}],
        }
        for operation, query in QUERIES.items():
            if "metric" not in query:
                continue
            ir = parse_query_ir({"operation": operation, "table_id": "sales", **query, "metric": {"alias": "revenue", "metric_id": "net"}})
            resolved, used = resolve_metric_refs(ir, semantics)
            self.assertEqual((used, getattr(resolved, "metric").field_id), (["net"], "amount"), operation)


class TestSkillCharts(ResultCase):
    def test_each_skill_draws_what_it_found(self) -> None:
        expected = {
            "compare_groups": ("bar", ("value",), "INR", False),
            "correlation": ("bar", ("correlation",), None, False),
            "concentration": ("bar", ("share_of_total",), None, True),
            "rfm_segments": ("bar", ("share_of_entities", "share_of_total"), None, True),
            "bought_together": ("bar", ("lift",), None, False),
            "time_between": ("bar", ("median",), None, False),
            "new_vs_returning": ("line", ("new", "returning", "lost"), None, False),
            "what_if": ("bar", ("baseline", "scenario"), "INR", False),
            "adjusted_effects": ("bar", ("adjusted_difference", "plain_difference"), "INR", False),
            "lifetime_value": ("line", ("value_so_far",), "INR", False),
        }
        for operation, wanted in expected.items():
            with self.subTest(operation):
                evidence = self.ask(operation)[1]
                (chart,) = build_answer_charts([evidence], {evidence["evidence_id"]})
                self.assertEqual((chart.chart_type, chart.y_fields, chart.currency, chart.percent), wanted)

    def test_labels_say_what_is_compared(self) -> None:
        for operation, labels in (("compare_groups", ["web", "store"]), ("concentration", ["Top 1%", "Top 5%", "Top 10%", "Top 20%", "Top 50%"]), ("what_if", ["(all)", "web", "store"])):
            evidence = self.ask(operation)[1]
            (chart,) = build_answer_charts([evidence], {evidence["evidence_id"]})
            self.assertEqual([row[0] for row in chart.rows], labels)

    def test_a_change_to_a_rate_draws_the_rate(self) -> None:
        orders = {"alias": "orders", "func": "count", "field_id": "*"}
        _, evidence = self.ask("what_if", **QUERIES["what_if"], per=orders)
        (chart,) = build_answer_charts([evidence], {evidence["evidence_id"]})
        self.assertEqual((chart.y_fields, chart.currency), (("baseline_rate", "scenario_rate"), "INR"))

    def test_delays_and_kinds_of_customers_have_charts_of_their_own(self) -> None:
        metrics = QUERIES["correlation"]["metrics"][:2]
        _, evidence = self.ask("correlation", metrics=metrics, date_field="day", grain="week", max_delay=2)
        (chart,) = build_answer_charts([evidence], {evidence["evidence_id"]})
        self.assertEqual([row[0] for row in chart.rows], ["same week", "1 week later", "2 weeks later"])
        _, evidence = self.ask("lifetime_value", **QUERIES["lifetime_value"], group_by=["channel"])
        (chart,) = build_answer_charts([evidence], {evidence["evidence_id"]})
        self.assertEqual((chart.chart_type, {row[0] for row in chart.rows}), ("bar", {"web", "store"}))

    def test_a_year_on_year_trend_draws_both_years(self) -> None:
        _, evidence = self.ask("trend", date_field="day", metric=REVENUE, grain="month", compare_year=True)
        (chart,) = build_answer_charts([evidence], {evidence["evidence_id"]})
        self.assertEqual(chart.y_fields, ("revenue", "year_ago"))


class TestSkillCards(ResultCase):
    def card(self, query: dict[str, Any], markdown: str, today: date = date(2026, 7, 2), snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        run, evidence = answer_from(self.engine, self.snapshot, "q", [{"purpose": "p", "table_id": "sales", **query}], markdown, asked_at="2026-07-02T09:00:00+00:00")
        spec = build_card_spec(run, evidence, self.snapshot, None, "UTC")
        assert spec is not None
        self.spec = spec
        return execute_card(spec, snapshot or self.snapshot, None, self.engine, today=today, business_timezone="UTC").result

    def test_every_skill_can_be_kept_as_a_card_and_rerun(self) -> None:
        columns = {
            "compare_groups": "value",
            "correlation": "correlation",
            "concentration": "revenue",
            "rfm_segments": "entities",
            "bought_together": "lift",
            "time_between": "finished",
            "new_vs_returning": "active",
            "what_if": "scenario",
            "adjusted_effects": "average",
            "lifetime_value": "value_so_far",
        }
        for operation, column in columns.items():
            with self.subTest(operation):
                query = {"operation": operation, **QUERIES[operation]}
                result = self.card(query, "It is **{0:" + column + "|0|,.4f}** {0}.")
                self.assertIsNotNone(result["headline"]["value"])
                self.assertEqual(len(result["charts"]), 1)
                self.assertIn(SKILLS[operation].assumes, result["notes"])

    def test_a_card_that_starts_last_month_moves_with_the_calendar(self) -> None:
        query = {
            "operation": "new_vs_returning",
            **QUERIES["new_vs_returning"],
            "starting_from": "2026-06-01",
            "starting_to": "2026-06-30",
            "period": {"kind": "relative", "unit": "month", "count": 1},
        }
        first = self.card(query, "There were **{0:active|0|,.0f}** {0} buyers.")
        self.assertEqual((self.spec["dates"]["mode"], [p["text"] for p in first["periods"]]), ("rolling", ["Jun 2026"]))
        newer = publish_tables(self.container, {"sales": sales(date(2026, 7, 31))})
        later = self.card(query, "There were **{0:active|0|,.0f}** {0} buyers.", today=date(2026, 8, 3), snapshot=newer)
        self.assertEqual([p["text"] for p in later["periods"]], ["Jul 2026"])
        self.assertEqual(later["evidence"][0]["query_ir"]["starting_from"], "2026-07-01")
        self.assertEqual(later["evidence"][0]["rows"][0][0], "2026-07-01")


if __name__ == "__main__":
    unittest.main()
