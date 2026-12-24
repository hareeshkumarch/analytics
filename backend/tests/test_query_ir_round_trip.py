import json
import unittest
from typing import Any

from hypothesis import given, settings, strategies as st

from app.domain.query_ir import (
    COHORT_GRAINS,
    MAX_BUCKETS,
    MAX_COHORT_PERIODS,
    MAX_FUNNEL_STEPS,
    MAX_FUNNEL_WINDOW_DAYS,
    MAX_PERCENTILES,
    MAX_FORECAST_HORIZON,
    MAX_TREND_WINDOW,
    SUPPORTED_KEYS,
    TREND_GRAINS,
    parse_query_ir,
    query_ir_to_dict,
)
from app.domain.query_parts import MAX_QUERY_ROWS, AggregateFunction, FilterOperator
from app.domain.skill_ir import (
    CYCLES,
    CORRELATION_GRAINS,
    LIFETIME_GRAINS,
    MAX_COMPARED_GROUPS,
    MAX_DELAY,
    MAX_FACTORS,
    MAX_LIFETIME_PERIODS,
    MAX_TOP_SHARES,
    MIN_FACTORS,
    MOVEMENT_GRAINS,
    TIME_UNITS,
)

NAMES = st.text(st.characters(categories=("L", "N"), include_characters="_ ()₹.-"), min_size=1, max_size=20).filter(lambda s: s.strip() == s)
DATES = st.dates().map(lambda d: d.isoformat())
SCALARS = st.one_of(NAMES, st.integers(-(10**9), 10**9), st.floats(allow_nan=False, allow_infinity=False, width=32), st.booleans())
NO_VALUE = (FilterOperator.IS_NULL, FilterOperator.IS_NOT_NULL)

METRIC = st.one_of(
    st.fixed_dictionaries({"alias": NAMES, "func": st.sampled_from([f.value for f in AggregateFunction]), "field_id": NAMES}),
    st.fixed_dictionaries({"alias": NAMES, "metric_id": NAMES}),
)
FILTER = st.one_of(
    st.fixed_dictionaries({"field_id": NAMES, "op": st.sampled_from([o.value for o in NO_VALUE])}),
    st.fixed_dictionaries({"field_id": NAMES, "op": st.just("in"), "value": st.lists(NAMES, min_size=1, max_size=4)}),
    st.fixed_dictionaries(
        {
            "field_id": NAMES,
            "op": st.sampled_from([o.value for o in FilterOperator if o not in NO_VALUE and o != FilterOperator.IN]),
            "value": SCALARS,
        }
    ),
)
ORDER = st.fixed_dictionaries({"field_id": NAMES, "direction": st.sampled_from(["asc", "desc"])})
UNIQUE_NAMES = st.lists(NAMES, unique=True, max_size=3)


def query(operation: str, **fields: st.SearchStrategy[Any]) -> st.SearchStrategy[dict[str, Any]]:
    return st.fixed_dictionaries(
        {"operation": st.just(operation), "purpose": st.text(max_size=40), **fields},
        optional={"filters": st.lists(FILTER, max_size=3), "limit": st.integers(1, MAX_QUERY_ROWS)},
    )


def measured(*functions: str) -> st.SearchStrategy[dict[str, Any]]:
    return st.fixed_dictionaries({"alias": NAMES, "func": st.sampled_from(functions), "field_id": NAMES})


def several(one: st.SearchStrategy[dict[str, Any]]) -> st.SearchStrategy[list[dict[str, Any]]]:
    return st.lists(one, min_size=2, max_size=3, unique_by=lambda m: m["alias"])


def changes(driver: str, value: st.SearchStrategy[str] | None) -> st.SearchStrategy[list[dict[str, Any]]]:
    fields: dict[str, st.SearchStrategy[Any]] = {"driver": st.just(driver), "percent": st.integers(-100, 1000)}
    return st.lists(st.fixed_dictionaries({**fields, **({"value": value} if value is not None else {})}), min_size=1, max_size=1 if value is None else 3, unique_by=lambda c: c.get("value"))


TOTAL = measured("sum", "count")
GROUPS = st.lists(NAMES, min_size=2, max_size=MAX_COMPARED_GROUPS, unique=True)
FACTORS = st.lists(NAMES, min_size=MIN_FACTORS, max_size=MAX_FACTORS, unique=True)

