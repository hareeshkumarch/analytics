import math
from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.significance import CONFIDENCE, MIN_GROUP_SIZE, NOT_SHOWN, REAL, TOO_THIN, f_upper, t_critical, t_two_sided

SAME_THING = 1e-9
SPARE_ROWS = 10
UNEVEN_P = 0.01
UNEVEN_SHARE = 0.1
Matrix = list[list[float]]


@dataclass(frozen=True, slots=True)
class Cell:
    levels: tuple[str, ...]
    size: int
    mean: float
    within: float


@dataclass(frozen=True, slots=True)
class Effect:
    factor: int
    level: str
    reference: str
    size: int
    average: float
    plain: float
    adjusted: float | None
    lower: float | None
    upper: float | None
    p_value: float | None
    verdict: str


@dataclass(frozen=True, slots=True)
class Adjusted:
    effects: tuple[Effect, ...]
    explained: float
    own_share: tuple[float, ...]
    uneven: bool


class SameFactor(ValueError):
    def __init__(self, factor: int) -> None:
        super().__init__(f"Factor {factor} repeats the others")
        self.factor = factor


def _inverse(matrix: Matrix, owners: Sequence[int]) -> Matrix:
    size = len(matrix)
    work = [[*row, *(1.0 if at == other else 0.0 for other in range(size))] for at, row in enumerate(matrix)]
    scale = [matrix[at][at] for at in range(size)]
    for at in range(size):
        pivot = work[at][at]
        if pivot <= SAME_THING * scale[at]:
            raise SameFactor(owners[at])
        work[at] = [value / pivot for value in work[at]]
        for other in range(size):
            factor = work[other][at]
            if other != at and factor:
                work[other] = [value - factor * lead for value, lead in zip(work[other], work[at], strict=True)]
    return [row[size:] for row in work]


@dataclass(frozen=True, slots=True)
class _Fit:
    columns: list[tuple[int, str]]
    inverse: Matrix
    weights: list[float]
    set_columns: list[list[int]]
    missed: list[float]

    def leverage(self, at: int) -> float:
        chosen = self.set_columns[at]
        return sum(self.inverse[one][other] for one in chosen for other in chosen)


def _fit(cells: Sequence[Cell], factors: Sequence[int], references: Sequence[str]) -> _Fit:
    columns = [(-1, "")] + [(factor, level) for factor in factors for level in sorted({cell.levels[factor] for cell in cells}) if level != references[factor]]
    places = {column: at for at, column in enumerate(columns)}
    chosen = [[0, *(places[factor, cell.levels[factor]] for factor in factors if cell.levels[factor] != references[factor])] for cell in cells]
    square = [[0.0] * len(columns) for _ in columns]
    totals = [0.0] * len(columns)
    for cell, on in zip(cells, chosen, strict=True):
        for one in on:
            totals[one] += cell.size * cell.mean
            for other in on:
                square[one][other] += cell.size
    inverse = _inverse(square, [column[0] for column in columns])
    weights = [sum(value * amount for value, amount in zip(row, totals, strict=True)) for row in inverse]
    missed = [cell.mean - sum(weights[at] for at in on) for cell, on in zip(cells, chosen, strict=True)]
    return _Fit(columns, inverse, weights, chosen, missed)


def _errors(fit: _Fit, cells: Sequence[Cell]) -> list[float]:
    spread = [0.0] * len(fit.columns)
    for at, (cell, missed) in enumerate(zip(cells, fit.missed, strict=True)):
        spare = 1 - fit.leverage(at)
        if spare <= SAME_THING:
            continue
        squares = (cell.within + cell.size * missed * missed) / (spare * spare)
        for column, row in enumerate(fit.inverse):
            reach = sum(row[on] for on in fit.set_columns[at])
            spread[column] += reach * reach * squares
    return [math.sqrt(value) for value in spread]


def _left_over(fit: _Fit, cells: Sequence[Cell]) -> float:
    return sum(cell.size * missed * missed for cell, missed in zip(cells, fit.missed, strict=True))


def _average(cells: Sequence[Cell]) -> tuple[int, float]:
    size = sum(cell.size for cell in cells)
    return size, sum(cell.size * cell.mean for cell in cells) / size


def adjusted_effects(cells: Sequence[Cell], references: Sequence[str]) -> Adjusted:
    rows, middle = _average(cells)
    cells = [Cell(cell.levels, cell.size, cell.mean - middle, cell.within) for cell in cells]
    everyone = range(len(references))
    fit = _fit(cells, everyone, references)
    within = sum(cell.within for cell in cells)
    whole = within + sum(cell.size * cell.mean * cell.mean for cell in cells)
    over = _left_over(fit, cells)
    freedom = rows - len(fit.columns)
    errors = _errors(fit, cells)
    tests = len(fit.columns) - 1
    effects = []
    for at, (factor, level) in enumerate(fit.columns[1:], 1):
        size, average = _average([cell for cell in cells if cell.levels[factor] == level])
        base_size, base = _average([cell for cell in cells if cell.levels[factor] == references[factor]])
        shown = (factor, level, references[factor], size, average + middle, average - base)
        if min(size, base_size) < MIN_GROUP_SIZE or freedom < SPARE_ROWS or not errors[at]:
            effects.append(Effect(*shown, None, None, None, None, TOO_THIN))
            continue
        reach = t_critical((1 - CONFIDENCE) / tests, freedom) * errors[at]
        lower, upper = fit.weights[at] - reach, fit.weights[at] + reach
        p_value = min(1.0, tests * t_two_sided(fit.weights[at] / errors[at], freedom))
        effects.append(Effect(*shown, fit.weights[at], lower, upper, p_value, REAL if lower > 0 or upper < 0 else NOT_SHOWN))
    own = [_left_over(_fit(cells, [other for other in everyone if other != factor], references), cells) - over for factor in everyone]
    explained = whole - within - over
    extra, spare = len(cells) - len(fit.columns), rows - len(cells)
    uneven = bool(extra > 0 and spare > 0 and within > 0 and over >= UNEVEN_SHARE * explained and f_upper(over / extra / (within / spare), extra, spare) < UNEVEN_P)
    return Adjusted(tuple(effects), explained / whole if whole else 0.0, tuple(share / whole if whole else 0.0 for share in own), uneven)
