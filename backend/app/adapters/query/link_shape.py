from itertools import combinations
from typing import Any

from app.adapters.query.result_rows import finite, with_rows
from app.application.ports.query import QueryResult
from app.domain.series_link import changes, correlated, independent_points, lined_up, ranks
from app.domain.significance import TOO_THIN, link
from app.domain.skill_ir import CorrelationQueryIR

DELAY_COLUMN = "periods_later"
LINKED = ("weak", "moderate", "strong")
LINK_COLUMNS = ("measure", "other_measure", "points", "correlation", "lower", "upper", "p_value", "rank_correlation", "verdict")


def points_link(result: QueryResult, ir: CorrelationQueryIR) -> QueryResult:
    names = [metric.alias for metric in ir.metrics]
    rows: list[tuple[Any, ...]] = []
    for row in result.rows:
        points, correlation, ranked = int(row[2]), finite(row[3]), finite(row[4])
        found = link(correlation, points, len(result.rows), ranked)
        rows.append((names[int(row[0])], names[int(row[1])], points, correlation, found.lower, found.upper, found.p_value, ranked, found.verdict))
    notes = [f"{row[0]} and {row[1]}: {row[2]} points are too few to see a link." for row in rows if row[8] == TOO_THIN]
    return with_rows(result, LINK_COLUMNS, rows, notes)


def series_link(result: QueryResult, ir: CorrelationQueryIR) -> QueryResult:
    periods, *found = result.rows[0][: len(ir.metrics) + 1]
    levels = [{int(at): value for at, raw in zip(periods or (), values or (), strict=True) if (value := finite(raw)) is not None} for values in found]
    moves = [changes(series) for series in levels]
    asked = [(left, right, delay) for left, right in combinations(range(len(levels)), 2) for delay in range(ir.max_delay + 1)]
    rows: list[tuple[Any, ...]] = []
    for left, right, delay in asked:
        first, second = lined_up(moves[left], moves[right], delay)
        points, linked = len(first), correlated(first, second)
        ranked = correlated(ranks(first), ranks(second))
        plain = correlated(*lined_up(levels[left], levels[right], delay))
        independent = independent_points(moves[left], moves[right], points) if points else 0.0
        verdict = link(linked, points, len(asked), ranked, plain, independent)
        later = (delay,) if ir.max_delay else ()
        rows.append((ir.metrics[left].alias, ir.metrics[right].alias, *later, points, linked, verdict.lower, verdict.upper, verdict.p_value, ranked, verdict.verdict, plain))
    columns = (*LINK_COLUMNS[:2], *((DELAY_COLUMN,) if ir.max_delay else ()), *LINK_COLUMNS[2:], "correlation_of_levels")
    notes = [f"{row[0]} and {row[1]}: {row[2]} {ir.grain}-to-{ir.grain} changes are too few to see a link." for row in rows if TOO_THIN in row and not ir.max_delay]
    if ir.max_delay:
        columns, rows, notes = _strongest_delay(columns, rows, ir)
    unread = result.columns[len(ir.metrics) + 1 :]
    return with_rows(result, (*columns, *unread), [(*row, *result.rows[0][len(ir.metrics) + 1 :]) for row in rows], notes)


def _strongest_delay(columns: tuple[str, ...], rows: list[tuple[Any, ...]], ir: CorrelationQueryIR) -> tuple[tuple[str, ...], list[tuple[Any, ...]], list[str]]:
    linked, verdict, delay = (columns.index(name) for name in ("correlation", "verdict", DELAY_COLUMN))
    real = [row for row in rows if row[verdict].startswith(LINKED)]
    best = max(real, key=lambda row: abs(row[linked])) if real else None
    first, second = (metric.alias for metric in ir.metrics)
    if best is None:
        notes = [f"No delay from 0 to {ir.max_delay} {ir.grain}s shows a link between {first} and {second} that chance can't explain."]
        if rows[0][verdict] == TOO_THIN:
            notes = [f"{rows[0][columns.index('points')]} {ir.grain}-to-{ir.grain} changes are too few to look for a delay."]
    else:
        notes = [f"The link is strongest when {second} is taken {best[delay]} {ir.grain}s after {first}. Links next to it can be echoes of that one."]
    return (*columns, "strongest"), [(*row, row is best) for row in rows], notes
