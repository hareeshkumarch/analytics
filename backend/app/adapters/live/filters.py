from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from psycopg import sql

from app.adapters.live.columns import ColumnSql
from app.adapters.query.sql_text import as_timestamp, day_after, parse_bound
from app.domain.errors import QueryValidationError
from app.domain.query_parts import FilterOperator, FilterPredicate

ColumnOf = Callable[[str], ColumnSql | None]

_COMPARE = {
    FilterOperator.EQ: "=",
    FilterOperator.NEQ: "<>",
    FilterOperator.GT: ">",
    FilterOperator.GTE: ">=",
    FilterOperator.LT: "<",
    FilterOperator.LTE: "<=",
}
_ABOVE = frozenset({FilterOperator.GT, FilterOperator.GTE})
_SAMENESS = frozenset({FilterOperator.EQ, FilterOperator.IN})


@dataclass(frozen=True, slots=True)
class PushedFilters:
    conditions: tuple[sql.Composable, ...]
    complete: bool

    def where(self, *more: sql.Composable) -> sql.Composable:
        every = [*self.conditions, *more]
        return sql.SQL(" WHERE ") + sql.SQL(" AND ").join(sql.SQL("({})").format(one) for one in every) if every else sql.SQL("")


def _bound(value: Any) -> date | datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return parse_bound(value, "value")
    except QueryValidationError:
        return None


def _number(value: Any) -> int | Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if isinstance(value, int) else Decimal(repr(value))


def _date_test(column: ColumnSql, op: FilterOperator, value: Any) -> sql.Composable | None:
    bound = _bound(value)
    if bound is None:
        return None
    if isinstance(bound, datetime):
        return sql.SQL(f"{{}} {_COMPARE[op]} {{}}").format(column.raw, sql.Literal(bound))
    start, end = sql.Literal(as_timestamp(bound)), sql.Literal(as_timestamp(day_after(bound, column.column.name)))
    shapes = {
        FilterOperator.LT: "{raw} < {start}",
        FilterOperator.GTE: "{raw} >= {start}",
        FilterOperator.LTE: "{raw} < {end}",
        FilterOperator.GT: "{raw} >= {end}",
        FilterOperator.EQ: "{raw} >= {start} AND {raw} < {end}",
        FilterOperator.NEQ: "{raw} < {start} OR {raw} >= {end}",
    }
    return sql.SQL(shapes[op]).format(raw=column.raw, start=start, end=end)


def _text_test(column: ColumnSql, op: FilterOperator, value: Any) -> sql.Composable | None:
    values = value if op == FilterOperator.IN else (value,)
    if any(not isinstance(one, str) or "\0" in one for one in values):
        return None
    if op != FilterOperator.IN and _bound(value) is not None:
        return None
    listed = sql.SQL(", ").join(sql.Literal(one) for one in values)
    if op not in _SAMENESS:
        return sql.SQL(f"{{}} {_COMPARE[op]} {{}}").format(column.value(), listed)
    exact = sql.SQL("{} IN ({})").format(column.value(), listed)
    return sql.SQL("{} IN ({}) AND {}").format(column.raw, listed, exact) if column.compares_as_stored else exact


def _number_test(column: ColumnSql, op: FilterOperator, value: Any) -> sql.Composable | None:
    numbers = [_number(one) for one in (value if op == FilterOperator.IN else (value,))]
    if any(one is None for one in numbers):
        return None
    subject = column.raw if column.compares_as_stored else column.value()
    listed = sql.SQL(", ").join(sql.Literal(one) for one in numbers)
    if op == FilterOperator.IN:
        return sql.SQL("{} IN ({})").format(subject, listed)
    test = sql.SQL(f"{{}} {_COMPARE[op]} {{}}").format(subject, listed)
    return sql.SQL("{} AND {} <> 'NaN'").format(test, subject) if column.is_float and op in _ABOVE else test


def _test(column: ColumnSql, wanted: FilterPredicate) -> sql.Composable | None:
    op, value = wanted.op, wanted.value
    if op == FilterOperator.IS_NULL:
        return sql.SQL("{} IS NULL").format(column.value())
    if op == FilterOperator.IS_NOT_NULL:
        return sql.SQL("{} IS NOT NULL").format(column.value())
    if column.kind == "date":
        return None if op == FilterOperator.IN else _date_test(column, op, value)
    if column.kind == "number":
        return _number_test(column, op, value)
    if column.kind == "boolean":
        return sql.SQL(f"{{}} {_COMPARE[op]} {{}}").format(column.raw, sql.Literal(value)) if isinstance(value, bool) else None
    return _text_test(column, op, value)


def pushed_filters(filters: tuple[FilterPredicate, ...], column_of: ColumnOf) -> PushedFilters:
    conditions: list[sql.Composable] = []
    complete = True
    for wanted in filters:
        column = column_of(wanted.field_id)
        test = _test(column, wanted) if column is not None else None
        if column is None or test is None:
            complete = False
            continue
        conditions.append(test)
        if column.kind in ("date", "number") and wanted.op != FilterOperator.IS_NULL:
            conditions.append(sql.SQL("{} IS NOT NULL").format(column.value()))
    return PushedFilters(tuple(conditions), complete)
