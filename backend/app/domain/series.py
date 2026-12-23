import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

SEASONS = {"day": 7, "week": 52, "month": 12, "quarter": 4, "year": 0}
MONTHS_IN = {"month": 1, "quarter": 3, "year": 12}
DAYS_IN = {"day": 1, "week": 7}
INTERVAL_Z = 1.96
ANOMALY_WINDOW = 12
ANOMALY_MIN_HISTORY = 6
ANOMALY_SCORE = 3.0
MIN_FORECAST_HISTORY = 4

Method = Callable[[Sequence[float], int, int], list[float]]


@dataclass(frozen=True, slots=True)
class Forecast:
    method: str
    values: list[float]
    lower: list[float]
    upper: list[float]
    backtest_error: float | None


@dataclass(frozen=True, slots=True)
class Anomaly:
    expected: float | None
    score: float | None
    unusual: bool


def next_period(period: date, grain: str, steps: int) -> date:
    if grain in DAYS_IN:
        return date.fromordinal(period.toordinal() + DAYS_IN[grain] * steps)
    months = period.year * 12 + period.month - 1 + MONTHS_IN[grain] * steps
    return date(months // 12, months % 12 + 1, 1)


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _naive(history: Sequence[float], horizon: int, _season: int) -> list[float]:
    return [history[-1]] * horizon


def _drift(history: Sequence[float], horizon: int, _season: int) -> list[float]:
    slope = (history[-1] - history[0]) / (len(history) - 1) if len(history) > 1 else 0.0
    return [history[-1] + slope * step for step in range(1, horizon + 1)]


def _seasonal(history: Sequence[float], horizon: int, season: int) -> list[float]:
    last_season = history[-season:]
    yearly = [history[i] - history[i - season] for i in range(season, len(history))]
    shift = _mean(yearly) if yearly else 0.0
    return [last_season[step % season] + shift * (step // season + 1) for step in range(horizon)]


METHODS: dict[str, Method] = {"last value": _naive, "trend line": _drift, "same period last season": _seasonal}


def _usable(name: str, length: int, season: int) -> bool:
    return name != "same period last season" or (season > 1 and length >= 2 * season)


def _error(actual: Sequence[float], predicted: Sequence[float]) -> float:
    scale = _mean([abs(value) for value in actual]) or 1.0
    return _mean([abs(a - p) for a, p in zip(actual, predicted, strict=True)]) / scale


def forecast(values: Sequence[float], horizon: int, season: int) -> Forecast | None:
    if len(values) < MIN_FORECAST_HISTORY:
        return None
    held = max(1, min(horizon, len(values) // 4))
    train, test = values[:-held], values[-held:]
    scored = {
        name: _error(test, method(train, held, season))
        for name, method in METHODS.items()
        if _usable(name, len(train), season) and len(train) >= 2
    }
    name = min(scored, key=lambda key: scored[key]) if scored else "last value"
    method = METHODS[name]
    steps = [method(values[:end], 1, season)[0] for end in range(2, len(values)) if _usable(name, end, season)]
    residuals = [values[len(values) - len(steps) + i] - guess for i, guess in enumerate(steps)]
    spread = math.sqrt(_mean([r * r for r in residuals])) if residuals else 0.0
    ahead = method(values, horizon, season)
    widths = [INTERVAL_Z * spread * math.sqrt(step) for step in range(1, horizon + 1)]
    return Forecast(
        method=name,
        values=ahead,
        lower=[v - w for v, w in zip(ahead, widths, strict=True)],
        upper=[v + w for v, w in zip(ahead, widths, strict=True)],
        backtest_error=scored.get(name),
    )


def anomalies(values: Sequence[float | None]) -> list[Anomaly]:
    found = []
    for at, value in enumerate(values):
        history = [v for v in values[max(0, at - ANOMALY_WINDOW) : at] if v is not None]
        if value is None or len(history) < ANOMALY_MIN_HISTORY:
            found.append(Anomaly(None, None, False))
            continue
        expected = _mean(history)
        spread = math.sqrt(sum((v - expected) ** 2 for v in history) / (len(history) - 1))
        if not spread:
            found.append(Anomaly(expected, None if value != expected else 0.0, value != expected))
            continue
        score = (value - expected) / spread
        found.append(Anomaly(expected, score, abs(score) >= ANOMALY_SCORE))
    return found
