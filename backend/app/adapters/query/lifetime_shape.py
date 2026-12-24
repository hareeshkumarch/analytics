from typing import Any

from app.adapters.query.lifetime_sql import FEWEST_FOLLOWED
from app.adapters.query.result_rows import cells, with_rows
from app.application.ports.query import QueryResult
from app.domain.significance import CONFIDENCE, t_critical
from app.domain.skill_ir import LifetimeValueQueryIR


def lifetime_rows(result: QueryResult, ir: LifetimeValueQueryIR) -> QueryResult:
    found = cells(result)
    group = ir.group_by[0] if ir.group_by else ""
    in_period = f"{ir.metric.alias}_in_period"
    rows = []
    for row in found:
        reach = t_critical(1 - CONFIDENCE, row["followed"] - 1) * row["error"]
        rows.append(
            (
                *((row[group],) if group else ()),
                row["periods_followed"],
                row["followed"],
                row["everyone"],
                row[in_period],
                row["value_so_far"],
                row["value_so_far"] - reach,
                row["value_so_far"] + reach,
                *(row[name] for name in result.columns if name == "unreadable_dates"),
            )
        )
    unread = tuple(name for name in result.columns if name == "unreadable_dates")
    columns = (*((group,) if group else ()), "periods_followed", "followed", "everyone", in_period, "value_so_far", "lower", "upper", *unread)
    return with_rows(result, columns, rows, _lifetime_notes(found, ir, group))


def _lifetime_notes(rows: list[dict[str, Any]], ir: LifetimeValueQueryIR, group: str) -> list[str]:
    if not rows:
        return [f"Fewer than {FEWEST_FOLLOWED} {ir.entity_field} values have been followed for a whole {ir.grain}, too few to say what one is worth."]
    longest = {row[group] if group else "": row["periods_followed"] for row in rows}
    notes = [
        f"{f'{name}: ' if group else ''}only the first {reached} {ir.grain}s can be told; fewer than {FEWEST_FOLLOWED} have been followed for longer."
        for name, reached in longest.items()
        if reached < ir.periods
    ]
    if rows[0]["first_day"] == rows[0]["data_start"]:
        notes.append(
            f"The data starts on {rows[0]['data_start']}, so some of the first ones were customers before that, and their later {ir.grain}s are taken for their first. "
            f"Counting only those who started a few {ir.grain}s after that leaves them out."
        )
    return notes
