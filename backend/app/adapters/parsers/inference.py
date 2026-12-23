import unicodedata
from dataclasses import replace
from datetime import datetime, time
from decimal import Decimal
from typing import Any, Callable, NamedTuple, Sequence, TypeVar

import pyarrow as pa
import pyarrow.compute as pc

from app.adapters.parsers.cell_text import DateParts, amount_parts, date_parts
from app.domain.models import ColumnSchema

T = TypeVar("T")
Cell = str | int | float | None

DAY_FIRST = "day_first"
MONTH_FIRST = "month_first"
DATE_ORDERS = (DAY_FIRST, MONTH_FIRST)
MAX_DAY_OR_MONTH_AMBIGUITY = 12
MAX_DECIMAL_SCALE = 18
_SCRIPT_JOINERS = frozenset({"‌", "‍"})  # ZWNJ/ZWJ shape Malayalam, Devanagari and other words
MAX_COLUMN_NAME_CHARS = 128  # same as the API's METRIC_COLUMN_CHARS, so every column can back a metric
DECIMAL_SCALE_NOTE = (
    f"Some values have more than {MAX_DECIMAL_SCALE} decimal places, more than a decimal column can hold exactly, "
    "so this column was kept as text."
)
AMBIGUOUS_DECIMAL_NOTE = (
    "Values like 1.500 could be 1.5 or 1,500 (a dot as the thousands separator, as in much of Europe) and no value "
    "settles it, so this column was kept as text rather than risk numbers 1000 times too small."
)
AMBIGUOUS_COMMA_NOTE = (
    "Values like 1,500 could be 1.5 or 1500 (this file separates fields with semicolons, as files that write decimals "
    "with a comma do) and no value settles it, so this column was kept as text rather than risk numbers 1000 times too large."
)
AMBIGUOUS_DATE_NOTE = (
    "Dates like 03/04/2026 could be day-first or month-first and no value settles it, so this column was kept as text. "
    "Set date_order to day_first or month_first when importing to read it as dates."
)

class _Amount(NamedTuple):
    value: Decimal
    scale: int
    has_currency: bool
    commas: int


def _parse_amount(text: str) -> _Amount | None:
    parts = amount_parts(text)
    if parts is None or parts.signs + parts.accounting > 1:
        return None
    value = Decimal(parts.integer.replace(",", "") + "." + (parts.fraction or "0"))
    negative = bool(parts.signs or parts.accounting)
    return _Amount(-value if negative else value, len(parts.fraction), parts.currency, parts.integer.count(","))


def _moment(parts: DateParts, month_first: bool) -> datetime:
    if parts.year:
        year, month, day = int(parts.year), int(parts.month), int(parts.day)
    else:
        first, second = int(parts.first), int(parts.second)
        year = int(parts.loose_year)
        month, day = (first, second) if month_first else (second, first)
    micros = int(parts.micros.ljust(6, "0"))
    clock = (int(parts.hour or 0), int(parts.minute or 0), int(parts.sec or 0), micros)
    return datetime(year, month, day, *clock)


def _parse_each(parse: Callable[[str], T | None], texts: list[str | None]) -> list[T | None] | None:
    parsed: list[T | None] = []
    for text in texts:
        value = parse(text) if text else None
        if text and value is None:
            return None
        parsed.append(value)
    return parsed


def _typed(name: str, values: list[Any], arrow_type: pa.DataType) -> tuple[pa.Array, ColumnSchema]:
    return pa.array(values, type=arrow_type), ColumnSchema(name=name, arrow_type=str(arrow_type))


def _dot_may_group_thousands(amounts: list[_Amount]) -> bool:
    """True when every value with a decimal point has 1-3 digits before it and exactly 3 after ("1.500", "12.000")
    and nothing shows the dot is a decimal point: another number of decimals, a value below 1, or 1000 or more
    written another way ("1500", "1,500.25")."""
    dotted = False
    for amount in amounts:
        size = abs(amount.value)
        if amount.scale == 0:
            if size >= 1000:
                return False
        elif amount.scale == 3 and 1 <= size < 1000:
            dotted = True
        else:
            return False
    return dotted


def _comma_may_be_decimal(amounts: list[_Amount]) -> bool:
    single_comma = False
    for amount in amounts:
        if amount.scale or amount.commas > 1:
            return False
        single_comma = single_comma or amount.commas == 1
    return single_comma


