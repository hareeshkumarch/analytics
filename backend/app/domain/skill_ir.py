from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Union

from app.domain.periods import TimeFrame
from app.domain.query_parts import (
    DEFAULT_LIST_ROWS,
    MAX_QUERY_ROWS,
    AggregateFunction,
    AggregateMetricSpec,
    FilterPredicate,
    Lookup,
    QueryIRParseError,
    choice,
    distinct_flag,
    filter_list,
    ident,
    lookup_list,
    metric_spec,
    number_between,
    purpose_text,
    row_limit,
    time_frame,
)

MAX_COMPARED_GROUPS = 6
MIN_CORRELATED = 2
MAX_CORRELATED = 5
CORRELATION_GRAINS = ("day", "week", "month", "quarter")
MAX_TOP_SHARES = 8
DEFAULT_TOP_SHARES = (0.01, 0.05, 0.1, 0.2, 0.5)
DEFAULT_PAIRS = 20
DEFAULT_MIN_BASKETS = 5
MAX_MIN_BASKETS = 1_000_000
BETWEEN = ("dates", "next", "first_two", "steps")
TIME_UNITS = ("day", "hour")
MOVEMENT_GRAINS = ("day", "week", "month", "quarter", "year")
CYCLES = {"day_of_week": "day", "month_of_year": "month", "quarter_of_year": "quarter"}
DRIVERS = ("volume", "rate")
MAX_SCENARIO_CHANGES = 10
MIN_SCENARIO_PERCENT = -100
MAX_SCENARIO_PERCENT = 1000
MAX_VALUE_CHARS = 200
MAX_DELAY = 24
MIN_FACTORS = 2
MAX_FACTORS = 5
LIFETIME_GRAINS = ("week", "month", "quarter", "year")
DEFAULT_LIFETIME_PERIODS = 12
MAX_LIFETIME_PERIODS = 36
_COUNT_ROWS = AggregateMetricSpec("rows", AggregateFunction.COUNT, "*")
_TOTAL = AggregateMetricSpec("value", AggregateFunction.SUM, "")


@dataclass(frozen=True, slots=True)
class TableQuery:
    table_id: str = ""
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class CompareGroupsQueryIR(TableQuery):
    operation: Literal["compare_groups"] = "compare_groups"
    group_field: str = ""
    groups: tuple[str, ...] = ()
    metric: AggregateMetricSpec | None = None
    success: tuple[FilterPredicate, ...] = ()
    entity_field: str = ""
    per: AggregateMetricSpec | None = None


@dataclass(frozen=True, slots=True)
class CorrelationQueryIR(TableQuery):
    operation: Literal["correlation"] = "correlation"
    metrics: tuple[AggregateMetricSpec, ...] = ()
    date_field: str = ""
    grain: str = ""
    entity_field: str = ""
    max_delay: int = 0


@dataclass(frozen=True, slots=True)
class ConcentrationQueryIR(TableQuery):
    operation: Literal["concentration"] = "concentration"
    entity_field: str = ""
    metric: AggregateMetricSpec = _TOTAL
    top_shares: tuple[float, ...] = DEFAULT_TOP_SHARES


@dataclass(frozen=True, slots=True)
class RfmSegmentsQueryIR(TableQuery):
    operation: Literal["rfm_segments"] = "rfm_segments"
    entity_field: str = ""
    date_field: str = ""
    metric: AggregateMetricSpec = _TOTAL
    order_field: str = ""
    as_of: str = ""


@dataclass(frozen=True, slots=True)
class BoughtTogetherQueryIR(TableQuery):
    operation: Literal["bought_together"] = "bought_together"
    limit: int = DEFAULT_PAIRS
    basket_field: str = ""
    item_field: str = ""
    min_baskets: int = DEFAULT_MIN_BASKETS


