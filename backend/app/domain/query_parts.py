from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal

from app.domain.limits import PUBLIC_ERROR_CHARS
from app.domain.periods import TIME_FRAME_KINDS, TIME_FRAME_UNITS, TimeFrame
from app.domain.polarity import POLARITIES

MAX_QUERY_ROWS = 1000
DEFAULT_LIST_ROWS = 100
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


class QueryIRParseError(ValueError):
    def __init__(self, message: str, *, failed_fields: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.failed_fields = tuple(dict.fromkeys(failed_fields))


_MAX_IDENT = 128


def ident(payload: dict[str, Any], key: str, required: bool = True, *, failed_key: str | None = None) -> str:
    err_key = failed_key or key
    value = payload.get(key, "")
    if not isinstance(value, str):
        raise QueryIRParseError(f"'{key}' must be a string", failed_fields=(err_key,))
    if required and not value:
        raise QueryIRParseError(f"'{key}' is required", failed_fields=(err_key,))
    if len(value) > _MAX_IDENT:
        raise QueryIRParseError(f"'{key}' is too long", failed_fields=(err_key,))
    return value


def ident_list(payload: dict[str, Any], key: str) -> tuple[str, ...]:
    values = payload.get(key) or []
    if not isinstance(values, list) or not all(isinstance(v, str) and 0 < len(v) <= _MAX_IDENT for v in values):
        raise QueryIRParseError(f"'{key}' must be a list of column names", failed_fields=(key,))
    return tuple(values)


def row_limit(payload: dict[str, Any], default: int) -> int:
    value = payload.get("limit", default)
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= MAX_QUERY_ROWS:
        raise QueryIRParseError(f"'limit' must be an integer between 1 and {MAX_QUERY_ROWS}", failed_fields=("limit",))
    return value


def choice(payload: dict[str, Any], key: str, allowed: tuple[str, ...], default: str) -> str:
    value = payload.get(key) or default
    if value not in allowed:
        raise QueryIRParseError(f"'{key}' must be one of: {', '.join(allowed)}", failed_fields=(key,))
    return str(value)


def number_between(payload: dict[str, Any], key: str, lowest: int, highest: int, default: int) -> int:
    value = payload.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or not lowest <= value <= highest:
        raise QueryIRParseError(f"'{key}' must be an integer between {lowest} and {highest}", failed_fields=(key,))
    return value


def enum_value(enum_type: type[Enum], value: Any, key: str, *, failed_key: str | None = None) -> Any:
    try:
        return enum_type(value)
    except ValueError as exc:
        allowed = ", ".join(e.value for e in enum_type)
        raise QueryIRParseError(
            f"'{key}' must be one of: {allowed}",
            failed_fields=(failed_key or key.split(".")[0],),
        ) from exc


def metric_spec(payload: Any, key: str) -> AggregateMetricSpec:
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
        metric_id = ident(payload, "metric_id", failed_key=key)
        alias = metric_id if payload.get("alias") in (None, "") else ident(payload, "alias", failed_key=key)
        return AggregateMetricSpec(alias=alias, func=AggregateFunction.SUM, field_id="", metric_id=metric_id, polarity=_polarity(payload, key))
    return AggregateMetricSpec(
        alias=ident(payload, "alias", failed_key=key),
        func=enum_value(AggregateFunction, payload.get("func"), f"{key}.func", failed_key=key),
        field_id=ident(payload, "field_id", failed_key=key),
        polarity=_polarity(payload, key),
    )


def _polarity(payload: dict[str, Any], key: str) -> str:
    value = payload.get("polarity") or ""
    if value and value not in POLARITIES:
        raise QueryIRParseError(f"'{key}.polarity' must be one of: {', '.join(POLARITIES)}", failed_fields=(key,))
    return str(value)


def filter_list(payload: dict[str, Any], key: str = "filters") -> tuple[FilterPredicate, ...]:
    raw = payload.get(key) or []
    if not isinstance(raw, list):
        raise QueryIRParseError(f"'{key}' must be a list", failed_fields=(key,))
    out: list[FilterPredicate] = []
    for item in raw:
        if not isinstance(item, dict):
            raise QueryIRParseError(
                "each filter must be an object with field_id, op and value",
                failed_fields=(key,),
            )
        value = item.get("value")
        if value is not None and not isinstance(value, (str, int, float, bool, list)):
            raise QueryIRParseError(
                "filter 'value' must be a string, number, boolean or list",
                failed_fields=(key,),
            )
        out.append(
            FilterPredicate(
                field_id=ident(item, "field_id", failed_key=key),
                op=enum_value(FilterOperator, item.get("op"), f"{key}.op", failed_key=key),
                value=value,
            )
        )
    return tuple(out)


def order_list(payload: dict[str, Any]) -> tuple[SortSpec, ...]:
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
        out.append(SortSpec(field_id=ident(item, "field_id", failed_key="order_by"), direction=direction))
    return tuple(out)


def purpose_text(payload: dict[str, Any]) -> str:
    value = payload.get("purpose", "")
    return value[:PUBLIC_ERROR_CHARS] if isinstance(value, str) else ""


def time_frame(payload: dict[str, Any]) -> TimeFrame | None:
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


def distinct_flag(payload: dict[str, Any]) -> bool:
    raw = payload.get("distinct_rows", False)
    if not isinstance(raw, bool):
        raise QueryIRParseError("'distinct_rows' must be true or false", failed_fields=("distinct_rows",))
    return raw


def lookup_list(payload: dict[str, Any]) -> tuple[Lookup, ...]:
    raw = payload.get("lookups") or []
    if not isinstance(raw, list) or len(raw) > MAX_LOOKUPS:
        raise QueryIRParseError(f"'lookups' must be a list of at most {MAX_LOOKUPS} tables", failed_fields=("lookups",))
    found = []
    for item in raw:
        if not isinstance(item, dict):
            raise QueryIRParseError("Each lookup is an object with table_id, on and key", failed_fields=("lookups",))
        found.append(Lookup(ident(item, "table_id", failed_key="lookups"), ident(item, "on", failed_key="lookups"), ident(item, "key", failed_key="lookups")))
    if len({lookup.table_id for lookup in found}) < len(found):
        raise QueryIRParseError("Each table can be looked up once per query", failed_fields=("lookups",))
    return tuple(found)
