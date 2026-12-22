import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from app.domain.column_types import ColumnKind
from app.domain.query_ir import ComparePeriodsQueryIR, FilterOperator, FilterPredicate, QueryIR

_BOUND = re.compile(r"(\d{4}-\d{2}-\d{2})([T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?")
_MIDNIGHT = re.compile(r"[T ]00:00(?::00(?:\.0+)?)?")
_END_OF_DAY = re.compile(r"[T ]23:59(?::59(?:\.\d+)?)?")
_CALENDAR_COLUMN = re.compile(r"(?:^|[^a-z])(?:date|day|week|month|quarter|year|period)s?(?:$|[^a-z])", re.IGNORECASE)
_LOWER = (FilterOperator.GTE, FilterOperator.GT, FilterOperator.EQ)
_UPPER = (FilterOperator.LTE, FilterOperator.LT, FilterOperator.EQ)
_SHIFT = {FilterOperator.GT: 1, FilterOperator.LT: -1}


@dataclass(frozen=True, slots=True)
class DateRange:
    target: str
    start: date | None
    end: date | None
    lower: int | None = None
    upper: int | None = None


def _included_day(value: Any, op: FilterOperator) -> date | None:
    match = _BOUND.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        return None
    try:
        day = date.fromisoformat(match.group(1))
    except ValueError:
        return None
    clock = match.group(2)
    if clock is None or (op in (FilterOperator.GTE, FilterOperator.LT) and _MIDNIGHT.fullmatch(clock)):
        return day + timedelta(days=_SHIFT.get(op, 0))
    return day if op in (FilterOperator.LTE, FilterOperator.LT) and _END_OF_DAY.fullmatch(clock) else None


def _moved_bound(value: str, op: FilterOperator, day: date) -> str:
    clock = value[10:]
    shift = 0 if _END_OF_DAY.fullmatch(clock) else -_SHIFT.get(op, 0)
    return (day + timedelta(days=shift)).isoformat() + clock


def _about_dates(item: FilterPredicate, kinds: Mapping[str, ColumnKind]) -> bool:
    if item.op in (FilterOperator.IS_NULL, FilterOperator.IS_NOT_NULL):
        return False
    return (
        kinds.get(item.field_id) == "date"
        or _CALENDAR_COLUMN.search(item.field_id) is not None
        or (isinstance(item.value, str) and _BOUND.fullmatch(item.value) is not None)
    )


def query_date_ranges(ir: QueryIR, kinds: Mapping[str, ColumnKind]) -> tuple[list[DateRange], bool]:
    ranges: list[DateRange] = []
    complete = True
    if isinstance(ir, ComparePeriodsQueryIR):
        for target in ("current", "previous"):
            start = _included_day(getattr(ir, f"{target}_start"), FilterOperator.GTE)
            end = _included_day(getattr(ir, f"{target}_end"), FilterOperator.LTE)
            if start is None or end is None:
                complete = False
            else:
                ranges.append(DateRange(target, start, end))
    by_field: dict[str, DateRange] = {}
    for index, item in enumerate(ir.filters):
        if not _about_dates(item, kinds):
            continue
        day = _included_day(item.value, item.op)
        found = by_field.get(item.field_id, DateRange("filters", None, None))
        is_lower, is_upper = item.op in _LOWER, item.op in _UPPER
        taken = (is_lower and found.lower is not None) or (is_upper and found.upper is not None)
        if day is None or taken or not (is_lower or is_upper):
            complete = False
            continue
        if is_lower:
            found = replace(found, start=day, lower=index)
        if is_upper:
            found = replace(found, end=day, upper=index)
        by_field[item.field_id] = found
    return [*ranges, *by_field.values()], complete


def with_date_range(ir: QueryIR, moved: DateRange) -> QueryIR:
    start, end = moved.start, moved.end
    if isinstance(ir, ComparePeriodsQueryIR) and moved.target != "filters" and start is not None and end is not None:
        if moved.target == "current":
            return replace(
                ir,
                current_start=_moved_bound(ir.current_start, FilterOperator.GTE, start),
                current_end=_moved_bound(ir.current_end, FilterOperator.LTE, end),
            )
        return replace(
            ir,
            previous_start=_moved_bound(ir.previous_start, FilterOperator.GTE, start),
            previous_end=_moved_bound(ir.previous_end, FilterOperator.LTE, end),
        )
    filters = list(ir.filters)
    for index, day in ((moved.lower, start), (moved.upper, end)):
        if index is not None and day is not None:
            filters[index] = replace(filters[index], value=_moved_bound(str(filters[index].value), filters[index].op, day))
    return replace(ir, filters=tuple(filters))
