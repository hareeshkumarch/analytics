import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from typing import Any

from app.application.ports.query import QueryResult

OWN_ROWS = (
    "Every row counts on its own. If one person or item has several rows, the finding looks surer than it is: "
    "run it again with entity_field set, so each counts once."
)


def finite(value: Any) -> float | None:
    if not isinstance(value, (int, float, Decimal)) or isinstance(value, bool):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def with_rows(result: QueryResult, columns: tuple[str, ...], rows: Sequence[tuple[Any, ...]], notes: Sequence[str] = ()) -> QueryResult:
    digest = hashlib.sha256(json.dumps({"columns": columns, "rows": rows}, default=str).encode("utf-8")).hexdigest()
    return replace(result, columns=columns, rows=tuple(rows), row_count=len(rows), result_hash=digest, notes=tuple(notes))


def cells(result: QueryResult) -> list[dict[str, Any]]:
    return [dict(zip(result.columns, row, strict=True)) for row in result.rows]
