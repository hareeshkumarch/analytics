from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any

from app.application.ports.query import QueryResult, SnapshotQueryPort
from app.application.services.tool_evidence import column_details
from app.domain.errors import DomainError
from app.domain.query_ir import AggregateQueryIR, QueryIR
from app.domain.query_parts import AggregateFunction, AggregateMetricSpec

MAX_MIX_GROUPS = 6
MAX_SPLIT_VALUES = 8
MAX_SPLIT_COLUMNS = 4
MIN_SPLIT_ROWS = 20
ROWS = "__rows"
TEXT_TYPES = frozenset({"string", "large_string"})


def _number(value: Any) -> Decimal | None:
    try:
        return None if value is None or isinstance(value, bool) else Decimal(str(value))
    except InvalidOperation:
        return None


def _splits(snapshot: dict[str, Any], ir: AggregateQueryIR) -> list[str]:
    fixed = {predicate.field_id for predicate in ir.filters} | set(ir.group_by)
    return [
        name
        for name, detail in column_details(snapshot, ir.table_id).items()
        if "." not in name and name not in fixed and str(detail.get("type")) in TEXT_TYPES and not detail.get("leading_zero_id")
    ][:MAX_SPLIT_COLUMNS]


def _leader(rates: dict[str, Decimal]) -> str:
    ordered = sorted(rates.items(), key=lambda item: item[1], reverse=True)
    return ordered[0][0] if len(ordered) > 1 and ordered[0][1] > ordered[1][1] else ""


def _reversal(rows: list[tuple[Any, ...]], leader: str) -> tuple[str, list[str]] | None:
    cells: dict[str, dict[str, tuple[Decimal, Decimal]]] = {}
    for group, split, rate, count in rows:
        value, weight = _number(rate), _number(count)
        if value is not None and weight is not None and group is not None and split is not None:
            cells.setdefault(str(split), {})[str(group)] = (value, weight)
    full = {split: groups for split, groups in cells.items() if leader in groups and len(groups) > 1 and min(w for _, w in groups.values()) >= MIN_SPLIT_ROWS}
    if len(full) < 2:
        return None
    winners = {_leader({group: value for group, (value, _) in groups.items()}) for groups in full.values()}
    if len(winners) != 1 or "" in winners or leader in winners:
        return None
    winner = winners.pop()
    parts = [f"{split}: {winner} {groups[winner][0]:.3g} against {leader} {groups[leader][0]:.3g}" for split, groups in sorted(full.items())]
    return winner, parts


def mix_caution(
    engine: SnapshotQueryPort,
    snapshot: dict[str, Any],
    ir: QueryIR,
    result: QueryResult,
    semantic_version_id: str,
    timeout_seconds: int,
    business_timezone: str,
) -> str:
    if not isinstance(ir, AggregateQueryIR) or len(ir.group_by) != 1 or ir.lookups or not 2 <= result.row_count <= MAX_MIX_GROUPS:
        return ""
    rates = [metric for metric in ir.metrics if metric.func == AggregateFunction.AVG and metric.alias in result.columns]
    group = ir.group_by[0]
    if not rates or group not in result.columns:
        return ""
    at = result.columns.index(group)
    for metric in rates:
        column = result.columns.index(metric.alias)
        leader = _leader({str(row[at]): value for row in result.rows if (value := _number(row[column])) is not None})
        if not leader:
            continue
        for split in _splits(snapshot, ir):
            probe = replace(
                ir,
                group_by=(group, split),
                metrics=(metric, AggregateMetricSpec(ROWS, AggregateFunction.COUNT, "*")),
                order_by=(),
                limit=MAX_MIX_GROUPS * MAX_SPLIT_VALUES + 1,
            )
            try:
                found, _ = engine.run(snapshot, probe, semantic_version_id, probe.limit, timeout_seconds=timeout_seconds, business_timezone=business_timezone)
            except DomainError:
                continue
            if found.truncated or found.row_count > MAX_MIX_GROUPS * MAX_SPLIT_VALUES:
                continue
            order = [found.columns.index(name) for name in (group, split, metric.alias, ROWS)]
            reversal = _reversal([tuple(row[i] for i in order) for row in found.rows], leader)
            if reversal:
                winner, parts = reversal
                return (
                    f"Mix effect: {leader} has the higher {metric.alias} overall, but {winner} is higher within every {split} value "
                    f"({'; '.join(parts)}). The {group} values hold different mixes of {split}, so the overall comparison alone misleads: "
                    f"compare them within {split}, say which is higher there, and explain why the overall figure points the other way."
                )
    return ""
