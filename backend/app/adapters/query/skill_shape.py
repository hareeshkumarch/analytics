from dataclasses import replace
from typing import Any

from app.adapters.query.result_rows import finite, with_rows
from app.application.ports.query import QueryResult
from app.domain.errors import QueryValidationError
from app.domain.significance import TOO_THIN, Sample, compare_averages, compare_rates, link
from app.domain.skill_ir import (
    CompareGroupsQueryIR,
    ConcentrationQueryIR,
    CorrelationQueryIR,
    NewVsReturningQueryIR,
    RfmSegmentsQueryIR,
    SkillQueryIR,
    TimeBetweenQueryIR,
)

FEW_ENTITIES = 20
FEW_BUYERS = 25
FEW_FINISHED = 10
GROUP_COLUMNS = (
    "group_value",
    "baseline_group",
    "value",
    "baseline_value",
    "difference",
    "lower",
    "upper",
    "relative_difference",
    "p_value",
    "size",
    "baseline_size",
    "size_needed",
    "verdict",
)
LINK_COLUMNS = ("measure", "other_measure", "points", "correlation", "lower", "upper", "p_value", "rank_correlation", "verdict")


def _compare_groups(result: QueryResult, ir: CompareGroupsQueryIR) -> QueryResult:
    found = {str(row[0]): row for row in result.rows}
    missing = [group for group in ir.groups if group not in found]
    if missing:
        raise QueryValidationError(
            f"No row has {', '.join(repr(m) for m in missing)} in {ir.group_field!r} with these filters. Use values as the dataset spells them.",
            failed_fields=("groups",),
        )
    samples = {group: Sample(int(row[1]), finite(row[2]) or 0.0, finite(row[3]) or 0.0) for group, row in found.items()}
    rates = all(bool(found[group][4]) for group in ir.groups)
    baseline, tests = ir.groups[0], len(ir.groups) - 1
    rows: list[tuple[Any, ...]] = []
    for group in ir.groups[1:]:
        one, other = samples[group], samples[baseline]
        test = (compare_rates if rates else compare_averages)(one, other, tests)
        rows.append(
            (
                group,
                baseline,
                one.mean,
                other.mean,
                test.difference,
                test.lower,
                test.upper,
                test.difference / abs(other.mean) if other.mean else None,
                test.p_value,
                one.size,
                other.size,
                test.sample_needed,
                test.verdict,
            )
        )
    notes = [
        f"{row[0]} against {row[1]}: {row[9]:,} and {row[10]:,} values are too few to tell a real difference from chance."
        for row in rows
        if row[-1] == TOO_THIN
    ]
    if not ir.entity_field:
        notes.append(
            "Every row counts on its own. If one person or item has several rows, the finding looks surer than it is: "
            "run it again with entity_field set, so each counts once."
        )
    mixed = int(result.rows[0][5]) if result.rows else 0
    if mixed:
        notes.append(f"{mixed:,} {ir.entity_field} values were in more than one of the groups and are left out.")
    return with_rows(result, GROUP_COLUMNS, rows, notes)


def _correlation(result: QueryResult, ir: CorrelationQueryIR) -> QueryResult:
    names = [metric.alias for metric in ir.metrics]
    rows: list[tuple[Any, ...]] = []
    for row in result.rows:
        left, right, points = int(row[0]), int(row[1]), int(row[2])
        correlation, ranks, levels = finite(row[3]), finite(row[4]), finite(row[5])
        found = link(correlation, points, len(result.rows), ranks, levels)
        rows.append(
            (
                names[left],
                names[right],
                points,
                correlation,
                found.lower,
                found.upper,
                found.p_value,
                ranks,
                found.verdict,
                *((levels,) if ir.date_field else ()),
                *row[6:],
            )
        )
    columns = (*LINK_COLUMNS, *(("correlation_of_levels",) if ir.date_field else ()), *result.columns[6:])
    unit = f"{ir.grain}-to-{ir.grain} changes" if ir.date_field else "points"
    notes = [f"{row[0]} and {row[1]}: {row[2]} {unit} are too few to see a link." for row in rows if row[8] == TOO_THIN]
    return with_rows(result, columns, rows, notes)


def _noted(result: QueryResult, notes: list[str]) -> QueryResult:
    return replace(result, notes=tuple(notes))


def _cells(result: QueryResult) -> list[dict[str, Any]]:
    return [dict(zip(result.columns, row, strict=True)) for row in result.rows]


def _concentration_notes(result: QueryResult, ir: ConcentrationQueryIR) -> list[str]:
    rows = _cells(result)
    if not rows:
        return []
    first, notes = rows[0], []
    if first["all_entities"] < FEW_ENTITIES:
        notes.append(f"There are only {first['all_entities']} {ir.entity_field} values, so each share rests on very few of them.")
    if first["negative_entities"]:
        notes.append(f"{first['negative_entities']:,} {ir.entity_field} values have a negative total, which makes the top shares look larger.")
    if first["without_entity"]:
        notes.append(f"Rows without a {ir.entity_field} are left out of the ranking and of the total.")
    return notes


def _segment_notes(result: QueryResult) -> list[str]:
    buyers = sum(int(row["entities"]) for row in _cells(result))
    return [f"Only {buyers} were scored, so a single order can move one to another segment."] if 0 < buyers < FEW_BUYERS else []


def _time_notes(result: QueryResult, ir: TimeBetweenQueryIR) -> list[str]:
    rows = _cells(result)
    named = [(f"{row[ir.group_by[0]]}: " if ir.group_by else "", row) for row in rows]
    notes = [f"{name}only {row['finished']} have finished, too few for a firm figure." for name, row in named if row["finished"] < FEW_FINISHED]
    notes += [
        f"{name}fewer than half have finished yet, so there is no median; the ones that finished are the quick ones."
        for name, row in named
        if row["median"] is None and row["finished"] >= FEW_FINISHED
    ]
    left_out = sum(int(row["left_out"]) for row in rows)
    if left_out:
        notes.append(f"{left_out:,} rows end before they start or have an end that can't be read, and are left out.")
    return notes


def _movement_notes(result: QueryResult, ir: NewVsReturningQueryIR) -> list[str]:
    rows = _cells(result)
    notes = []
    first = next((row for row in rows if row["first_in_data"]), None)
    if first is not None:
        notes.append(f"The data starts in the {ir.grain} of {first['period']}, so everyone there counts as new, and the next few {ir.grain}s still count some earlier ones as new.")
    unfinished = [row for row in rows if not row["complete"]]
    if unfinished:
        notes.append(f"The {ir.grain} of {unfinished[-1]['period']} is not over in the data, so more will return and fewer will be lost.")
    return notes


def shape_skill(result: QueryResult, ir: SkillQueryIR) -> QueryResult:
    if isinstance(ir, CompareGroupsQueryIR):
        return _compare_groups(result, ir)
    if isinstance(ir, CorrelationQueryIR):
        return _correlation(result, ir)
    if isinstance(ir, ConcentrationQueryIR):
        return _noted(result, _concentration_notes(result, ir))
    if isinstance(ir, RfmSegmentsQueryIR):
        return _noted(result, _segment_notes(result))
    if isinstance(ir, TimeBetweenQueryIR):
        return _noted(result, _time_notes(result, ir))
    if isinstance(ir, NewVsReturningQueryIR):
        return _noted(result, _movement_notes(result, ir))
    return result
