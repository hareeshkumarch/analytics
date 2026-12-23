from dataclasses import dataclass, field, fields
from enum import Enum
from typing import Any, Literal, Union

from app.domain.limits import PUBLIC_ERROR_CHARS
from app.domain.periods import TIME_FRAME_KINDS, TIME_FRAME_UNITS, TimeFrame
from app.domain.polarity import POLARITIES

MAX_QUERY_ROWS = 1000
DEFAULT_LIST_ROWS = 100
DEFAULT_BUCKETS = 10
MAX_BUCKETS = 100
MAX_PERIOD_COUNT = 1100
MAX_LOOKUPS = 3


class FilterOperator(str, Enum):
    EQ = "eq"
    NEQ = "neq"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    IS_NULL = "is_null"
    IS_NOT_NULL = "is_not_null"


class AggregateFunction(str, Enum):
    SUM = "sum"
    COUNT = "count"
    AVG = "avg"
    MIN = "min"
    MAX = "max"
    COUNT_DISTINCT = "count_distinct"


@dataclass(frozen=True, slots=True)
class FilterPredicate:
    field_id: str
    op: FilterOperator
    value: str | int | float | bool | list[str | int | float] | tuple[str | int | float, ...] | None = None

    def __post_init__(self) -> None:
        if isinstance(self.value, list):
            object.__setattr__(self, "value", tuple(self.value))


@dataclass(frozen=True, slots=True)
class SortSpec:
    field_id: str
    direction: Literal["asc", "desc"] = "asc"


@dataclass(frozen=True, slots=True)
class AggregateMetricSpec:
    alias: str
    func: AggregateFunction
    field_id: str
    metric_id: str = ""
    polarity: str = ""


@dataclass(frozen=True, slots=True)
class Lookup:
    table_id: str
    on: str
    key: str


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
SERIES_IRS = (TrendQueryIR, ForecastQueryIR, AnomaliesQueryIR)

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


