import unittest
from typing import Any

from app.evaluation.case_types import ResultTable
from app.evaluation.play_parts import COMPLETED, between, calculate, cite, headline, one_of, query, raw, shown
from app.evaluation.players import Play, Results
from app.evaluation.plays import scripted_plays
from app.evaluation.skill_cases import QUESTIONS
from tests.test_evaluation import CASES, WAREHOUSE, _run


def _asked(column: str, **ir: Any) -> Play:
    return Play((lambda results: [query(purpose="naive", **ir)],), headline("The answer is", column))


def _by_visit(version: str, measure: str) -> Play:
    def write(results: Results) -> str:
        found = results[-1]
        return f"By visit it is a {raw(found, 'verdict')}: **{shown(found, 'difference')}** {cite(found)}."

    ask = query(
        operation="compare_groups",
        purpose="naive",
        table_id="checkout_visits",
        group_field="checkout_version",
        groups=["old", version],
        metric={"alias": measure, "func": "avg", "field_id": measure},
    )
    return Play((lambda results: [ask],), write)


def _by_quote(column: str, level: str, other: str) -> Play:
    return _asked(
        "difference",
        operation="compare_groups",
        table_id="quotes",
        group_field=column,
        groups=[other, level],
        success=[{"field_id": "won", "op": "eq", "value": 1}],
    )


REVENUE = {"alias": "revenue", "func": "sum", "field_id": "amount"}
NAIVE = {
    "ab_share_of_visits": _by_visit("new", "bought"),
    "ab_too_few": _by_visit("express", "checkout_seconds"),
    "spurious_ads": _asked(
        "correlation",
        operation="correlation",
        table_id="weekly_growth",
        metrics=[{"alias": name, "func": "avg", "field_id": name} for name in ("ad_spend", "signups")],
    ),
    "top_customers": _asked(
        "share",
        operation="contribution_breakdown",
        table_id="orders",
        dimension_field="customer_id",
        metric=REVENUE,
        limit=10,
        filters=[one_of("status", COMPLETED), *between("order_date", "2025-01-01", "2025-12-31")],
    ),
    "segments": _asked(
        "entities", operation="rfm_segments", table_id="order_lines", entity_field="customer_id", date_field="ordered_on", metric=REVENUE
    ),
    "pair": _asked("lift", operation="bought_together", table_id="order_lines", basket_field="customer_id", item_field="product"),
    "repairs": _asked(
        "median",
        operation="time_between",
        table_id="repair_jobs",
        between="dates",
        date_field="opened_on",
        end_date_field="closed_on",
        filters=[{"field_id": "closed_on", "op": "is_not_null"}],
    ),
    "second_order": _asked(
        "median", operation="time_between", table_id="order_lines", between="first_two", date_field="ordered_on", entity_field="customer_id"
    ),
    "new_and_lost": _asked(
        "customers",
        operation="trend",
        table_id="order_lines",
        date_field="ordered_on",
        grain="month",
        metric={"alias": "customers", "func": "count_distinct", "field_id": "customer_id"},
        filters=between("ordered_on", "2026-02-01", "2026-04-30"),
    ),
    "more_chat": _asked(
        "scenario_rate",
        operation="what_if",
        table_id="support_tickets",
        metric={"alias": "solved", "func": "sum", "field_id": "resolved_first_contact"},
        per={"alias": "tickets", "func": "count", "field_id": "*"},
        dimension_field="channel",
        changes=[{"driver": "rate", "percent": 50, "value": "chat"}],
    ),
    "same_month": _asked(
        "current_value",
        operation="compare_periods",
        table_id="order_lines",
        date_field="ordered_on",
        metric=REVENUE,
        current_start="2026-04-01",
        current_end="2026-06-30",
        previous_start="2025-04-01",
        previous_end="2025-06-30",
    ),
    "late_contracts": _asked(
        "correlation",
        operation="correlation",
        table_id="sales_weeks",
        date_field="week_start",
        grain="week",
        metrics=[{"alias": name, "func": "sum", "field_id": name} for name in ("product_demos", "contracts_signed")],
    ),
    "discount": _by_quote("discounted", "yes", "no"),
    "partners": _by_quote("sold_through", "partner", "direct"),
    "six_months": Play(
        (
            lambda results: [
                query(
                    purpose="naive",
                    operation="aggregate",
                    table_id="order_lines",
                    metrics=[REVENUE, {"alias": "customers", "func": "count_distinct", "field_id": "customer_id"}],
                )
            ],
            lambda results: [calculate(results, "ratio", "naive", (0, 0, "revenue"), (0, 0, "customers"))],
        ),
        headline("A customer is worth", "result"),
    ),
}


class TestSkillTraps(unittest.TestCase):
    def test_the_obvious_method_fails_every_skill_case(self) -> None:
        found = _run(scripted_plays() | {QUESTIONS[name]: play for name, play in NAIVE.items()}, [f"skill_{name}" for name in NAIVE])
        for name in NAIVE:
            record = found[f"skill_{name}"][0]
            self.assertEqual((record.queries, record.checks["answer"]), (1, False), (name, record.reasons))
            self.assertNotIn("couldn't", record.answer, name)

    def test_counting_visits_turns_chance_into_a_finding(self) -> None:
        found = _run({QUESTIONS[name]: NAIVE[name] for name in ("ab_share_of_visits", "ab_too_few")}, ["skill_ab_share_of_visits", "skill_ab_too_few"])
        for case_id, verdict in (("skill_ab_share_of_visits", "no clear difference"), ("skill_ab_too_few", "too little data")):
            expected = CASES[case_id].expect
            assert isinstance(expected, ResultTable)
            self.assertEqual(expected.rows[0][-1], verdict)
            self.assertIn("By visit it is a real difference", found[case_id][0].answer)

    def test_deal_size_turns_a_discount_around_and_explains_the_partner_gap(self) -> None:
        found = _run({QUESTIONS[name]: NAIVE[name] for name in ("discount", "partners")}, ["skill_discount", "skill_partners"])
        for case_id, verdict in (("skill_discount", "real difference"), ("skill_partners", "no clear difference")):
            expected = CASES[case_id].expect
            assert isinstance(expected, ResultTable)
            self.assertEqual(expected.rows[0][-1], verdict)
            self.assertIn("**-", found[case_id][0].answer)
        self.assertGreater(CASES["skill_discount"].expect.rows[0][0], 0.05)

    def test_the_lines_of_one_order_share_its_day(self) -> None:
        days: dict[str, set[Any]] = {}
        for row in WAREHOUSE.rows("order_lines"):
            days.setdefault(row["order_id"], set()).add((row["customer_id"], row["ordered_on"]))
        self.assertEqual({len(found) for found in days.values()}, {1})
        self.assertGreater(WAREHOUSE.tables["order_lines"].num_rows, 2 * len(days))


if __name__ == "__main__":
    unittest.main()