QUERIES = {
    "aggregate": query(
        "aggregate",
        table_id=NAMES,
        metrics=st.lists(METRIC, min_size=1, max_size=3, unique_by=lambda m: m["alias"]),
        group_by=UNIQUE_NAMES,
        order_by=st.lists(ORDER, max_size=2),
    ),
    "detail": query("detail", table_id=NAMES, select_fields=st.lists(NAMES, min_size=1, max_size=4, unique=True), order_by=st.lists(ORDER, max_size=2)),
    "compare_periods": query(
        "compare_periods",
        table_id=NAMES,
        date_field=NAMES,
        metric=METRIC,
        current_start=DATES,
        current_end=DATES,
        previous_start=DATES,
        previous_end=DATES,
        group_by=UNIQUE_NAMES,
    ),
    "contribution_breakdown": query("contribution_breakdown", table_id=NAMES, metric=METRIC, dimension_field=NAMES),
    "distribution": query("distribution", table_id=NAMES, field_id=NAMES, buckets=st.integers(1, MAX_BUCKETS)),
    "reconciliation_lookup": query(
        "reconciliation_lookup",
        left_table_id=NAMES,
        right_table_id=NAMES,
        left_key=NAMES,
        right_key=NAMES,
        left_amount_field=NAMES,
        right_amount_field=NAMES,
    ),
    "trend": query(
        "trend",
        table_id=NAMES,
        date_field=NAMES,
        metric=METRIC,
        grain=st.sampled_from(TREND_GRAINS),
        window=st.integers(1, MAX_TREND_WINDOW),
    ),
    "forecast": query(
        "forecast",
        table_id=NAMES,
        date_field=NAMES,
        metric=METRIC,
        grain=st.sampled_from(TREND_GRAINS),
        horizon=st.integers(1, MAX_FORECAST_HORIZON),
    ),
    "anomalies": query("anomalies", table_id=NAMES, date_field=NAMES, metric=METRIC, grain=st.sampled_from(TREND_GRAINS)),
    "percentiles": query(
        "percentiles",
        table_id=NAMES,
        field_id=NAMES,
        percentiles=st.lists(st.integers(1, 99).map(lambda n: n / 100), min_size=1, max_size=MAX_PERCENTILES, unique=True),
        group_by=UNIQUE_NAMES,
    ),
    "outliers": query("outliers", table_id=NAMES, field_id=NAMES, group_by=st.lists(NAMES, max_size=1)),
    "cohort_retention": query(
        "cohort_retention",
        table_id=NAMES,
        entity_field=NAMES,
        date_field=NAMES,
        grain=st.sampled_from(COHORT_GRAINS),
        periods=st.integers(1, MAX_COHORT_PERIODS),
        cohorts_from=DATES,
        cohorts_to=DATES,
    ),
    "funnel": query(
        "funnel",
        table_id=NAMES,
        entity_field=NAMES,
        step_field=NAMES,
        steps=st.lists(NAMES, min_size=2, max_size=MAX_FUNNEL_STEPS, unique=True),
        date_field=NAMES,
        within_days=st.integers(0, MAX_FUNNEL_WINDOW_DAYS),
    ),
    "compare_groups": st.one_of(
        query("compare_groups", table_id=NAMES, group_field=NAMES, groups=GROUPS, metric=measured("avg")),
        query("compare_groups", table_id=NAMES, group_field=NAMES, groups=GROUPS, entity_field=NAMES, metric=measured("sum", "count", "avg", "min", "max")),
        query("compare_groups", table_id=NAMES, group_field=NAMES, groups=GROUPS, entity_field=NAMES, success=st.lists(FILTER, min_size=1, max_size=2)),
    ),
    "correlation": st.one_of(
        query("correlation", table_id=NAMES, metrics=several(METRIC), date_field=NAMES, grain=st.sampled_from(CORRELATION_GRAINS)),
        query("correlation", table_id=NAMES, metrics=several(METRIC).filter(lambda m: len(m) == 2), date_field=NAMES, max_delay=st.integers(1, MAX_DELAY)),
        query("correlation", table_id=NAMES, metrics=several(METRIC), entity_field=NAMES),
        query("correlation", table_id=NAMES, metrics=several(measured("avg"))),
    ),
    "concentration": query(
        "concentration",
        table_id=NAMES,
        entity_field=NAMES,
        metric=TOTAL,
        top_shares=st.lists(st.integers(1, 99).map(lambda n: n / 100), min_size=1, max_size=MAX_TOP_SHARES),
    ),
    "rfm_segments": query("rfm_segments", table_id=NAMES, entity_field=NAMES, date_field=NAMES, metric=TOTAL, order_field=NAMES, as_of=DATES),
    "bought_together": query("bought_together", table_id=NAMES, basket_field=st.just("order"), item_field=st.just("item"), min_baskets=st.integers(1, 50)),
    "time_between": st.one_of(
        query("time_between", table_id=NAMES, between=st.just("dates"), date_field=NAMES, end_date_field=NAMES, unit=st.sampled_from(TIME_UNITS)),
        query(
            "time_between",
            table_id=NAMES,
            between=st.sampled_from(["next", "first_two"]),
            date_field=NAMES,
            entity_field=NAMES,
            order_field=NAMES,
            starting_from=DATES,
            starting_to=DATES,
            group_by=st.lists(NAMES, max_size=1),
        ),
        query(
            "time_between",
            table_id=NAMES,
            between=st.just("steps"),
            date_field=NAMES,
            entity_field=NAMES,
            step_field=NAMES,
            steps=st.lists(NAMES, min_size=2, max_size=2, unique=True),
        ),
    ),
    "new_vs_returning": query(
        "new_vs_returning",
        table_id=NAMES,
        entity_field=NAMES,
        date_field=NAMES,
        grain=st.sampled_from(MOVEMENT_GRAINS),
        metric=TOTAL,
        starting_from=DATES,
    ),
    "what_if": st.one_of(
        query("what_if", table_id=NAMES, metric=TOTAL, dimension_field=NAMES, changes=changes("volume", NAMES)),
        query(
            "what_if",
            table_id=NAMES,
            metric=TOTAL,
            changes=st.lists(
                st.fixed_dictionaries({"driver": st.just("volume"), "percent": st.integers(-100, 1000), "field_id": NAMES, "value": NAMES}),
                min_size=1,
                max_size=3,
                unique_by=lambda c: (c["driver"], c["field_id"], c["value"]),
            ),
        ),
        query("what_if", table_id=NAMES, metric=TOTAL, per=measured("sum", "count").map(lambda m: {**m, "alias": "per"}), changes=changes("rate", None)),
    ),
    "adjusted_effects": st.one_of(
        query("adjusted_effects", table_id=NAMES, factors=FACTORS, metric=measured("avg")),
        query("adjusted_effects", table_id=NAMES, factors=FACTORS, success=st.lists(FILTER, min_size=1, max_size=2)),
    ).filter(lambda q: (q.get("metric") or {}).get("field_id") not in q["factors"] and q.get("entity_field") not in q["factors"]),
    "lifetime_value": query(
        "lifetime_value",
        table_id=NAMES,
        entity_field=NAMES,
        date_field=NAMES,
        metric=TOTAL,
        grain=st.sampled_from(LIFETIME_GRAINS),
        periods=st.integers(1, MAX_LIFETIME_PERIODS),
        group_by=st.lists(NAMES, min_size=1, max_size=1),
        starting_from=DATES,
    ),
    "season_pattern": query("season_pattern", table_id=NAMES, date_field=NAMES, metric=TOTAL, cycle=st.sampled_from(sorted(CYCLES))),
}


class TestQueriesSurviveStorage(unittest.TestCase):
    def test_every_operation_is_covered(self) -> None:
        self.assertEqual(set(QUERIES), set(SUPPORTED_KEYS))

    @settings(max_examples=300, deadline=None)
    @given(st.one_of(*QUERIES.values()))
    def test_a_stored_query_reads_back_the_same(self, arguments: dict[str, Any]) -> None:
        ir = parse_query_ir(arguments)
        stored = json.loads(json.dumps(query_ir_to_dict(ir)))
        self.assertEqual(parse_query_ir(stored), ir)
        self.assertEqual(query_ir_to_dict(parse_query_ir(stored)), stored)


if __name__ == "__main__":
    unittest.main()
