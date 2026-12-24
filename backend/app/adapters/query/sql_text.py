from datetime import date, datetime, time, timedelta

from app.domain.errors import QueryValidationError

GRAIN_STEP = {"day": "1 DAY", "week": "7 DAY", "month": "1 MONTH", "quarter": "3 MONTH", "year": "1 YEAR"}

UNREADABLE_DATES_START = "None of the "
GUARD_START = "Not a sound result: "
NO_READABLE_DATES = (
    f"CASE WHEN __dates.present > 0 AND __dates.readable = 0 THEN error('{UNREADABLE_DATES_START}' || __dates.present || "
    "' values of date_field could be read as a date (ISO, such as 2026-01-31 or 2026-01-31T10:00:00+05:30): "
    "use another date column or tell the user') ELSE TRUE END"
)


def checked_select(ctes: list[str], columns: list[str], source: str, keep: str, tail: str, check_dates: bool) -> str:
    if check_dates:
        columns = [*columns, "__dates.present - __dates.readable AS unreadable_dates"]
        source = f"__dates LEFT JOIN {source} ON TRUE"
        keep = f"{NO_READABLE_DATES} AND {keep}"
    return f"WITH {', '.join(ctes)} SELECT {', '.join(columns)} FROM {source} WHERE {keep}{tail}"


def one_row_per_period(day_sql: str, grain: str) -> str:
    return f"BOOL_AND({day_sql} = CAST(DATE_TRUNC('{grain}', {day_sql}) AS DATE))"


def quote_ident(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def sql_text(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def parse_bound(value: str, label: str) -> date | datetime:
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise QueryValidationError(
            f"{label} must be an ISO date (YYYY-MM-DD) or date-time, got {value!r}",
            failed_fields=(label,),
        ) from exc
    if parsed.tzinfo is not None:
        raise QueryValidationError(
            f"{label} must not include a time zone offset, got {value!r}",
            failed_fields=(label,),
        )
    return parsed


def as_timestamp(value: date | datetime) -> datetime:
    return value if isinstance(value, datetime) else datetime.combine(value, time.min)


def day_after(day: date, label: str) -> date:
    if day == date.max:
        raise QueryValidationError(
            f"{label} must be before {date.max.isoformat()}; leave the bound out to include every later date",
            failed_fields=(label,),
        )
    return day + timedelta(days=1)
