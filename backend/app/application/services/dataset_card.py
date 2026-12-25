import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.application.ports.query import SnapshotQueryPort
from app.application.services.run_data_gate import RunAccessDenied
from app.application.services.semantic_metrics import (
    MetricDefinitionError,
    definition_filters,
    metric_parts,
    readable_expression,
)
from app.domain.live import is_live
from app.domain.timezone import business_date

CARD_CHARS = 18_000
LIVE_NOTE = (
    "This dataset is read live: every query reads the database at that moment, so two queries can differ slightly if rows arrive between them. "
    "Take figures that must add up to each other from one query."
)
_KINDS = (
    ("timestamp", "date and time"),
    ("date", "date"),
    ("bool", "true or false"),
    ("int", "whole number"),
    ("uint", "whole number"),
    ("decimal", "number"),
    ("float", "number"),
    ("double", "number"),
    ("string", "text"),
    ("large_string", "text"),
    ("dictionary", "text"),
)


@dataclass(frozen=True, slots=True)
class DatasetCard:
    text: str
    lists_every_column: bool = True


def _quoted(value: Any) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _kind(arrow_type: Any) -> str:
    name = str(arrow_type or "")
    return next((label for prefix, label in _KINDS if name.startswith(prefix)), name or "unknown type")


def _column(column: dict[str, Any], facts: dict[str, str]) -> str:
    parts = [_kind(column.get("type"))]
    if column.get("currency"):
        parts.append(f"in {column['currency']}")
    if column.get("leading_zero_id"):
        parts.append("an identifier with leading zeros")
    if facts.get(str(column["name"])):
        parts.append(facts[str(column["name"])])
    note = f". {column['note']}" if column.get("note") else ""
    return f"- {_quoted(column['name'])}: {', '.join(parts)}{note}"


def _metric(metric: dict[str, Any]) -> str:
    try:
        calculation = readable_expression(*metric_parts(metric), definition_filters(metric))
    except MetricDefinitionError:
        calculation = str(metric.get("expression") or "")
    currency = f", in {metric['currency']}" if metric.get("currency") else ""
    return f"- {_quoted(metric.get('metric_id'))}: {_quoted(metric.get('display_name'))} = {calculation}, table {_quoted(metric.get('grain'))}{currency}"


def _counted(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def _heading(table: dict[str, Any], copies: int = 0) -> str:
    rows, columns = int(table.get("row_count") or 0), len(table.get("columns", []))
    counted = f"about {_counted(rows, 'row')}" if "row_count_estimated" in table else _counted(rows, "row")
    copied = f" ({copies:,} {'is an exact copy' if copies == 1 else 'are exact copies'} of another row)" if copies else ""
    return f"Table {_quoted(table['name'])}, {counted}{copied}, {_counted(columns, 'column')}"


def _copies(engine: SnapshotQueryPort, snapshot: dict[str, Any], table: dict[str, Any]) -> int:
    try:
        return engine.copied_rows(snapshot, str(table["name"]))
    except RunAccessDenied:
        raise
    except Exception:  # noqa: BLE001
        return 0


def _facts(engine: SnapshotQueryPort, snapshot: dict[str, Any], table: dict[str, Any]) -> dict[str, str]:
    try:
        return engine.column_facts(snapshot, str(table["name"]))
    except RunAccessDenied:
        raise
    except Exception:  # noqa: BLE001
        return {}


def dataset_card(
    snapshot: dict[str, Any] | None,
    semantics: dict[str, Any] | None,
    engine: SnapshotQueryPort,
    business_timezone: str,
) -> DatasetCard:
    today = business_date(datetime.now(timezone.utc), business_timezone)
    opening = f"Today is {today:%A}, {today.isoformat()} (time zone {business_timezone})."
    tables = (snapshot or {}).get("table_details") or []
    if not snapshot or not tables:
        return _card([opening, "No dataset is selected, so there is nothing to query. One is added on the Data page and picked next to the question box."])

    if len(tables) > 1:
        opening = f"{opening}\nThe dataset has {len(tables)} tables."
    if is_live(snapshot):
        opening = f"{opening}\n{LIVE_NOTE}"
    metrics = (semantics or {}).get("metrics") or []
    agreed = "Metrics the business agreed on" if (semantics or {}).get("approved") else "Suggested metrics, not confirmed by the person yet"
    notes = [str(n) for n in snapshot.get("dataset_notes") or [] if str(n).strip()]
    closing = ["Notes the person confirmed about this data:", *(f"- {_quoted(note)}" for note in notes)] if notes else []
    metric_lines = [f"{agreed} (metric_id: name = calculation):", *(_metric(m) for m in metrics)] if metrics else []

    copies = {str(table["name"]): _copies(engine, snapshot, table) for table in tables}
    full: list[str] = []
    for table in tables:
        facts = _facts(engine, snapshot, table)
        full += [f"{_heading(table, copies[str(table['name'])])}:", *(_column(c, facts) for c in table.get("columns", []))]
    names_only = [
        f"{_heading(table, copies[str(table['name'])])}: " + ", ".join(f"{_quoted(c['name'])} {_kind(c.get('type'))}" for c in table.get("columns", []))
        for table in tables
    ]
    for columns in (full, names_only):
        card = _card([opening, *columns, *metric_lines, *closing])
        if len(card.text) <= CARD_CHARS:
            return card
    left_out = "There are too many columns to list here: call inspect_schema with a table_id to see a table's columns and the metrics."
    return _card([opening, *(_heading(table, copies[str(table["name"])]) for table in tables), left_out, *closing], lists_every_column=False)


def _card(lines: list[str], *, lists_every_column: bool = True) -> DatasetCard:
    body = "\n".join(lines).replace("<", "\\u003c")
    return DatasetCard(f"<dataset>\n{body}\n</dataset>", lists_every_column)
