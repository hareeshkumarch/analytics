from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from app.adapters.query.sql_text import GUARD_START, as_timestamp, parse_bound, sql_text
from app.domain.column_types import column_kind
from app.domain.errors import QueryValidationError
from app.domain.query_parts import AggregateFunction, AggregateMetricSpec, FilterOperator, FilterPredicate
from app.domain.skill_ir import LifetimeValueQueryIR, NewVsReturningQueryIR, TimeBetweenQueryIR

DATE_BOUNDS = frozenset({FilterOperator.GT, FilterOperator.GTE, FilterOperator.LT, FilterOperator.LTE, FilterOperator.EQ, FilterOperator.IN})
ADDS_UP = (AggregateFunction.SUM, AggregateFunction.COUNT)


@dataclass(frozen=True, slots=True)
class SkillScope:
    source: str
    params: list[Any]
    field: Callable[[str], str]
    arrow_type: Callable[[str], str]
    where: Callable[[tuple[FilterPredicate, ...]], str]
    date: Callable[[str], tuple[str, list[str]]]
    measure: Callable[[AggregateMetricSpec, str], str]
    max_rows: int

    def kind(self, field: str) -> str:
        return column_kind(self.arrow_type(field))


def stop_when(condition: str, message: str) -> str:
    return f"CASE WHEN {condition} THEN error({sql_text(GUARD_START + message)}) ELSE TRUE END"


def keep_where(where_sql: str, *conditions: str) -> str:
    asked = " AND ".join(conditions)
    return f"{where_sql} AND {asked}" if where_sql else f" WHERE {asked}"


def total(metric: AggregateMetricSpec, column: str) -> str:
    if metric.func == AggregateFunction.COUNT_DISTINCT:
        return f"COUNT(DISTINCT {column})"
    return f"{metric.func.value.upper()}({column})"


def require_total(metric: AggregateMetricSpec, operation: str, key: str = "metric") -> None:
    if metric.func not in ADDS_UP:
        raise QueryValidationError(f"{operation} needs a sum or a count, not {metric.func.value}", failed_fields=(key,))


def whole_history(filters: tuple[FilterPredicate, ...], date_field: str, operation: str) -> None:
    if any(f.field_id == date_field and f.op in DATE_BOUNDS for f in filters):
        raise QueryValidationError(
            f"{operation} has to read the whole history of {date_field!r}: a date filter hides earlier or later rows and gives wrong figures. "
            "Drop that filter and set starting_from and starting_to to choose what is shown.",
            failed_fields=("filters", date_field),
        )


def starting_days(ir: TimeBetweenQueryIR | NewVsReturningQueryIR | LifetimeValueQueryIR) -> tuple[date | datetime | None, date | datetime | None]:
    start = parse_bound(ir.starting_from, "starting_from") if ir.starting_from else None
    end = parse_bound(ir.starting_to, "starting_to") if ir.starting_to else None
    if start is not None and end is not None and as_timestamp(start) > as_timestamp(end):
        raise QueryValidationError("starting_from must not be after starting_to", failed_fields=("starting_from", "starting_to"))
    return start, end