@dataclass(frozen=True, slots=True)
class TimeBetweenQueryIR(TableQuery):
    operation: Literal["time_between"] = "time_between"
    limit: int = DEFAULT_LIST_ROWS
    between: str = "dates"
    date_field: str = ""
    end_date_field: str = ""
    entity_field: str = ""
    order_field: str = ""
    step_field: str = ""
    steps: tuple[str, ...] = ()
    group_by: tuple[str, ...] = ()
    unit: str = "day"
    starting_from: str = ""
    starting_to: str = ""


@dataclass(frozen=True, slots=True)
class NewVsReturningQueryIR(TableQuery):
    operation: Literal["new_vs_returning"] = "new_vs_returning"
    entity_field: str = ""
    date_field: str = ""
    grain: str = "month"
    metric: AggregateMetricSpec = _COUNT_ROWS
    starting_from: str = ""
    starting_to: str = ""


@dataclass(frozen=True, slots=True)
class SeasonPatternQueryIR(TableQuery):
    operation: Literal["season_pattern"] = "season_pattern"
    date_field: str = ""
    cycle: str = "day_of_week"
    metric: AggregateMetricSpec = _COUNT_ROWS


@dataclass(frozen=True, slots=True)
class ScenarioChange:
    driver: str
    percent: float
    value: str = ""
    field_id: str = ""


@dataclass(frozen=True, slots=True)
class WhatIfQueryIR(TableQuery):
    operation: Literal["what_if"] = "what_if"
    metric: AggregateMetricSpec = _TOTAL
    per: AggregateMetricSpec | None = None
    dimension_field: str = ""
    changes: tuple[ScenarioChange, ...] = field(default_factory=tuple)

    def column_of(self, change: ScenarioChange) -> str:
        return change.field_id or (self.dimension_field if change.value else "")

    @property
    def changed_columns(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys([*([self.dimension_field] if self.dimension_field else []), *(c for c in map(self.column_of, self.changes) if c)]))


@dataclass(frozen=True, slots=True)
class AdjustedEffectsQueryIR(TableQuery):
    operation: Literal["adjusted_effects"] = "adjusted_effects"
    factors: tuple[str, ...] = ()
    metric: AggregateMetricSpec | None = None
    success: tuple[FilterPredicate, ...] = ()
    entity_field: str = ""


@dataclass(frozen=True, slots=True)
class LifetimeValueQueryIR(TableQuery):
    operation: Literal["lifetime_value"] = "lifetime_value"
    entity_field: str = ""
    date_field: str = ""
    metric: AggregateMetricSpec = _TOTAL
    grain: str = "month"
    periods: int = DEFAULT_LIFETIME_PERIODS
    group_by: tuple[str, ...] = ()
    starting_from: str = ""
    starting_to: str = ""


SkillQueryIR = Union[
    CompareGroupsQueryIR,
    CorrelationQueryIR,
    ConcentrationQueryIR,
    RfmSegmentsQueryIR,
    BoughtTogetherQueryIR,
    TimeBetweenQueryIR,
    NewVsReturningQueryIR,
    WhatIfQueryIR,
    AdjustedEffectsQueryIR,
    LifetimeValueQueryIR,
    SeasonPatternQueryIR,
]


def _values(payload: dict[str, Any], key: str, fewest: int, most: int, meaning: str) -> tuple[str, ...]:
    raw = payload.get(key)
    valid = isinstance(raw, list) and fewest <= len(raw) <= most and all(isinstance(v, str) and v.strip() and len(v) <= MAX_VALUE_CHARS for v in raw)
    if not valid or not isinstance(raw, list):
        raise QueryIRParseError(f"'{key}' must list {fewest} to {most} {meaning}", failed_fields=(key,))
    if len(set(raw)) < len(raw):
        raise QueryIRParseError(f"Each value in '{key}' can appear once", failed_fields=(key,))
    return tuple(raw)


def _added_up(payload: dict[str, Any], operation: str, functions: tuple[AggregateFunction, ...]) -> AggregateMetricSpec:
    metric = metric_spec(payload.get("metric"), "metric")
    if not metric.metric_id and metric.func not in functions:
        raise QueryIRParseError(
            f"{operation} takes a metric with func {' or '.join(f.value for f in functions)}, not {metric.func.value}", failed_fields=("metric",)
        )
    return metric


