from dataclasses import replace
from datetime import date
from typing import Any

from app.adapters.query.result_rows import finite, with_rows
from app.adapters.query.skill_shape import shape_skill
from app.application.ports.query import QueryResult
from app.domain.errors import QueryValidationError
from app.domain.query_ir import AnomaliesQueryIR, ForecastQueryIR, QueryIR
from app.domain.series import SEASONS, MIN_FORECAST_HISTORY, anomalies, forecast, next_period
from app.domain.skill_ir import TableQuery


def _forecast(result: QueryResult, horizon: int, grain: str) -> QueryResult:
    periods = [row[0] for row in result.rows]
    values = [finite(row[1]) for row in result.rows]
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
    return with_rows(result, columns, rows)


def _anomalies(result: QueryResult) -> QueryResult:
    found = anomalies([finite(row[1]) for row in result.rows])
    columns = (result.columns[0], result.columns[1], "expected", "score", "unusual")
    rows = [(row[0], row[1], item.expected, item.score, item.unusual) for row, item in zip(result.rows, found, strict=True)]
    return with_rows(result, columns, rows)


def shaped(result: QueryResult, ir: QueryIR) -> QueryResult:
    if isinstance(ir, ForecastQueryIR):
        return _forecast(result, ir.horizon, ir.grain)
    if isinstance(ir, AnomaliesQueryIR):
        return _anomalies(result)
    return shape_skill(result, ir) if isinstance(ir, TableQuery) else result


def shape_key(ir: QueryIR) -> QueryIR | None:
    return replace(ir, purpose="", period=None) if isinstance(ir, (ForecastQueryIR, AnomaliesQueryIR, TableQuery)) else None