def _infer_numeric(
    name: str, texts: list[str | None], comma_may_be_decimal: bool = False
) -> tuple[pa.Array, ColumnSchema] | str | None:
    amounts = _parse_each(_parse_amount, texts)
    if amounts is None:
        return None
    present = [a for a in amounts if a is not None]
    if _dot_may_group_thousands(present):
        return AMBIGUOUS_DECIMAL_NOTE
    if comma_may_be_decimal and _comma_may_be_decimal(present):
        return AMBIGUOUS_COMMA_NOTE
    currency = "INR" if any(a.has_currency for a in present) else None
    max_scale = max(a.scale for a in present)
    values = [None if a is None else a.value for a in amounts]
    if max_scale == 0 and currency is None:
        try:
            return _typed(name, [None if v is None else int(v) for v in values], pa.int64())
        except (pa.ArrowInvalid, OverflowError):
            pass
    if max_scale > MAX_DECIMAL_SCALE:
        return DECIMAL_SCALE_NOTE
    scale = max(max_scale, 2)
    try:
        array = pa.array(values, type=pa.decimal128(38, scale))
    except (pa.ArrowInvalid, OverflowError):
        return None
    schema = ColumnSchema(
        name=name,
        arrow_type=f"decimal128(38,{scale})",
        currency_code=currency,
        decimal_precision=38,
        decimal_scale=scale,
    )
    return array, schema


def _infer_temporal(name: str, texts: list[str | None], date_order: str | None) -> tuple[pa.Array, ColumnSchema] | str | None:
    matches = _parse_each(date_parts, texts)
    if matches is None:
        return None
    loose = [m for m in matches if m is not None and m.first]
    day_first = any(int(m.first) > MAX_DAY_OR_MONTH_AMBIGUITY for m in loose)
    month_first = any(int(m.second) > MAX_DAY_OR_MONTH_AMBIGUITY for m in loose)
    if day_first and month_first:
        return None
    if loose and date_order in DATE_ORDERS:
        month_first = date_order == MONTH_FIRST
    elif loose and not day_first and not month_first:
        return AMBIGUOUS_DATE_NOTE
    try:
        moments = [None if m is None else _moment(m, month_first) for m in matches]
    except ValueError:
        return None
    if all(m is None or m.time() == time.min for m in moments):
        return _typed(name, [None if m is None else m.date() for m in moments], pa.date32())
    return _typed(name, moments, pa.timestamp("us"))


# Vectorised fast path. Plain numbers ("1234", "-0.5") and ISO dates ("2026-10-31") are most real columns, and
# parsing them cell by cell in Python was ~75% of import time. Everything these shape checks accept, the exact
# per-cell rules below accept with the same result, so any column that isn't entirely in one of these shapes
# (currency symbols, digit grouping, accounting negatives, leading-zero ids, loose dates, timestamps, odd
# whitespace) simply goes through the exact path.
_CLEAN_PAD = " \t"
ISO_DAY_CHARS = 10
DOT_GROUP_DIGITS = 3


def _all_digits(column: pa.Array) -> pa.Array:
    return pc.and_(pc.greater(pc.utf8_length(column), 0), pc.ascii_is_decimal(column))


def _unsigned(column: pa.Array) -> pa.Array:
    return pc.if_else(pc.starts_with(column, "-"), pc.utf8_slice_codeunits(column, 1), column)


def _plain_numbers(column: pa.Array) -> pa.Array:
    """-12 or 3.25: ASCII digits, an optional leading minus and at most one dot between digits."""
    unsigned = _unsigned(column)
    one_dot = pc.less_equal(pc.count_substring(unsigned, "."), 1)
    inside = pc.invert(pc.or_(pc.starts_with(unsigned, "."), pc.ends_with(unsigned, ".")))
    return pc.and_(pc.and_(one_dot, inside), _all_digits(pc.replace_substring(unsigned, ".", "")))


def _leading_zero_ids(column: pa.Array) -> pa.Array:
    return pc.and_(pc.and_(pc.starts_with(column, "0"), pc.greater_equal(pc.utf8_length(column), 2)), _all_digits(column))


def _maybe_dot_grouped(plain: pa.Array) -> pa.Array:
    """"1.500": 1-3 digits worth at least 1, a dot, 3 digits. The exact path decides whether the dot groups thousands."""
    unsigned = _unsigned(plain)
    point = pc.find_substring(unsigned, ".")
    shaped = pc.and_(
        pc.and_(pc.greater_equal(point, 1), pc.less_equal(point, DOT_GROUP_DIGITS)),
        pc.equal(pc.subtract(pc.subtract(pc.utf8_length(unsigned), point), 1), DOT_GROUP_DIGITS),
    )
    whole = pc.list_element(pc.split_pattern(unsigned, pattern="."), 0)
    whole = pc.if_else(shaped, whole, pa.scalar("0", pa.string()))
    return pc.and_(shaped, pc.greater_equal(pc.cast(whole, pa.int64()), 1))