class QueryIRParseError(ValueError):
    def __init__(self, message: str, *, failed_fields: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.failed_fields = tuple(dict.fromkeys(failed_fields))


_MAX_IDENT = 128


def _ident(payload: dict[str, Any], key: str, required: bool = True, *, failed_key: str | None = None) -> str:
    err_key = failed_key or key
    value = payload.get(key, "")
    if not isinstance(value, str):
        raise QueryIRParseError(f"'{key}' must be a string", failed_fields=(err_key,))
    if required and not value:
        raise QueryIRParseError(f"'{key}' is required", failed_fields=(err_key,))
    if len(value) > _MAX_IDENT:
        raise QueryIRParseError(f"'{key}' is too long", failed_fields=(err_key,))
    return value


def _ident_list(payload: dict[str, Any], key: str) -> tuple[str, ...]:
    values = payload.get(key) or []
    if not isinstance(values, list) or not all(isinstance(v, str) and 0 < len(v) <= _MAX_IDENT for v in values):
        raise QueryIRParseError(f"'{key}' must be a list of column names", failed_fields=(key,))
    return tuple(values)


def _limit(payload: dict[str, Any], default: int) -> int:
    value = payload.get("limit", default)
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= MAX_QUERY_ROWS:
        raise QueryIRParseError(f"'limit' must be an integer between 1 and {MAX_QUERY_ROWS}", failed_fields=("limit",))
    return value


def _enum(enum_type: type[Enum], value: Any, key: str, *, failed_key: str | None = None) -> Any:
    try:
        return enum_type(value)
    except ValueError as exc:
        allowed = ", ".join(e.value for e in enum_type)
        raise QueryIRParseError(
            f"'{key}' must be one of: {allowed}",
            failed_fields=(failed_key or key.split(".")[0],),
        ) from exc


def _metric(payload: Any, key: str) -> AggregateMetricSpec:
    if not isinstance(payload, dict):
        raise QueryIRParseError(
            f"'{key}' must be an object with alias and either metric_id or func and field_id",
            failed_fields=(key,),
        )
    if payload.get("metric_id") not in (None, ""):
        if payload.get("func") not in (None, "") or payload.get("field_id") not in (None, ""):
            raise QueryIRParseError(
                f"'{key}' takes either metric_id or func and field_id, not both", failed_fields=(key,)
            )
        metric_id = _ident(payload, "metric_id", failed_key=key)
        alias = metric_id if payload.get("alias") in (None, "") else _ident(payload, "alias", failed_key=key)
        return AggregateMetricSpec(alias=alias, func=AggregateFunction.SUM, field_id="", metric_id=metric_id, polarity=_polarity(payload, key))
    return AggregateMetricSpec(
        alias=_ident(payload, "alias", failed_key=key),
        func=_enum(AggregateFunction, payload.get("func"), f"{key}.func", failed_key=key),
        field_id=_ident(payload, "field_id", failed_key=key),
        polarity=_polarity(payload, key),
    )


def _polarity(payload: dict[str, Any], key: str) -> str:
    value = payload.get("polarity") or ""
    if value and value not in POLARITIES:
        raise QueryIRParseError(f"'{key}.polarity' must be one of: {', '.join(POLARITIES)}", failed_fields=(key,))
    return str(value)


def _filters(payload: dict[str, Any]) -> tuple[FilterPredicate, ...]:
    raw = payload.get("filters") or []
    if not isinstance(raw, list):
        raise QueryIRParseError("'filters' must be a list", failed_fields=("filters",))
    out: list[FilterPredicate] = []
    for item in raw:
        if not isinstance(item, dict):
            raise QueryIRParseError(
                "each filter must be an object with field_id, op and value",
                failed_fields=("filters",),
            )
        value = item.get("value")
        if value is not None and not isinstance(value, (str, int, float, bool, list)):
            raise QueryIRParseError(
                "filter 'value' must be a string, number, boolean or list",
                failed_fields=("filters",),
            )
        out.append(
            FilterPredicate(
                field_id=_ident(item, "field_id", failed_key="filters"),
                op=_enum(FilterOperator, item.get("op"), "filters.op", failed_key="filters"),
                value=value,
            )
        )
    return tuple(out)


def _order_by(payload: dict[str, Any]) -> tuple[SortSpec, ...]:
    raw = payload.get("order_by") or []
    if not isinstance(raw, list):
        raise QueryIRParseError("'order_by' must be a list", failed_fields=("order_by",))
    out: list[SortSpec] = []
    for item in raw:
        if not isinstance(item, dict):
            raise QueryIRParseError(
                "each order_by entry must be an object with field_id and direction",
                failed_fields=("order_by",),
            )
        direction = item.get("direction", "asc")
        if direction not in ("asc", "desc"):
            raise QueryIRParseError(
                "order_by 'direction' must be 'asc' or 'desc'",
                failed_fields=("order_by",),
            )
        out.append(SortSpec(field_id=_ident(item, "field_id", failed_key="order_by"), direction=direction))
    return tuple(out)


def _purpose(payload: dict[str, Any]) -> str:
    value = payload.get("purpose", "")
    return value[:PUBLIC_ERROR_CHARS] if isinstance(value, str) else ""


def _period(payload: dict[str, Any]) -> TimeFrame | None:
    raw = payload.get("period")
    if raw in (None, {}):
        return None
    if not isinstance(raw, dict) or raw.get("kind") not in TIME_FRAME_KINDS:
        raise QueryIRParseError(f"'period' must be an object whose kind is one of: {', '.join(TIME_FRAME_KINDS)}", failed_fields=("period",))
    unit, count = raw.get("unit") or "", raw.get("count") or 0
    if unit and unit not in TIME_FRAME_UNITS:
        raise QueryIRParseError(f"'period.unit' must be one of: {', '.join(TIME_FRAME_UNITS)}", failed_fields=("period",))
    if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= MAX_PERIOD_COUNT:
        raise QueryIRParseError(f"'period.count' must be a whole number from 1 to {MAX_PERIOD_COUNT}", failed_fields=("period",))
    column = raw.get("column") or ""
    if not isinstance(column, str) or len(column) > _MAX_IDENT:
        raise QueryIRParseError("'period.column' must be a column name", failed_fields=("period",))
    return TimeFrame(raw["kind"], unit, count, column)


def _distinct_rows(payload: dict[str, Any]) -> bool:
    raw = payload.get("distinct_rows", False)
    if not isinstance(raw, bool):
        raise QueryIRParseError("'distinct_rows' must be true or false", failed_fields=("distinct_rows",))
    return raw


def _lookups(payload: dict[str, Any]) -> tuple[Lookup, ...]:
    raw = payload.get("lookups") or []
    if not isinstance(raw, list) or len(raw) > MAX_LOOKUPS:
        raise QueryIRParseError(f"'lookups' must be a list of at most {MAX_LOOKUPS} tables", failed_fields=("lookups",))
    found = []
    for item in raw:
        if not isinstance(item, dict):
            raise QueryIRParseError("Each lookup is an object with table_id, on and key", failed_fields=("lookups",))
        found.append(Lookup(_ident(item, "table_id", failed_key="lookups"), _ident(item, "on", failed_key="lookups"), _ident(item, "key", failed_key="lookups")))
    if len({lookup.table_id for lookup in found}) < len(found):
        raise QueryIRParseError("Each table can be looked up once per query", failed_fields=("lookups",))
    return tuple(found)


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
    "trend": frozenset({"table_id", "date_field", "metric", "grain", "window", "lookups", "distinct_rows"}),
    "forecast": frozenset({"table_id", "date_field", "metric", "grain", "horizon", "lookups", "distinct_rows"}),
    "anomalies": frozenset({"table_id", "date_field", "metric", "grain", "lookups", "distinct_rows"}),
    "percentiles": frozenset({"table_id", "field_id", "percentiles", "group_by", "lookups", "distinct_rows"}),
    "outliers": frozenset({"table_id", "field_id", "group_by", "lookups", "distinct_rows"}),
    "cohort_retention": frozenset(
        {"table_id", "entity_field", "date_field", "grain", "periods", "cohorts_from", "cohorts_to", "lookups", "distinct_rows"}
    ),
    "funnel": frozenset({"table_id", "entity_field", "step_field", "steps", "date_field", "within_days", "lookups", "distinct_rows"}),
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
    if operation == "aggregate":
        metrics_raw = payload.get("metrics") or []
        if not isinstance(metrics_raw, list) or not metrics_raw:
            raise QueryIRParseError("'metrics' must be a non-empty list", failed_fields=("metrics",))
        return AggregateQueryIR(
            table_id=_ident(payload, "table_id"),
            metrics=tuple(_metric(m, "metrics") for m in metrics_raw),
            group_by=_ident_list(payload, "group_by"),
            filters=_filters(payload),
            order_by=_order_by(payload),
            limit=_limit(payload, MAX_QUERY_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    if operation == "detail":
        return DetailQueryIR(
            table_id=_ident(payload, "table_id"),
            select_fields=_ident_list(payload, "select_fields"),
            filters=_filters(payload),
            order_by=_order_by(payload),
            limit=_limit(payload, DEFAULT_LIST_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    if operation == "compare_periods":
        return ComparePeriodsQueryIR(
            table_id=_ident(payload, "table_id"),
            date_field=_ident(payload, "date_field"),
            metric=_metric(payload.get("metric"), "metric"),
            current_start=_ident(payload, "current_start"),
            current_end=_ident(payload, "current_end"),
            previous_start=_ident(payload, "previous_start"),
            previous_end=_ident(payload, "previous_end"),
            group_by=_ident_list(payload, "group_by"),
            filters=_filters(payload),
            limit=_limit(payload, MAX_QUERY_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    if operation == "contribution_breakdown":
        return ContributionBreakdownQueryIR(
            table_id=_ident(payload, "table_id"),
            metric=_metric(payload.get("metric"), "metric"),
            dimension_field=_ident(payload, "dimension_field"),
            filters=_filters(payload),
            limit=_limit(payload, DEFAULT_LIST_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    if operation == "distribution":
        buckets = payload.get("buckets", DEFAULT_BUCKETS)
        if not isinstance(buckets, int) or isinstance(buckets, bool) or not 1 <= buckets <= MAX_BUCKETS:
            raise QueryIRParseError(f"'buckets' must be an integer between 1 and {MAX_BUCKETS}", failed_fields=("buckets",))
        return DistributionQueryIR(
            table_id=_ident(payload, "table_id"),
            field_id=_ident(payload, "field_id"),
            buckets=buckets,
            filters=_filters(payload),
            limit=_limit(payload, DEFAULT_LIST_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    if operation == "reconciliation_lookup":
        return ReconciliationLookupQueryIR(
            left_table_id=_ident(payload, "left_table_id"),
            right_table_id=_ident(payload, "right_table_id"),
            left_key=_ident(payload, "left_key"),
            right_key=_ident(payload, "right_key"),
            left_amount_field=_ident(payload, "left_amount_field"),
            right_amount_field=_ident(payload, "right_amount_field"),
            filters=_filters(payload),
            limit=_limit(payload, MAX_QUERY_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
        )
    if operation in ("forecast", "anomalies"):
        grain = payload.get("grain") or ("month" if operation == "forecast" else "day")
        if grain not in TREND_GRAINS:
            raise QueryIRParseError(f"'grain' must be one of: {', '.join(TREND_GRAINS)}", failed_fields=("grain",))
        series: dict[str, Any] = {
            "table_id": _ident(payload, "table_id"),
            "date_field": _ident(payload, "date_field"),
            "metric": _metric(payload.get("metric"), "metric"),
            "grain": grain,
            "filters": _filters(payload),
            "limit": _limit(payload, MAX_QUERY_ROWS),
            "purpose": _purpose(payload),
            "period": _period(payload),
            "lookups": _lookups(payload),
            "distinct_rows": _distinct_rows(payload),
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
        return TrendQueryIR(
            table_id=_ident(payload, "table_id"),
            date_field=_ident(payload, "date_field"),
            metric=_metric(payload.get("metric"), "metric"),
            grain=grain,
            window=window,
            filters=_filters(payload),
            limit=_limit(payload, MAX_QUERY_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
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
            table_id=_ident(payload, "table_id"),
            field_id=_ident(payload, "field_id"),
            percentiles=tuple(dict.fromkeys(round(float(p), 4) for p in raw)),
            group_by=_ident_list(payload, "group_by"),
            filters=_filters(payload),
            limit=_limit(payload, DEFAULT_LIST_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    if operation == "outliers":
        return OutliersQueryIR(
            table_id=_ident(payload, "table_id"),
            field_id=_ident(payload, "field_id"),
            group_by=_ident_list(payload, "group_by"),
            filters=_filters(payload),
            limit=_limit(payload, DEFAULT_LIST_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    if operation == "cohort_retention":
        grain = payload.get("grain") or "month"
        if grain not in COHORT_GRAINS:
            raise QueryIRParseError(f"'grain' must be one of: {', '.join(COHORT_GRAINS)}", failed_fields=("grain",))
        periods = payload.get("periods", 6)
        if not isinstance(periods, int) or isinstance(periods, bool) or not 1 <= periods <= MAX_COHORT_PERIODS:
            raise QueryIRParseError(f"'periods' must be an integer between 1 and {MAX_COHORT_PERIODS}", failed_fields=("periods",))
        return CohortRetentionQueryIR(
            table_id=_ident(payload, "table_id"),
            entity_field=_ident(payload, "entity_field"),
            date_field=_ident(payload, "date_field"),
            grain=grain,
            periods=periods,
            cohorts_from=_ident(payload, "cohorts_from", required=False),
            cohorts_to=_ident(payload, "cohorts_to", required=False),
            filters=_filters(payload),
            limit=_limit(payload, MAX_QUERY_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    if operation == "funnel":
        return FunnelQueryIR(
            table_id=_ident(payload, "table_id"),
            entity_field=_ident(payload, "entity_field"),
            step_field=_ident(payload, "step_field"),
            steps=_funnel_steps(payload),
            date_field=_ident(payload, "date_field"),
            within_days=_within_days(payload),
            filters=_filters(payload),
            limit=_limit(payload, MAX_QUERY_ROWS),
            purpose=_purpose(payload),
            period=_period(payload),
            lookups=_lookups(payload),
            distinct_rows=_distinct_rows(payload),
        )
    raise QueryIRParseError(
        "'operation' must be one of: aggregate, detail, compare_periods, contribution_breakdown, "
        "distribution, reconciliation_lookup, trend, percentiles, outliers, forecast, anomalies, cohort_retention, funnel",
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
    if isinstance(value, TimeFrame):
        return {"kind": value.kind, "unit": value.unit, "count": value.count, **({"column": value.column} if value.column else {})}
    if isinstance(value, tuple):
        return [_json_value(v) for v in value]
    return value


def query_ir_to_dict(ir: QueryIR) -> dict[str, Any]:
    return {f.name: _json_value(getattr(ir, f.name)) for f in fields(ir) if f.name != "distinct_rows" or getattr(ir, f.name)}