_ADDS_UP = (AggregateFunction.SUM, AggregateFunction.COUNT)


def _common(payload: dict[str, Any], default_limit: int) -> dict[str, Any]:
    return {
        "table_id": ident(payload, "table_id"),
        "filters": filter_list(payload),
        "limit": row_limit(payload, default_limit),
        "purpose": purpose_text(payload),
        "period": time_frame(payload),
        "lookups": lookup_list(payload),
        "distinct_rows": distinct_flag(payload),
    }


def _outcome(payload: dict[str, Any], operation: str) -> tuple[AggregateMetricSpec | None, tuple[FilterPredicate, ...], str]:
    success = filter_list(payload, "success")
    entity = ident(payload, "entity_field", required=False)
    has_metric = payload.get("metric") not in (None, {})
    if has_metric == bool(success):
        raise QueryIRParseError(
            f"{operation} takes either metric (compare averages) or success (compare how often its conditions hold), and exactly one of them",
            failed_fields=("metric", "success"),
        )
    if not has_metric:
        return None, success, entity
    per_entity = (*_ADDS_UP, AggregateFunction.AVG, AggregateFunction.MIN, AggregateFunction.MAX)
    named = f"{operation} {'with' if entity else 'without'} entity_field"
    return _added_up(payload, named, per_entity if entity else (AggregateFunction.AVG,)), success, entity


def _denominator(payload: dict[str, Any]) -> AggregateMetricSpec | None:
    raw = payload.get("per")
    if not raw:
        return None
    per = metric_spec({"alias": "per", **raw} if isinstance(raw, dict) else raw, "per")
    if per.metric_id or per.func not in _ADDS_UP:
        raise QueryIRParseError("per is an object with func sum or count and a field_id", failed_fields=("per",))
    return per


def _compare_groups(payload: dict[str, Any]) -> CompareGroupsQueryIR:
    metric, success, entity = _outcome(payload, "compare_groups")
    per = _denominator(payload)
    if per is not None and (not entity or metric is None or metric.func not in _ADDS_UP):
        raise QueryIRParseError(
            "per compares a ratio of two totals per group, such as revenue per session: it needs entity_field and a metric with func sum or count",
            failed_fields=("per", "entity_field", "metric"),
        )
    return CompareGroupsQueryIR(
        **_common(payload, MAX_QUERY_ROWS),
        group_field=ident(payload, "group_field"),
        groups=_values(payload, "groups", 2, MAX_COMPARED_GROUPS, "values of group_field, the one to compare against first"),
        metric=metric,
        success=success,
        entity_field=entity,
        per=per,
    )


def _correlation(payload: dict[str, Any]) -> CorrelationQueryIR:
    raw = payload.get("metrics")
    if not isinstance(raw, list) or not MIN_CORRELATED <= len(raw) <= MAX_CORRELATED:
        raise QueryIRParseError(f"'metrics' must list {MIN_CORRELATED} to {MAX_CORRELATED} measures to compare with each other", failed_fields=("metrics",))
    metrics = tuple(metric_spec(m, "metrics") for m in raw)
    if len({m.alias for m in metrics}) < len(metrics):
        raise QueryIRParseError("Give each of the metrics its own alias", failed_fields=("metrics",))
    date_field, entity = ident(payload, "date_field", required=False), ident(payload, "entity_field", required=False)
    if date_field and entity:
        raise QueryIRParseError(
            "correlation compares one point per period (date_field and grain) or one per entity_field value, not both", failed_fields=("date_field", "entity_field")
        )
    if not date_field and not entity and any(not m.metric_id and m.func != AggregateFunction.AVG for m in metrics):
        raise QueryIRParseError(
            "Without date_field or entity_field each row is one point, so every metric uses func avg (the row's own value)", failed_fields=("metrics",)
        )
    if payload.get("grain") and not date_field:
        raise QueryIRParseError("'grain' goes with date_field", failed_fields=("grain",))
    delay = number_between(payload, "max_delay", 0, MAX_DELAY, 0)
    if delay and (not date_field or len(metrics) != MIN_CORRELATED):
        raise QueryIRParseError(
            "max_delay needs date_field and exactly two metrics: first the one that may act, then the one that may follow", failed_fields=("max_delay", "metrics")
        )
    return CorrelationQueryIR(
        **_common(payload, MAX_QUERY_ROWS),
        metrics=metrics,
        date_field=date_field,
        grain=choice(payload, "grain", CORRELATION_GRAINS, "month") if date_field else "",
        entity_field=entity,
        max_delay=delay,
    )


