import hashlib
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

from app.application.ports.query import QueryResult
from app.domain.errors import QueryValidationError
from app.domain.series import SEASONS, MIN_FORECAST_HISTORY, anomalies, forecast, next_period


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else None


def _hashed(result: QueryResult, columns: tuple[str, ...], rows: list[tuple[Any, ...]]) -> QueryResult:
    digest = hashlib.sha256(json.dumps({"columns": columns, "rows": rows}, default=str).encode("utf-8")).hexdigest()
    return replace(result, columns=columns, rows=tuple(rows), row_count=len(rows), result_hash=digest)


def _forecast(result: QueryResult, horizon: int, grain: str) -> QueryResult:
    periods = [row[0] for row in result.rows]
    values = [_number(row[1]) for row in result.rows]
    if len(values) < MIN_FORECAST_HISTORY or any(v is None for v in values) or not isinstance(periods[-1], date):
        raise QueryValidationError(
            f"A forecast needs at least {MIN_FORECAST_HISTORY} periods with a value in each; this series has {len(values)}"
            f"{' and some empty periods' if any(v is None for v in values) else ''}. Use sum or count, a coarser grain or a longer date range.",
            failed_fields=("grain",),
        )
    known = [v for v in values if v is not None]
    ahead = forecast(known, horizon, SEASONS[grain])
    assert ahead is not None
    columns = (result.columns[0], result.columns[1], "forecast", "lower", "upper", "method", "backtest_error")
    rows: list[tuple[Any, ...]] = [(row[0], row[1], None, None, None, None, None) for row in result.rows]
    for step in range(horizon):
        rows.append(
            (
                next_period(periods[-1], grain, step + 1),
                None,
                ahead.values[step],
                ahead.lower[step],
                ahead.upper[step],
                ahead.method,
                ahead.backtest_error,
            )
        )
    return _hashed(result, columns, rows)


def _anomalies(result: QueryResult) -> QueryResult:
    found = anomalies([_number(row[1]) for row in result.rows])
    columns = (result.columns[0], result.columns[1], "expected", "score", "unusual")
    rows = [(row[0], row[1], item.expected, item.score, item.unusual) for row, item in zip(result.rows, found, strict=True)]
    return _hashed(result, columns, rows)


def shaped(result: QueryResult, shape: tuple[str, int, str] | None) -> QueryResult:
    if shape is None:
        return result
    operation, horizon, grain = shape
    return _forecast(result, horizon, grain) if operation == "forecast" else _anomalies(result)
