from collections.abc import Sequence
from dataclasses import dataclass
from statistics import fmean

from app.domain.adjustment import Matrix, invert
from app.domain.significance import f_upper

SIGNIFICANT = 0.05
MOST_ECHO = 0.95
REAL_PATTERN = "real pattern"
NO_PATTERN = "no clear pattern"
NO_SPREAD = "values never vary"


@dataclass(frozen=True, slots=True)
class Part:
    position: int
    periods: int
    effect: float
    relative: float | None


@dataclass(frozen=True, slots=True)
class Season:
    parts: tuple[Part, ...]
    trend: float
    echo: float
    p_value: float | None
    verdict: str


class TooShort(ValueError):
    pass


def _row(at: int, position: int, length: int, middle: float) -> list[float]:
    return [1.0, at - middle, *(1.0 if position == part else 0.0 for part in range(1, length))]


def _fit(rows: Matrix, values: Sequence[float]) -> tuple[list[float], float]:
    width = len(rows[0])
    square = [[sum(row[i] * row[j] for row in rows) for j in range(width)] for i in range(width)]
    inverse = invert(square, list(range(width)))
    moment = [sum(row[i] * value for row, value in zip(rows, values, strict=True)) for i in range(width)]
    coefficients = [sum(inverse[i][j] * moment[j] for j in range(width)) for i in range(width)]
    left = [value - sum(c * x for c, x in zip(coefficients, row, strict=True)) for row, value in zip(rows, values, strict=True)]
    return coefficients, sum(e * e for e in left)


def _echo(rows: Matrix, values: Sequence[float]) -> float:
    coefficients, _ = _fit(rows, values)
    left = [value - sum(c * x for c, x in zip(coefficients, row, strict=True)) for row, value in zip(rows, values, strict=True)]
    spread = sum(e * e for e in left)
    if spread == 0:
        return 0.0
    return max(-MOST_ECHO, min(MOST_ECHO, sum(a * b for a, b in zip(left[1:], left[:-1], strict=True)) / spread))


def _whitened(rows: Matrix, values: Sequence[float], echo: float) -> tuple[Matrix, list[float]]:
    shifted = [[x - echo * before for x, before in zip(row, earlier, strict=True)] for row, earlier in zip(rows[1:], rows[:-1], strict=True)]
    return shifted, [value - echo * before for value, before in zip(values[1:], values[:-1], strict=True)]


def season_test(values: Sequence[float], positions: Sequence[int], length: int) -> Season:
    count = len(values)
    if count < 2 * length or count - 1 - (length + 1) < 1:
        raise TooShort(f"{count} periods")
    middle = (count - 1) / 2
    rows = [_row(at, position, length, middle) for at, position in enumerate(positions)]
    echo = _echo(rows, values)
    full, shown = _whitened(rows, values, echo)
    coefficients, kept = _fit(full, shown)
    _, plain = _fit([row[:2] for row in full], shown)
    freedom = len(shown) - len(coefficients)
    level = [0.0, *coefficients[2:]]
    centre = fmean(level)
    average = fmean(values)
    parts = tuple(
        Part(part, sum(1 for p in positions if p == part), level[part] - centre, (level[part] - centre) / abs(average) if average else None)
        for part in range(length)
    )
    if min(values) == max(values):
        return Season(parts, coefficients[1], echo, None, NO_SPREAD)
    if kept <= 0:
        return Season(parts, coefficients[1], echo, 0.0, REAL_PATTERN)
    ratio = ((plain - kept) / (length - 1)) / (kept / freedom)
    p_value = f_upper(max(0.0, ratio), length - 1, freedom)
    return Season(parts, coefficients[1], echo, p_value, REAL_PATTERN if p_value < SIGNIFICANT else NO_PATTERN)