def _iso_days(column: pa.Array) -> pa.Array:
    shaped = pc.and_(pc.equal(pc.utf8_length(column), ISO_DAY_CHARS), pc.equal(pc.count_substring(column, "-"), 2))
    dashes = pc.and_(pc.equal(pc.utf8_slice_codeunits(column, 4, 5), "-"), pc.equal(pc.utf8_slice_codeunits(column, 7, 8), "-"))
    return pc.and_(pc.and_(shaped, dashes), _all_digits(pc.replace_substring(column, "-", "")))


def _infer_clean_column(name: str, values: Sequence[str | None]) -> tuple[pa.Array, ColumnSchema] | None:
    """The same result as the exact rules for all-plain-number and all-ISO-date columns; None for anything else."""
    try:
        raw = pa.array(values, type=pa.string())
    except (pa.ArrowInvalid, pa.ArrowTypeError):
        return None
    trimmed = pc.utf8_trim(raw, characters=_CLEAN_PAD)
    filled = pc.fill_null(pc.greater(pc.utf8_length(trimmed), 0), False)
    present = pc.filter(trimmed, filled)
    if len(present) == 0:
        return None
    column = pc.if_else(filled, trimmed, pa.scalar(None, pa.string()))

    if pc.all(_plain_numbers(present)).as_py():
        if pc.any(_leading_zero_ids(present)).as_py():
            return None  # identifiers such as "00123": the exact path keeps them as flagged text
        points = pc.find_substring(present, ".")
        if not pc.any(pc.greater_equal(points, 0)).as_py():
            try:
                return pc.cast(column, pa.int64()), ColumnSchema(name=name, arrow_type="int64")
            except (pa.ArrowInvalid, OverflowError):
                return None  # too big for int64: the exact path decides between decimal and text
        if pc.any(_maybe_dot_grouped(present)).as_py():
            return None
        fraction = pc.if_else(pc.greater_equal(points, 0), pc.subtract(pc.subtract(pc.utf8_length(present), points), 1), 0)
        max_scale = pc.max(fraction).as_py()
        if max_scale > MAX_DECIMAL_SCALE:
            return None
        scale = max(max_scale, 2)
        try:
            array = pc.cast(column, pa.decimal128(38, scale))
        except (pa.ArrowInvalid, OverflowError):
            return None
        return array, ColumnSchema(
            name=name, arrow_type=f"decimal128(38,{scale})", decimal_precision=38, decimal_scale=scale
        )

    if pc.all(_iso_days(present)).as_py():
        try:
            moments = pc.strptime(column, format="%Y-%m-%d", unit="s", error_is_null=False)
        except (pa.ArrowInvalid, ValueError):
            return None
        # Some strptime builds roll impossible dates over (2026-02-30 -> 2026-03-02) instead of failing. Only
        # dates whose day and month survive parsing qualify; the exact path keeps such a column as text.
        # (Compared as numbers: pc.strftime needs a time zone database that Windows installs lack.)
        for part, start in ((pc.day, 8), (pc.month, 5)):
            written = pc.cast(pc.utf8_slice_codeunits(column, start, start + 2), pa.int64())
            if not pc.all(pc.equal(part(moments), written)).as_py():
                return None
        return pc.cast(moments, pa.date32()), ColumnSchema(name=name, arrow_type="date32[day]")
    return None


def infer_column(
    name: str, values: Sequence[str | None], date_order: str | None = None, comma_may_be_decimal: bool = False
) -> tuple[pa.Array, ColumnSchema]:
    fast = _infer_clean_column(name, values)
    if fast is not None:
        return fast
    return _infer_column_exact(name, values, date_order, comma_may_be_decimal)


def _infer_column_exact(
    name: str, values: Sequence[str | None], date_order: str | None = None, comma_may_be_decimal: bool = False
) -> tuple[pa.Array, ColumnSchema]:
    texts = [v.strip() if v else None for v in values]
    present = [t for t in texts if t]
    # Same rule as _LEADING_ZERO.fullmatch on each stripped value ([0-9] is ASCII in both engines), run over the
    # column at once: on text columns this per-cell scan was most of what import time remained.
    is_leading_zero_id = bool(present) and bool(pc.any(_leading_zero_ids(pa.array(present, type=pa.string()))).as_py())
    note: str | None = None
    if present and not is_leading_zero_id:
        numeric = _infer_numeric(name, texts, comma_may_be_decimal)
        inferred = numeric if numeric is not None else _infer_temporal(name, texts, date_order)
        if isinstance(inferred, str):
            note = inferred
        elif inferred is not None:
            return inferred
    schema = ColumnSchema(name=name, arrow_type="string", is_leading_zero_id=is_leading_zero_id, note=note)
    return pa.array([v or None for v in values], type=pa.string()), schema