def _concentration(payload: dict[str, Any]) -> ConcentrationQueryIR:
    raw = payload.get("top_shares") or list(DEFAULT_TOP_SHARES)
    valid = isinstance(raw, list) and 1 <= len(raw) <= MAX_TOP_SHARES and all(
        isinstance(s, (int, float)) and not isinstance(s, bool) and 0 < s < 1 for s in raw
    )
    if not valid:
        raise QueryIRParseError(f"'top_shares' must be 1 to {MAX_TOP_SHARES} fractions between 0 and 1, such as [0.1, 0.2]", failed_fields=("top_shares",))
    return ConcentrationQueryIR(
        **_common(payload, MAX_QUERY_ROWS),
        entity_field=ident(payload, "entity_field"),
        metric=_added_up(payload, "concentration", _ADDS_UP),
        top_shares=tuple(sorted({round(float(s), 4) for s in raw})),
    )


def _rfm_segments(payload: dict[str, Any]) -> RfmSegmentsQueryIR:
    return RfmSegmentsQueryIR(
        **_common(payload, MAX_QUERY_ROWS),
        entity_field=ident(payload, "entity_field"),
        date_field=ident(payload, "date_field"),
        metric=_added_up(payload, "rfm_segments", _ADDS_UP),
        order_field=ident(payload, "order_field", required=False),
        as_of=ident(payload, "as_of", required=False),
    )


def _bought_together(payload: dict[str, Any]) -> BoughtTogetherQueryIR:
    basket, item = ident(payload, "basket_field"), ident(payload, "item_field")
    if basket == item:
        raise QueryIRParseError("basket_field and item_field must be two columns", failed_fields=("basket_field", "item_field"))
    return BoughtTogetherQueryIR(
        **_common(payload, DEFAULT_PAIRS),
        basket_field=basket,
        item_field=item,
        min_baskets=number_between(payload, "min_baskets", 1, MAX_MIN_BASKETS, DEFAULT_MIN_BASKETS),
    )


_TIME_BETWEEN_NEEDS: dict[str, tuple[str, ...]] = {
    "dates": ("end_date_field",),
    "next": ("entity_field",),
    "first_two": ("entity_field",),
    "steps": ("entity_field", "step_field", "steps"),
}
_TIME_BETWEEN_PARTS = ("end_date_field", "entity_field", "step_field", "steps", "order_field")


def _one_group(payload: dict[str, Any], operation: str) -> tuple[str, ...]:
    groups = payload.get("group_by") or []
    if not isinstance(groups, list) or len(groups) > 1 or not all(isinstance(g, str) and g for g in groups):
        raise QueryIRParseError(f"{operation} accepts at most one group_by column", failed_fields=("group_by",))
    return tuple(groups)


