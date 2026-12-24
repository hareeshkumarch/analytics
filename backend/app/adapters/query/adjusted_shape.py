import math
from collections import Counter
from typing import Any

from app.adapters.query.adjusted_sql import OTHER_LEVELS
from app.adapters.query.result_rows import OWN_ROWS, finite, with_rows
from app.application.ports.query import QueryResult
from app.domain.adjustment import Cell, Effect, SameFactor, adjusted_effects
from app.domain.errors import QueryValidationError
from app.domain.significance import REAL, TOO_THIN
from app.domain.skill_ir import AdjustedEffectsQueryIR

ADJUSTED_COLUMNS = (
    "factor",
    "level",
    "reference",
    "size",
    "average",
    "plain_difference",
    "adjusted_difference",
    "lower",
    "upper",
    "p_value",
    "verdict",
    "share_only_this_explains",
    "share_all_explain",
)


def _first(sizes: Counter[str], places: dict[str, float]) -> str:
    if len(places) > 1:
        return min(places, key=places.__getitem__)
    return min(sizes, key=lambda level: (level == OTHER_LEVELS, -sizes[level], level))


def adjusted_rows(result: QueryResult, ir: AdjustedEffectsQueryIR) -> QueryResult:
    count = len(ir.factors)
    mixed, lists = int(result.rows[0][0] or 0), result.rows[0][1:]
    if not lists[0]:
        return with_rows(result, ADJUSTED_COLUMNS, [])
    levels, places, (sizes, means, within) = lists[:count], lists[count : 2 * count], lists[2 * count :]
    cells = [
        Cell(tuple(str(level[at]) for level in levels), int(sizes[at]), float(means[at]), max(0.0, float(within[at])))
        for at in range(len(sizes))
    ]
    seen: list[Counter[str]] = [Counter() for _ in ir.factors]
    order: list[dict[str, float]] = [{} for _ in ir.factors]
    for at, cell in enumerate(cells):
        for factor, level in enumerate(cell.levels):
            seen[factor][level] += cell.size
            place = finite(places[factor][at])
            if place is not None:
                order[factor][level] = place
    alone = [name for name, levels_seen in zip(ir.factors, seen, strict=True) if len(levels_seen) < 2]
    if alone:
        raise QueryValidationError(f"{alone[0]!r} has the same value in every row here, so it can't make a difference. Leave it out.", failed_fields=("factors",))
    references = [_first(levels_seen, places_seen) for levels_seen, places_seen in zip(seen, order, strict=True)]
    try:
        fitted = adjusted_effects(cells, references)
    except SameFactor as exc:
        raise QueryValidationError(
            f"{ir.factors[exc.factor]!r} follows from the other factors in these rows, so its effect can't be told apart from theirs. Leave out one of them.",
            failed_fields=("factors",),
        ) from exc

    def shown(effect: Effect) -> tuple[float, int, float, int, str]:
        place = order[effect.factor].get(effect.level, math.inf)
        return -fitted.own_share[effect.factor], effect.factor, place, -effect.size, effect.level

    rows = [
        (
            ir.factors[effect.factor],
            effect.level,
            effect.reference,
            effect.size,
            effect.average,
            effect.plain,
            effect.adjusted,
            effect.lower,
            effect.upper,
            effect.p_value,
            effect.verdict,
            fitted.own_share[effect.factor],
            fitted.explained,
        )
        for effect in sorted(fitted.effects, key=shown)
    ]
    return with_rows(result, ADJUSTED_COLUMNS, rows, _adjusted_notes(ir, rows, fitted.uneven, mixed))


def _adjusted_notes(ir: AdjustedEffectsQueryIR, rows: list[tuple[Any, ...]], uneven: bool, mixed: int) -> list[str]:
    notes = [f"{row[0]} {row[1]}: too few rows to say what it does." for row in rows if row[10] == TOO_THIN]
    turned = [row for row in rows if row[10] == REAL and row[5] * row[6] < 0]
    notes += [f"{row[0]}, {row[1]} against {row[2]}: the difference turns around once the other factors are held equal, so the plain averages point the wrong way." for row in turned]
    if uneven:
        notes.append("The size of an effect changes with the other factors, so each figure is an average over them. Look at the combinations before acting on one.")
    if not ir.entity_field:
        notes.append(OWN_ROWS)
    if mixed:
        notes.append(f"{mixed:,} {ir.entity_field} values had several values of a factor and are left out.")
    return notes
