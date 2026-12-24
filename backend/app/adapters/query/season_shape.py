from datetime import date

from app.adapters.query.result_rows import cells, finite, with_rows
from app.application.ports.query import QueryResult
from app.domain.errors import QueryValidationError
from app.domain.seasons import TooShort, season_test
from app.domain.skill_ir import CYCLES, SeasonPatternQueryIR

PARTS = {
    "day_of_week": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "month_of_year": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"),
    "quarter_of_year": ("Q1", "Q2", "Q3", "Q4"),
}
CYCLE_NAMES = {"day_of_week": "week", "month_of_year": "year", "quarter_of_year": "year"}
FELT_ECHO = 0.2
MONTHS_IN_QUARTER = 3


def _position(period: date, cycle: str) -> int:
    if cycle == "day_of_week":
        return period.weekday()
    return period.month - 1 if cycle == "month_of_year" else (period.month - 1) // MONTHS_IN_QUARTER


def _start(day: date, grain: str) -> date:
    if grain == "day":
        return day
    month = day.month if grain == "month" else (day.month - 1) // MONTHS_IN_QUARTER * MONTHS_IN_QUARTER + 1
    return date(day.year, month, 1)


def season_rows(result: QueryResult, ir: SeasonPatternQueryIR) -> QueryResult:
    found = cells(result)[0]
    periods: list[date] = list(found["periods"] or [])
    values = [finite(value) or 0.0 for value in found["v"] or []]
    parts, grain, cycle = PARTS[ir.cycle], CYCLES[ir.cycle], CYCLE_NAMES[ir.cycle]
    try:
        season = season_test(values, [_position(period, ir.cycle) for period in periods], len(parts))
    except TooShort:
        raise QueryValidationError(
            f"A pattern over the {cycle} needs at least two full {cycle}s of whole {grain}s, {2 * len(parts)} of them, and this data has {len(periods)}. "
            "Use a longer date range or a shorter cycle.",
            failed_fields=("cycle",),
        ) from None
    unread = tuple(name for name in result.columns if name == "unreadable_dates")
    rows = [
        (parts[part.position], part.periods, part.effect, part.relative, season.p_value, season.verdict, *(found[name] for name in unread))
        for part in season.parts
    ]
    notes = [
        f"{len(periods) / len(parts):.1f} {cycle}s of {grain}s, from {periods[0]} to {periods[-1]}. effect is each part against the average "
        f"once the trend of {season.trend:,.2f} a {grain} is taken out; {grain}s with no rows count as 0."
    ]
    if abs(season.echo) > FELT_ECHO:
        notes.append(f"Neighbouring {grain}s move together (echo {season.echo:.2f}), and the test allows for it, so it is stricter than a plain one.")
    if found["first_day"] is not None and _start(found["first_day"], grain) < periods[0]:
        notes.append(f"The first {grain} in the data is not whole, so it is left out.")
    if found["last_day"] is not None and _start(found["last_day"], grain) > periods[-1]:
        notes.append(f"The last {grain} in the data is not over, so it is left out.")
    return with_rows(result, ("part", "periods", "effect", "relative_effect", "p_value", "verdict", *unread), rows, notes)
