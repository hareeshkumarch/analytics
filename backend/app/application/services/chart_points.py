import math
from typing import Any

from app.domain.formats import is_decimal_text

Row = tuple[str | float | None, ...]
ChartShape = tuple[str, str, tuple[str, ...], list[Row]]


def as_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str) and is_decimal_text(value.strip()):
        number = float(value)
    else:
        return None
    return number if math.isfinite(number) else None


def as_label(value: Any) -> str:
    return "(blank)" if value is None or value == "" else str(value)
