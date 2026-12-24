from dataclasses import dataclass

import pyarrow as pa
from psycopg import sql

from app.domain.column_types import column_kind
from app.domain.live import LiveColumn

DECIMAL_DIGITS = 38
OPEN_SCALE = 9
OPEN_SCALE_NOTE = f"The database sets no number of decimal places here, so values are read to {OPEN_SCALE}."
FIRST_INFINITE_NUMERIC_VERSION = 140000
FIRST_MOMENT, LAST_MOMENT = "0001-01-01", "10000-01-01"

_INTEGERS = frozenset({"smallint", "integer", "bigint"})
_FLOATS = frozenset({"real", "double precision"})
_PLAIN_TEXT = frozenset({"text", "character varying", "name"})
_NUMERIC = "numeric"
_MONEY = "money"
_ZONED = "timestamp with time zone"
_LOCAL = "timestamp without time zone"
_BYTES = "bytea"
_ARROW_TYPES: dict[str, pa.DataType] = {
    **dict.fromkeys(_INTEGERS, pa.int64()),
    **dict.fromkeys(_FLOATS, pa.float64()),
    "boolean": pa.bool_(),
    "date": pa.date32(),
    _LOCAL: pa.timestamp("us"),
    _ZONED: pa.timestamp("us", tz="UTC"),
    _MONEY: pa.decimal128(DECIMAL_DIGITS, 2),
}
ARROW_BY_NAME: dict[str, pa.DataType] = {str(kind): kind for kind in _ARROW_TYPES.values()}


@dataclass(frozen=True, slots=True)
class SourceType:
    base: str
    sizes: tuple[int, ...]


def source_type(declared: str) -> SourceType:
    before, opened, rest = declared.partition("(")
    inside, closed, after = rest.partition(")")
    if not opened or not closed:
        return SourceType(declared, ())
    try:
        sizes = tuple(int(part) for part in inside.split(","))
    except ValueError:
        return SourceType(declared, ())
    return SourceType(" ".join(f"{before}{after}".split()), sizes)


def _decimal_scale(sizes: tuple[int, ...]) -> int | None:
    if not sizes:
        return None
    precision, scale = (*sizes, 0)[:2]
    return scale if 0 <= scale <= precision <= DECIMAL_DIGITS else None


def arrow_type(declared: str) -> pa.DataType | None:
    kind = source_type(declared)
    if kind.base == _BYTES:
        return None
    if kind.base == _NUMERIC:
        scale = _decimal_scale(kind.sizes)
        return pa.decimal128(DECIMAL_DIGITS, OPEN_SCALE if scale is None else scale)
    return _ARROW_TYPES.get(kind.base, pa.string())


def stored_arrow_type(name: str) -> pa.DataType:
    if name in ARROW_BY_NAME:
        return ARROW_BY_NAME[name]
    head, _, inside = name.partition("(")
    if head == "decimal128":
        precision, scale = (int(part) for part in inside.rstrip(")").split(","))
        return pa.decimal128(precision, scale)
    return pa.string()


def column_note(declared: str) -> str | None:
    kind = source_type(declared)
    return OPEN_SCALE_NOTE if kind.base == _NUMERIC and _decimal_scale(kind.sizes) is None else None


def _finite_numeric(raw: sql.Composable, server_version: int) -> sql.Composable:
    names = ("NaN", "Infinity", "-Infinity") if server_version >= FIRST_INFINITE_NUMERIC_VERSION else ("NaN",)
    unusable = sql.SQL(", ").join(sql.SQL("{}::numeric").format(sql.Literal(name)) for name in names)
    return sql.SQL("CASE WHEN {raw} NOT IN ({unusable}) THEN {raw} END").format(raw=raw, unusable=unusable)


class ColumnSql:
    def __init__(self, column: LiveColumn, server_version: int, source: str = "") -> None:
        self.column = column
        self.raw: sql.Composable = sql.Identifier(source, column.source_name) if source else sql.Identifier(column.source_name)
        self._base = source_type(column.source_type).base
        self._version = server_version

    @property
    def kind(self) -> str:
        return column_kind(self.column.arrow_type)

    @property
    def compares_as_stored(self) -> bool:
        return self._base in _PLAIN_TEXT or (self.kind != "text" and self._base not in (_NUMERIC, _MONEY)) or (
            self._base == _NUMERIC and column_note(self.column.source_type) is None
        )

    @property
    def is_float(self) -> bool:
        return self._base in _FLOATS

    @property
    def is_zoned(self) -> bool:
        return self._base == _ZONED

    def moment(self) -> sql.Composable:
        return self.raw if self.is_zoned else sql.SQL("{}::timestamp").format(self.raw)

    def in_calendar(self) -> sql.Composable:
        return sql.SQL("{raw} >= {first} AND {raw} < {last}").format(
            raw=self.raw, first=sql.Literal(FIRST_MOMENT), last=sql.Literal(LAST_MOMENT)
        )

    def value(self) -> sql.Composable:
        if self._base in _INTEGERS or self._base == "boolean":
            return self.raw
        if self._base in _FLOATS:
            return sql.SQL("{}::double precision").format(self.raw)
        if self._base == _NUMERIC:
            kind = stored_arrow_type(self.column.arrow_type)
            return sql.SQL("({})::numeric({}, {})").format(
                _finite_numeric(self.raw, self._version), sql.Literal(DECIMAL_DIGITS), sql.Literal(kind.scale)
            )
        if self._base == _MONEY:
            return sql.SQL("{}::numeric(38, 2)").format(self.raw)
        if self.kind == "date":
            return sql.SQL("CASE WHEN {} THEN {} END").format(self.in_calendar(), self.raw)
        return sql.SQL('({}::text COLLATE "C")').format(self.raw)

    def sent(self) -> sql.Composable:
        return sql.SQL("({}) AT TIME ZONE 'UTC'").format(self.value()) if self.is_zoned else self.value()