def clean_label(raw: Any, limit: int = MAX_COLUMN_NAME_CHARS) -> str:
    """A name read from a file, safe to show the model: control and invisible format characters (zero-width spaces,
    bidi overrides, Unicode tags) can hide text from the person reading the schema while the model still reads it,
    so they go, except the joiners Indic scripts need. Any run of whitespace becomes one space."""
    kept = (
        " " if ch.isspace() else ch
        for ch in str(raw if raw is not None else "")
        if ch.isspace() or ch in _SCRIPT_JOINERS or unicodedata.category(ch) not in ("Cc", "Cf")
    )
    return " ".join("".join(kept).split())[:limit].strip()


def clean_column_names(headers: Sequence[Any]) -> list[str]:
    """Header cells as column names: cleaned, at most MAX_COLUMN_NAME_CHARS, "column_N" when blank, and unique.

    Column names reach the model in the schema it reads, so a header row can't carry a paragraph of instructions.
    Duplicates get the first free "_2", "_3"... suffix, checked against every name so far ("a,a,a_2" gives
    a, a_2, a_2_2 rather than two columns called a_2, one of which a table would silently drop). Names are compared
    ignoring case, as DuckDB resolves them: "Amount" and "amount" become Amount and amount_2."""
    names: list[str] = []
    taken: set[str] = set()
    for index, raw in enumerate(headers):
        base = clean_label(raw) or f"column_{index + 1}"
        name, n = base, 1
        while name.casefold() in taken:
            n += 1
            suffix = f"_{n}"
            name = base[: MAX_COLUMN_NAME_CHARS - len(suffix)] + suffix
        taken.add(name.casefold())
        names.append(name)
    return names


def with_clean_names(table: pa.Table, columns: Sequence[ColumnSchema]) -> tuple[pa.Table, tuple[ColumnSchema, ...]]:
    """clean_column_names applied to a table read from a typed source, keeping each column's schema details."""
    names = clean_column_names(table.column_names)
    return table.rename_columns(names), tuple(replace(column, name=name) for column, name in zip(columns, names))


def with_clean_table_names(table: pa.Table) -> pa.Table:
    return table.rename_columns(clean_column_names(table.column_names))


def _cell_text(value: Cell) -> str | None:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _number_column(name: str, values: list[Cell]) -> tuple[pa.Array, ColumnSchema] | None:
    has_float = any(isinstance(v, float) for v in values)
    if not has_float:
        try:
            return _typed(name, values, pa.int64())
        except (pa.ArrowInvalid, OverflowError):
            pass
    decimals = [None if v is None else Decimal(repr(v) if isinstance(v, float) else v) for v in values]
    if all(d is None or d.is_finite() for d in decimals):
        max_scale = max((max(0, -int(d.as_tuple().exponent)) for d in decimals if d is not None), default=0)
        if max_scale <= MAX_DECIMAL_SCALE:
            scale = max(max_scale, 2)
            try:
                return pa.array(decimals, type=pa.decimal128(38, scale)), ColumnSchema(
                    name=name, arrow_type=f"decimal128(38,{scale})", decimal_precision=38, decimal_scale=scale
                )
            except (pa.ArrowInvalid, OverflowError):
                pass
    if not has_float:
        return None
    return _typed(name, [None if v is None else float(v) for v in values], pa.float64())


def infer_typed_column(name: str, values: Sequence[Cell], date_order: str | None = None) -> tuple[pa.Array, ColumnSchema]:
    cells = [None if v is None or (isinstance(v, str) and not v.strip()) else v for v in values]
    present = [v for v in cells if v is not None]
    if present and all(isinstance(v, bool) for v in present):
        return _typed(name, cells, pa.bool_())
    if present and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in present):
        numbers = _number_column(name, cells)
        if numbers is not None:
            return numbers
    return infer_column(name, [_cell_text(v) for v in values], date_order)


def _assembled(inferred: list[tuple[pa.Array, ColumnSchema]]) -> tuple[pa.Table, tuple[ColumnSchema, ...]]:
    return pa.table({schema.name: array for array, schema in inferred}), tuple(s for _, s in inferred)


def infer_table(
    headers: Sequence[str],
    columns: Sequence[Sequence[str | None]],
    date_order: str | None = None,
    comma_may_be_decimal: bool = False,
) -> tuple[pa.Table, tuple[ColumnSchema, ...]]:
    names = clean_column_names(headers)
    return _assembled(
        [infer_column(header, values, date_order, comma_may_be_decimal) for header, values in zip(names, columns)]
    )


def infer_typed_table(
    headers: Sequence[str], columns: Sequence[Sequence[Cell]], date_order: str | None = None
) -> tuple[pa.Table, tuple[ColumnSchema, ...]]:
    names = clean_column_names(headers)
    return _assembled([infer_typed_column(header, values, date_order) for header, values in zip(names, columns)])