def _time_between(payload: dict[str, Any]) -> TimeBetweenQueryIR:
    between = choice(payload, "between", BETWEEN, "")
    needed = _TIME_BETWEEN_NEEDS[between]
    allowed = (*needed, "order_field") if between in ("next", "first_two") else needed
    missing = tuple(key for key in needed if not payload.get(key))
    if missing:
        raise QueryIRParseError(f"time_between with between {between!r} needs {', '.join(missing)}", failed_fields=missing)
    extra = tuple(key for key in _TIME_BETWEEN_PARTS if payload.get(key) and key not in allowed)
    if extra:
        raise QueryIRParseError(f"time_between with between {between!r} does not use {', '.join(extra)}", failed_fields=extra)
    return TimeBetweenQueryIR(
        **_common(payload, DEFAULT_LIST_ROWS),
        between=between,
        date_field=ident(payload, "date_field"),
        end_date_field=ident(payload, "end_date_field", required=False),
        entity_field=ident(payload, "entity_field", required=False),
        order_field=ident(payload, "order_field", required=False),
        step_field=ident(payload, "step_field", required=False),
        steps=_values(payload, "steps", 2, 2, "values of step_field, the start first") if between == "steps" else (),
        group_by=_one_group(payload, "time_between"),
        unit=choice(payload, "unit", TIME_UNITS, "day"),
        starting_from=ident(payload, "starting_from", required=False),
        starting_to=ident(payload, "starting_to", required=False),
    )


def _new_vs_returning(payload: dict[str, Any]) -> NewVsReturningQueryIR:
    return NewVsReturningQueryIR(
        **_common(payload, MAX_QUERY_ROWS),
        entity_field=ident(payload, "entity_field"),
        date_field=ident(payload, "date_field"),
        grain=choice(payload, "grain", MOVEMENT_GRAINS, "month"),
        metric=_added_up(payload, "new_vs_returning", _ADDS_UP) if payload.get("metric") else _COUNT_ROWS,
        starting_from=ident(payload, "starting_from", required=False),
        starting_to=ident(payload, "starting_to", required=False),
    )


def _season_pattern(payload: dict[str, Any]) -> SeasonPatternQueryIR:
    return SeasonPatternQueryIR(
        **_common(payload, MAX_QUERY_ROWS),
        date_field=ident(payload, "date_field"),
        cycle=choice(payload, "cycle", tuple(CYCLES), "day_of_week"),
        metric=_added_up(payload, "season_pattern", _ADDS_UP) if payload.get("metric") else _COUNT_ROWS,
    )


def _scenario_change(item: Any) -> ScenarioChange:
    percent = item.get("percent") if isinstance(item, dict) else None
    value = item.get("value") or "" if isinstance(item, dict) else None
    column = item.get("field_id") or "" if isinstance(item, dict) else None
    if (
        not isinstance(item, dict)
        or item.get("driver") not in DRIVERS
        or isinstance(percent, bool)
        or not isinstance(percent, (int, float))
        or not MIN_SCENARIO_PERCENT <= percent <= MAX_SCENARIO_PERCENT
        or not isinstance(value, str)
        or len(value) > MAX_VALUE_CHARS
        or not isinstance(column, str)
        or len(column) > MAX_VALUE_CHARS
        or (column and not value)
    ):
        raise QueryIRParseError(
            f"Each of the changes is an object with driver ({' or '.join(DRIVERS)}), percent from {MIN_SCENARIO_PERCENT} to {MAX_SCENARIO_PERCENT} "
            "and, for one part only, value with field_id, the column that holds it (dimension_field when left out)",
            failed_fields=("changes",),
        )
    return ScenarioChange(str(item["driver"]), float(percent), value, column)


def _what_if(payload: dict[str, Any]) -> WhatIfQueryIR:
    raw = payload.get("changes")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_SCENARIO_CHANGES:
        raise QueryIRParseError(f"'changes' must list 1 to {MAX_SCENARIO_CHANGES} changes to a driver", failed_fields=("changes",))
    changes = tuple(_scenario_change(item) for item in raw)
    dimension = ident(payload, "dimension_field", required=False)
    if len({(c.driver, c.field_id or (dimension if c.value else ""), c.value) for c in changes}) < len(changes):
        raise QueryIRParseError("Two of the changes are about the same driver and value; combine them into one percent", failed_fields=("changes",))
    if any(c.value and not c.field_id for c in changes) and not dimension:
        raise QueryIRParseError("A change for one value needs field_id or dimension_field, the column that holds it", failed_fields=("dimension_field",))
    per = _denominator(payload)
    metric = _added_up(payload, "what_if with per" if per else "what_if", _ADDS_UP if per else (*_ADDS_UP, AggregateFunction.AVG))
    if metric.func == AggregateFunction.COUNT and not metric.metric_id and not per and any(c.driver == "rate" for c in changes):
        raise QueryIRParseError("A plain count has no rate to change: change its volume, or set per to what it is divided by", failed_fields=("changes", "per"))
    return WhatIfQueryIR(**_common(payload, MAX_QUERY_ROWS), metric=metric, per=per, dimension_field=dimension, changes=changes)


