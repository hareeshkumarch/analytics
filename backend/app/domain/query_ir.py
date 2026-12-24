from dataclasses import dataclass, field, fields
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
    SortSpec,
    distinct_flag,
    filter_list,
    ident,
    ident_list,
    lookup_list,
    metric_spec,
    order_list,
    purpose_text,
    row_limit,
    time_frame,
)
from app.domain.skill_ir import SKILL_KEYS, SKILL_PARSERS, NewVsReturningQueryIR, ScenarioChange, SkillQueryIR

DEFAULT_BUCKETS = 10
MAX_BUCKETS = 100


@dataclass(frozen=True, slots=True)
class AggregateQueryIR:
    operation: Literal["aggregate"] = "aggregate"
    table_id: str = ""
    metrics: tuple[AggregateMetricSpec, ...] = ()
    group_by: tuple[str, ...] = ()
    filters: tuple[FilterPredicate, ...] = ()
    order_by: tuple[SortSpec, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class DetailQueryIR:
    operation: Literal["detail"] = "detail"
    table_id: str = ""
    select_fields: tuple[str, ...] = ()
    filters: tuple[FilterPredicate, ...] = ()
    order_by: tuple[SortSpec, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class ComparePeriodsQueryIR:
    operation: Literal["compare_periods"] = "compare_periods"
    table_id: str = ""
    date_field: str = ""
    metric: AggregateMetricSpec = field(
        default_factory=lambda: AggregateMetricSpec("value", AggregateFunction.SUM, "")
    )
    current_start: str = ""
    current_end: str = ""
    previous_start: str = ""
    previous_end: str = ""
    group_by: tuple[str, ...] = ()
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class ContributionBreakdownQueryIR:
    operation: Literal["contribution_breakdown"] = "contribution_breakdown"
    table_id: str = ""
    metric: AggregateMetricSpec = field(
        default_factory=lambda: AggregateMetricSpec("value", AggregateFunction.SUM, "")
    )
    dimension_field: str = ""
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = DEFAULT_LIST_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class DistributionQueryIR:
    operation: Literal["distribution"] = "distribution"
    table_id: str = ""
    field_id: str = ""
    buckets: int = DEFAULT_BUCKETS
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = DEFAULT_LIST_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class ReconciliationLookupQueryIR:
    operation: Literal["reconciliation_lookup"] = "reconciliation_lookup"
    left_table_id: str = ""
    right_table_id: str = ""
    left_key: str = ""
    right_key: str = ""
    left_amount_field: str = ""
    right_amount_field: str = ""
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None


TREND_GRAINS = ("day", "week", "month", "quarter", "year")
MAX_TREND_WINDOW = 24
MAX_FORECAST_HORIZON = 24
MAX_PERCENTILES = 5
DEFAULT_PERCENTILES = (0.25, 0.5, 0.75, 0.9)


@dataclass(frozen=True, slots=True)
class TrendQueryIR:

    operation: Literal["trend"] = "trend"
    table_id: str = ""
    date_field: str = ""
    metric: AggregateMetricSpec = field(
        default_factory=lambda: AggregateMetricSpec("value", AggregateFunction.SUM, "")
    )
    grain: str = "month"
    window: int = 3
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False
    compare_year: bool = False
    starting_from: str = ""


@dataclass(frozen=True, slots=True)
class PercentilesQueryIR:

    operation: Literal["percentiles"] = "percentiles"
    table_id: str = ""
    field_id: str = ""
    percentiles: tuple[float, ...] = DEFAULT_PERCENTILES
    group_by: tuple[str, ...] = ()
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = DEFAULT_LIST_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class OutliersQueryIR:

    operation: Literal["outliers"] = "outliers"
    table_id: str = ""
    field_id: str = ""
    group_by: tuple[str, ...] = ()
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = DEFAULT_LIST_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class ForecastQueryIR:
    operation: Literal["forecast"] = "forecast"
    table_id: str = ""
    date_field: str = ""
    metric: AggregateMetricSpec = field(default_factory=lambda: AggregateMetricSpec("value", AggregateFunction.SUM, ""))
    grain: str = "month"
    horizon: int = 3
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


@dataclass(frozen=True, slots=True)
class AnomaliesQueryIR:
    operation: Literal["anomalies"] = "anomalies"
    table_id: str = ""
    date_field: str = ""
    metric: AggregateMetricSpec = field(default_factory=lambda: AggregateMetricSpec("value", AggregateFunction.SUM, ""))
    grain: str = "day"
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


COHORT_GRAINS = ("day", "week", "month", "quarter")
MAX_COHORT_PERIODS = 24


@dataclass(frozen=True, slots=True)
class CohortRetentionQueryIR:
    operation: Literal["cohort_retention"] = "cohort_retention"
    table_id: str = ""
    entity_field: str = ""
    date_field: str = ""
    grain: str = "month"
    periods: int = 6
    cohorts_from: str = ""
    cohorts_to: str = ""
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


MAX_FUNNEL_STEPS = 8
MAX_FUNNEL_WINDOW_DAYS = 366
MAX_STEP_CHARS = 200


@dataclass(frozen=True, slots=True)
class FunnelQueryIR:
    operation: Literal["funnel"] = "funnel"
    table_id: str = ""
    entity_field: str = ""
    step_field: str = ""
    steps: tuple[str, ...] = ()
    date_field: str = ""
    within_days: int = 0
    filters: tuple[FilterPredicate, ...] = ()
    limit: int = MAX_QUERY_ROWS
    purpose: str = ""
    period: TimeFrame | None = None
    lookups: tuple[Lookup, ...] = ()
    distinct_rows: bool = False


SeriesQueryIR = Union[ForecastQueryIR, AnomaliesQueryIR]
SERIES_IRS = (TrendQueryIR, ForecastQueryIR, AnomaliesQueryIR, NewVsReturningQueryIR)

QueryIR = Union[
    AggregateQueryIR,
    DetailQueryIR,
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    DistributionQueryIR,
    ReconciliationLookupQueryIR,
    TrendQueryIR,
    PercentilesQueryIR,
    OutliersQueryIR,
    ForecastQueryIR,
    AnomaliesQueryIR,
    CohortRetentionQueryIR,
    FunnelQueryIR,
    SkillQueryIR,
]


def series_trend(ir: SeriesQueryIR) -> TrendQueryIR:
    return TrendQueryIR(
        table_id=ir.table_id,
        date_field=ir.date_field,
        metric=ir.metric,
        grain=ir.grain,
        window=1,
        filters=ir.filters,
        limit=ir.limit,
        purpose=ir.purpose,
        period=ir.period,
        lookups=ir.lookups,
        distinct_rows=ir.distinct_rows,
    )


def _funnel_steps(payload: dict[str, Any]) -> tuple[str, ...]:
    steps = payload.get("steps")
    if (
        not isinstance(steps, list)
        or not 2 <= len(steps) <= MAX_FUNNEL_STEPS
        or any(not isinstance(step, str) or not step.strip() or len(step) > MAX_STEP_CHARS for step in steps)
    ):
        raise QueryIRParseError(f"'steps' must list 2 to {MAX_FUNNEL_STEPS} values of step_field, in the order they happen", failed_fields=("steps",))
    if len(set(steps)) < len(steps):
        raise QueryIRParseError("Each value in 'steps' can appear once", failed_fields=("steps",))
    return tuple(steps)


def _within_days(payload: dict[str, Any]) -> int:
    days = payload.get("within_days") or 0
    if not isinstance(days, int) or isinstance(days, bool) or not 0 <= days <= MAX_FUNNEL_WINDOW_DAYS:
        raise QueryIRParseError(f"'within_days' must be an integer between 0 and {MAX_FUNNEL_WINDOW_DAYS}", failed_fields=("within_days",))
    return days


_COMMON_KEYS = frozenset({"operation", "purpose", "filters", "limit", "period"})
SUPPORTED_KEYS: dict[str, frozenset[str]] = {
    "aggregate": frozenset({"table_id", "metrics", "group_by", "order_by", "lookups", "distinct_rows"}),
    "detail": frozenset({"table_id", "select_fields", "order_by", "lookups", "distinct_rows"}),
    "compare_periods": frozenset(
        {"table_id", "date_field", "metric", "current_start", "current_end", "previous_start", "previous_end", "group_by", "lookups", "distinct_rows"}
    ),
    "contribution_breakdown": frozenset({"table_id", "metric", "dimension_field", "lookups", "distinct_rows"}),
    "distribution": frozenset({"table_id", "field_id", "buckets", "lookups", "distinct_rows"}),
    "reconciliation_lookup": frozenset(
        {"left_table_id", "right_table_id", "left_key", "right_key", "left_amount_field", "right_amount_field"}
    ),
    "trend": frozenset({"table_id", "date_field", "metric", "grain", "window", "compare_year", "starting_from", "lookups", "distinct_rows"}),
    "forecast": frozenset({"table_id", "date_field", "metric", "grain", "horizon", "lookups", "distinct_rows"}),
    "anomalies": frozenset({"table_id", "date_field", "metric", "grain", "lookups", "distinct_rows"}),
    "percentiles": frozenset({"table_id", "field_id", "percentiles", "group_by", "lookups", "distinct_rows"}),
    "outliers": frozenset({"table_id", "field_id", "group_by", "lookups", "distinct_rows"}),
    "cohort_retention": frozenset(
        {"table_id", "entity_field", "date_field", "grain", "periods", "cohorts_from", "cohorts_to", "lookups", "distinct_rows"}
    ),
    "funnel": frozenset({"table_id", "entity_field", "step_field", "steps", "date_field", "within_days", "lookups", "distinct_rows"}),
    **SKILL_KEYS,
}


def _reject_unsupported(payload: dict[str, Any], operation: str) -> None:
    supported = SUPPORTED_KEYS[operation] | _COMMON_KEYS
    extra = sorted(key for key, value in payload.items() if key not in supported and value not in (None, "", [], {}))
    if extra:
        raise QueryIRParseError(
            f"{operation} does not support {', '.join(repr(k) for k in extra)}. "
            f"It accepts: {', '.join(sorted(SUPPORTED_KEYS[operation] | {'filters', 'limit', 'period'}))}",
            failed_fields=tuple(extra),
        )


def parse_query_ir(payload: dict[str, Any]) -> QueryIR:
    if not isinstance(payload, dict):
        raise QueryIRParseError("query must be a JSON object")
    operation = payload.get("operation")
    if isinstance(operation, str) and operation in SUPPORTED_KEYS:
        _reject_unsupported(payload, operation)
    if isinstance(operation, str) and operation in SKILL_PARSERS:
        return SKILL_PARSERS[operation](payload)
    if operation == "aggregate":
        metrics_raw = payload.get("metrics") or []
        if not isinstance(metrics_raw, list) or not metrics_raw:
            raise QueryIRParseError("'metrics' must be a non-empty list", failed_fields=("metrics",))
        return AggregateQueryIR(
            table_id=ident(payload, "table_id"),
            metrics=tuple(metric_spec(m, "metrics") for m in metrics_raw),
            group_by=ident_list(payload, "group_by"),
            filters=filter_list(payload),
            order_by=order_list(payload),
            limit=row_limit(payload, MAX_QUERY_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "detail":
        return DetailQueryIR(
            table_id=ident(payload, "table_id"),
            select_fields=ident_list(payload, "select_fields"),
            filters=filter_list(payload),
            order_by=order_list(payload),
            limit=row_limit(payload, DEFAULT_LIST_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "compare_periods":
        return ComparePeriodsQueryIR(
            table_id=ident(payload, "table_id"),
            date_field=ident(payload, "date_field"),
            metric=metric_spec(payload.get("metric"), "metric"),
            current_start=ident(payload, "current_start"),
            current_end=ident(payload, "current_end"),
            previous_start=ident(payload, "previous_start"),
            previous_end=ident(payload, "previous_end"),
            group_by=ident_list(payload, "group_by"),
            filters=filter_list(payload),
            limit=row_limit(payload, MAX_QUERY_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "contribution_breakdown":
        return ContributionBreakdownQueryIR(
            table_id=ident(payload, "table_id"),
            metric=metric_spec(payload.get("metric"), "metric"),
            dimension_field=ident(payload, "dimension_field"),
            filters=filter_list(payload),
            limit=row_limit(payload, DEFAULT_LIST_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "distribution":
        buckets = payload.get("buckets", DEFAULT_BUCKETS)
        if not isinstance(buckets, int) or isinstance(buckets, bool) or not 1 <= buckets <= MAX_BUCKETS:
            raise QueryIRParseError(f"'buckets' must be an integer between 1 and {MAX_BUCKETS}", failed_fields=("buckets",))
        return DistributionQueryIR(
            table_id=ident(payload, "table_id"),
            field_id=ident(payload, "field_id"),
            buckets=buckets,
            filters=filter_list(payload),
            limit=row_limit(payload, DEFAULT_LIST_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "reconciliation_lookup":
        return ReconciliationLookupQueryIR(
            left_table_id=ident(payload, "left_table_id"),
            right_table_id=ident(payload, "right_table_id"),
            left_key=ident(payload, "left_key"),
            right_key=ident(payload, "right_key"),
            left_amount_field=ident(payload, "left_amount_field"),
            right_amount_field=ident(payload, "right_amount_field"),
            filters=filter_list(payload),
            limit=row_limit(payload, MAX_QUERY_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
        )
    if operation in ("forecast", "anomalies"):
        grain = payload.get("grain") or ("month" if operation == "forecast" else "day")
        if grain not in TREND_GRAINS:
            raise QueryIRParseError(f"'grain' must be one of: {', '.join(TREND_GRAINS)}", failed_fields=("grain",))
        series: dict[str, Any] = {
            "table_id": ident(payload, "table_id"),
            "date_field": ident(payload, "date_field"),
            "metric": metric_spec(payload.get("metric"), "metric"),
            "grain": grain,
            "filters": filter_list(payload),
            "limit": row_limit(payload, MAX_QUERY_ROWS),
            "purpose": purpose_text(payload),
            "period": time_frame(payload),
            "lookups": lookup_list(payload),
            "distinct_rows": distinct_flag(payload),
        }
        if operation == "anomalies":
            return AnomaliesQueryIR(**series)
        horizon = payload.get("horizon", 3)
        if not isinstance(horizon, int) or isinstance(horizon, bool) or not 1 <= horizon <= MAX_FORECAST_HORIZON:
            raise QueryIRParseError(f"'horizon' must be an integer between 1 and {MAX_FORECAST_HORIZON}", failed_fields=("horizon",))
        return ForecastQueryIR(horizon=horizon, **series)
    if operation == "trend":
        grain = payload.get("grain") or "month"
        if grain not in TREND_GRAINS:
            raise QueryIRParseError(f"'grain' must be one of: {', '.join(TREND_GRAINS)}", failed_fields=("grain",))
        window = payload.get("window", 3)
        if not isinstance(window, int) or isinstance(window, bool) or not 1 <= window <= MAX_TREND_WINDOW:
            raise QueryIRParseError(f"'window' must be an integer between 1 and {MAX_TREND_WINDOW}", failed_fields=("window",))
        compare_year = payload.get("compare_year", False)
        if not isinstance(compare_year, bool):
            raise QueryIRParseError("'compare_year' must be true or false", failed_fields=("compare_year",))
        starting_from = ident(payload, "starting_from", required=False)
        if starting_from and not compare_year:
            raise QueryIRParseError("'starting_from' goes with compare_year; otherwise filter the dates", failed_fields=("starting_from",))
        return TrendQueryIR(
            compare_year=compare_year,
            starting_from=starting_from,
            table_id=ident(payload, "table_id"),
            date_field=ident(payload, "date_field"),
            metric=metric_spec(payload.get("metric"), "metric"),
            grain=grain,
            window=window,
            filters=filter_list(payload),
            limit=row_limit(payload, MAX_QUERY_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "percentiles":
        raw = payload.get("percentiles") or list(DEFAULT_PERCENTILES)
        valid = isinstance(raw, list) and 1 <= len(raw) <= MAX_PERCENTILES and all(
            isinstance(p, (int, float)) and not isinstance(p, bool) and 0 < p < 1 for p in raw
        )
        if not valid:
            raise QueryIRParseError(
                f"'percentiles' must be 1 to {MAX_PERCENTILES} numbers between 0 and 1, such as [0.5, 0.9]",
                failed_fields=("percentiles",),
            )
        return PercentilesQueryIR(
            table_id=ident(payload, "table_id"),
            field_id=ident(payload, "field_id"),
            percentiles=tuple(dict.fromkeys(round(float(p), 4) for p in raw)),
            group_by=ident_list(payload, "group_by"),
            filters=filter_list(payload),
            limit=row_limit(payload, DEFAULT_LIST_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "outliers":
        return OutliersQueryIR(
            table_id=ident(payload, "table_id"),
            field_id=ident(payload, "field_id"),
            group_by=ident_list(payload, "group_by"),
            filters=filter_list(payload),
            limit=row_limit(payload, DEFAULT_LIST_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "cohort_retention":
        grain = payload.get("grain") or "month"
        if grain not in COHORT_GRAINS:
            raise QueryIRParseError(f"'grain' must be one of: {', '.join(COHORT_GRAINS)}", failed_fields=("grain",))
        periods = payload.get("periods", 6)
        if not isinstance(periods, int) or isinstance(periods, bool) or not 1 <= periods <= MAX_COHORT_PERIODS:
            raise QueryIRParseError(f"'periods' must be an integer between 1 and {MAX_COHORT_PERIODS}", failed_fields=("periods",))
        return CohortRetentionQueryIR(
            table_id=ident(payload, "table_id"),
            entity_field=ident(payload, "entity_field"),
            date_field=ident(payload, "date_field"),
            grain=grain,
            periods=periods,
            cohorts_from=ident(payload, "cohorts_from", required=False),
            cohorts_to=ident(payload, "cohorts_to", required=False),
            filters=filter_list(payload),
            limit=row_limit(payload, MAX_QUERY_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    if operation == "funnel":
        return FunnelQueryIR(
            table_id=ident(payload, "table_id"),
            entity_field=ident(payload, "entity_field"),
            step_field=ident(payload, "step_field"),
            steps=_funnel_steps(payload),
            date_field=ident(payload, "date_field"),
            within_days=_within_days(payload),
            filters=filter_list(payload),
            limit=row_limit(payload, MAX_QUERY_ROWS),
            purpose=purpose_text(payload),
            period=time_frame(payload),
            lookups=lookup_list(payload),
            distinct_rows=distinct_flag(payload),
        )
    raise QueryIRParseError(
        f"'operation' must be one of: {', '.join(SUPPORTED_KEYS)}",
        failed_fields=("operation",),
    )


def _json_value(value: Any) -> Any:
    if isinstance(value, AggregateMetricSpec):
        named = {"metric_id": value.metric_id} if value.metric_id else {"func": value.func.value, "field_id": value.field_id}
        return {"alias": value.alias, **named, **({"polarity": value.polarity} if value.polarity else {})}
    if isinstance(value, FilterPredicate):
        return {"field_id": value.field_id, "op": value.op.value, "value": _json_value(value.value)}
    if isinstance(value, SortSpec):
        return {"field_id": value.field_id, "direction": value.direction}
    if isinstance(value, Lookup):
        return {"table_id": value.table_id, "on": value.on, "key": value.key}
    if isinstance(value, ScenarioChange):
        return {"driver": value.driver, "percent": value.percent, **({"value": value.value} if value.value else {})}
    if isinstance(value, TimeFrame):
        return {"kind": value.kind, "unit": value.unit, "count": value.count, **({"column": value.column} if value.column else {})}
    if isinstance(value, tuple):
        return [_json_value(v) for v in value]
    return value


_WRITTEN_WHEN_SET = frozenset({"distinct_rows", "compare_year", "starting_from", "max_delay"})


def query_ir_to_dict(ir: QueryIR) -> dict[str, Any]:
    return {f.name: _json_value(getattr(ir, f.name)) for f in fields(ir) if f.name not in _WRITTEN_WHEN_SET or getattr(ir, f.name)}
