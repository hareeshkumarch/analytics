import ipaddress
import json
import re
import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pyarrow as pa

from app.adapters.parsers.inference import clean_column_names
from app.domain.models import ColumnSchema

MIXED_TYPES_NOTE = "Values in this column have different types (for example numbers and text), so it was kept as text."
NOT_FINITE_NOTE = "Some values were NaN or infinite, which a decimal column cannot hold, so they were left empty."
ZERO_DATE_NOTE = "Some dates were 0000-00-00, which is not a real date, so they were left empty."

_ADDRESS_TYPES = (
    ipaddress.IPv4Address,
    ipaddress.IPv6Address,
    ipaddress.IPv4Network,
    ipaddress.IPv6Network,
    ipaddress.IPv4Interface,
    ipaddress.IPv6Interface,
)
_ZERO_DATE = re.compile(r"0000-00-00(?:[ T]00:00:00(?:\.0+)?)?")


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _as_text(value: Any) -> str | None:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (dict, list, tuple)):
        return _json_text(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)


def database_column(values: Sequence[Any]) -> tuple[pa.Array, str | None]:
    notes: list[str] = []
    cleaned: list[Any] = []
    for value in values:
        if isinstance(value, (uuid.UUID, *_ADDRESS_TYPES)):
            value = str(value)
        elif isinstance(value, dict):
            value = _json_text(value)
        elif isinstance(value, Decimal) and not value.is_finite():
            value = None
            if NOT_FINITE_NOTE not in notes:
                notes.append(NOT_FINITE_NOTE)
        cleaned.append(value)
    present = [v for v in cleaned if v is not None]
    zero_dates = [v for v in present if isinstance(v, str) and _ZERO_DATE.fullmatch(v)]
    if zero_dates and all(isinstance(v, date) or (isinstance(v, str) and _ZERO_DATE.fullmatch(v)) for v in present):
        cleaned = [None if isinstance(v, str) else v for v in cleaned]
        notes.append(ZERO_DATE_NOTE)
    try:
        return pa.array(cleaned), " ".join(notes) or None
    except (pa.ArrowException, TypeError, ValueError, OverflowError):
        return pa.array([_as_text(v) for v in cleaned], type=pa.string()), MIXED_TYPES_NOTE


def rows_to_table(column_names: Sequence[str], rows: Sequence[Sequence[Any]]) -> tuple[pa.Table, tuple[ColumnSchema, ...]]:
    arrays: dict[str, pa.Array] = {}
    schemas: list[ColumnSchema] = []
    for index, name in enumerate(clean_column_names(column_names)):
        array, note = database_column([row[index] for row in rows])
        arrays[name] = array
        schemas.append(ColumnSchema(name=name, arrow_type=str(array.type), nullable=True, note=note))
    return pa.table(arrays), tuple(schemas)