def _adjusted_effects(payload: dict[str, Any]) -> AdjustedEffectsQueryIR:
    metric, success, entity = _outcome(payload, "adjusted_effects")
    factors = _values(payload, "factors", MIN_FACTORS, MAX_FACTORS, "columns, each one factor")
    if entity in factors or (metric is not None and metric.field_id in factors):
        raise QueryIRParseError("A factor can't be entity_field or the column that is measured", failed_fields=("factors",))
    return AdjustedEffectsQueryIR(**_common(payload, MAX_QUERY_ROWS), factors=factors, metric=metric, success=success, entity_field=entity)


def _lifetime_value(payload: dict[str, Any]) -> LifetimeValueQueryIR:
    return LifetimeValueQueryIR(
        **_common(payload, MAX_QUERY_ROWS),
        entity_field=ident(payload, "entity_field"),
        date_field=ident(payload, "date_field"),
        metric=_added_up(payload, "lifetime_value", _ADDS_UP),
        grain=choice(payload, "grain", LIFETIME_GRAINS, "month"),
        periods=number_between(payload, "periods", 1, MAX_LIFETIME_PERIODS, DEFAULT_LIFETIME_PERIODS),
        group_by=_one_group(payload, "lifetime_value"),
        starting_from=ident(payload, "starting_from", required=False),
        starting_to=ident(payload, "starting_to", required=False),
    )


SKILL_PARSERS: dict[str, Callable[[dict[str, Any]], SkillQueryIR]] = {
    "compare_groups": _compare_groups,
    "correlation": _correlation,
    "concentration": _concentration,
    "rfm_segments": _rfm_segments,
    "bought_together": _bought_together,
    "time_between": _time_between,
    "new_vs_returning": _new_vs_returning,
    "what_if": _what_if,
    "adjusted_effects": _adjusted_effects,
    "lifetime_value": _lifetime_value,
    "season_pattern": _season_pattern,
}

_TABLE_KEYS = frozenset({"table_id", "lookups", "distinct_rows"})
SKILL_KEYS: dict[str, frozenset[str]] = {
    "compare_groups": _TABLE_KEYS | {"group_field", "groups", "metric", "success", "entity_field", "per"},
    "correlation": _TABLE_KEYS | {"metrics", "date_field", "grain", "entity_field", "max_delay"},
    "concentration": _TABLE_KEYS | {"entity_field", "metric", "top_shares"},
    "rfm_segments": _TABLE_KEYS | {"entity_field", "date_field", "metric", "order_field", "as_of"},
    "bought_together": _TABLE_KEYS | {"basket_field", "item_field", "min_baskets"},
    "time_between": _TABLE_KEYS
    | {
        "between",
        "date_field",
        "end_date_field",
        "entity_field",
        "order_field",
        "step_field",
        "steps",
        "group_by",
        "unit",
        "starting_from",
        "starting_to",
    },
    "new_vs_returning": _TABLE_KEYS | {"entity_field", "date_field", "grain", "metric", "starting_from", "starting_to"},
    "what_if": _TABLE_KEYS | {"metric", "per", "dimension_field", "changes"},
    "adjusted_effects": _TABLE_KEYS | {"factors", "metric", "success", "entity_field"},
    "lifetime_value": _TABLE_KEYS | {"entity_field", "date_field", "grain", "metric", "periods", "group_by", "starting_from", "starting_to"},
    "season_pattern": _TABLE_KEYS | {"date_field", "cycle", "metric"},
}
