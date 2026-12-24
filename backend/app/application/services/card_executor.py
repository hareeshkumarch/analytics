import hashlib
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any

from app.application.ports.query import SnapshotQueryPort
from app.application.services.tool_definitions import MAX_ROWS_TO_MODEL
from app.application.services.tool_evidence import calculated_evidence, cell_number, method_notes, query_evidence
from app.application.services.card_spec import (
    ColumnKinds,
    as_moment,
    column_kinds,
    group_columns,
    is_chronological,
    query_columns,
    query_tables,
    table_kinds,
)
from app.application.services.card_kpi import HeadlineKpi
from app.application.services.charts import build_answer_charts, chart_from_dict
from app.application.services.semantic_metrics import (
    ROW_COUNT_FIELD,
    definition_filters,
    metric_parts,
    metric_specs,
    readable_expression,
    resolve_metric_refs,
)
from app.application.services.verification import restate_figure
from app.domain.cards import CardFigure, CardQuery, CardSpec, CellRef, DerivedValue, RowPick
from app.domain.column_types import ColumnKind
from app.domain.errors import CardRefusedError, DomainError, QueryValidationError
from app.domain.live import is_live
from app.domain.models import Answer
from app.domain.periods import RelativePeriod, describe_range, describe_unit
from app.domain.query_dates import DateRange, query_date_ranges, with_date_range
from app.domain.query_ir import (
    ComparePeriodsQueryIR,
    PercentilesQueryIR,
    QueryIR,
    SERIES_IRS,
    AnomaliesQueryIR,
    ForecastQueryIR,
    TrendQueryIR,
    parse_query_ir,
    query_ir_to_dict,
)
from app.domain.query_parts import MAX_QUERY_ROWS, FilterPredicate, QueryIRParseError
from app.domain.timezone import business_date

MAX_TABLE_ROWS = 5
MAX_LONE_TABLE_ROWS = 20
MAX_LABEL_CHARS = 80
MAX_REASON_CHARS = 300
NO_DATA = "No data"
NO_BASELINE = "n/a"
ASK_AGAIN = "Ask the question again to rebuild this card."
_KIND_TEXT: dict[ColumnKind, str] = {"number": "a number", "date": "a date", "boolean": "true or false", "text": "text"}
_PAIR_SIGNS = {"difference": "−", "ratio": "÷", "percent_change": "vs", "convert": "÷"}
_SPAN_TEXT = {"all": "total", "first": "total of the top {count}", "last": "total of the last {count}"}
_VAGUE_NAMES = frozenset({"total", "value", "result", "metric", "sum", "count", "average", "avg", "min", "max"})


@dataclass(frozen=True, slots=True)
class CardRun:
    result: dict[str, Any]
    result_hash: str
    duration_ms: int


def refused(reason: str) -> CardRefusedError:
    return CardRefusedError(f"Couldn't re-run: {reason}.", remediation=ASK_AGAIN)


def readable_name(identifier: str) -> str:
    words = " ".join(identifier.replace("_", " ").replace("-", " ").split())
    return f"{words[:1].upper()}{words[1:]}"


def period_text(value: Any, grain: str) -> str:
    try:
        return describe_unit(date.fromisoformat(str(value)[:10]), grain)
    except ValueError:
        return str(value)


@dataclass(frozen=True, slots=True)
class Source:
    evidence: dict[str, Any]
    ir: QueryIR | None = None
    query: CardQuery | None = None
    named: frozenset[str] = frozenset()

    @property
    def rows(self) -> list[list[Any]]:
        return list(self.evidence["rows"])

    def at(self, column: str) -> int:
        return int(self.evidence["columns"].index(column))


class CardExecution:
    def __init__(
        self,
        spec: CardSpec,
        snapshot: dict[str, Any],
        semantics: dict[str, Any],
        engine: SnapshotQueryPort,
        today: date,
        business_timezone: str,
    ) -> None:
        self.spec = spec
        self.snapshot = snapshot
        self.semantics = semantics
        self.engine = engine
        self.today = today
        self.business_timezone = business_timezone
        self.rolling = spec["dates"]["mode"] == "rolling"
        self.kinds = column_kinds(snapshot)
        self.names = {str(m.get("metric_id")): str(m.get("display_name") or "") for m in semantics.get("metrics") or []}
        self.sources: dict[str, Source] = {}
        self.derived = {item["key"]: item for item in spec["derived"]}
        self.without_baseline: set[str] = set()

    def query(
        self, key: str, requested: QueryIR, resolved: QueryIR, query: CardQuery | None = None, max_rows: int = MAX_ROWS_TO_MODEL
    ) -> Source:
        version = str(self.semantics.get("semantic_version_id") or "")
        result, sql = self.engine.run(self.snapshot, resolved, version, MAX_QUERY_ROWS, business_timezone=self.business_timezone)
        evidence = query_evidence(
            requested,
            resolved,
            result,
            sql,
            snapshot=self.snapshot,
            semantics=self.semantics,
            business_timezone=self.business_timezone,
            max_rows=max_rows,
            limit_requested=query is None or "limit" in query["ir"],
        )
        return Source({**evidence, "key": key}, resolved, query, frozenset([requested.period.kind] if requested.period else []))

    def imported_on(self) -> date | None:
        created = None if is_live(self.snapshot) else self.snapshot.get("created_at")
        return business_date(as_moment(created), self.business_timezone) if created else None

    def cell(self, ref: CellRef) -> tuple[Decimal | None, str | None]:
        source, column = self.sources.get(ref["source"]), str(ref["column"])
        if source is None:
            return None, None
        row = next(iter(self.pick_rows(source, column, ref["row"])), None)
        value = cell_number(source.rows[row][source.at(column)]) if row is not None else None
        return value, str(source.evidence["evidence_id"])

    def label_of(self, ref: CellRef) -> str:
        derived = self.derived.get(ref["source"])
        return self._derived_label(derived)[0] if derived else self._column_label(self.sources[ref["source"]], str(ref["column"]))

    def rebind(self, requested: QueryIR) -> QueryIR:
        for table in query_tables(requested):
            if table not in self.kinds:
                raise refused(f"table `{table}` is no longer in this dataset")
        try:
            resolved, _ = resolve_metric_refs(requested, self.semantics)
        except QueryIRParseError as exc:
            lost = next((m.metric_id for m in metric_specs(requested) if m.metric_id and m.metric_id not in self.names), None)
            reason = self._missing_column(self.spec["columns"]) or (
                f"the definition `{lost}` is no longer approved for this dataset" if lost else str(exc).rstrip(".")
            )
            raise refused(reason) from exc
        used: ColumnKinds = {}
        for table, column in query_columns(resolved, self.kinds):
            pinned = self.spec["columns"].get(table, {}).get(column)
            used.setdefault(table, {})[column] = pinned or self.kinds[table].get(column, "text")
        problem = self._missing_column(used) or self._changed_column(used)
        if problem is not None:
            raise refused(problem)
        return resolved

    def _missing_column(self, columns: ColumnKinds) -> str | None:
        gone = ((table, column) for table, names in columns.items() for column in names if column not in self.kinds.get(table, {}))
        return next((f"column `{column}` is no longer in `{table}`" for table, column in gone), None)

    def _changed_column(self, columns: ColumnKinds) -> str | None:
        for table, names in columns.items():
            for column, kind in names.items():
                now = self.kinds[table][column]
                if now != kind:
                    return f"column `{column}` in `{table}` was {_KIND_TEXT[kind]} and is now {_KIND_TEXT[now]}"
        return None

    def _keeps_purpose(self, purpose: str, named: frozenset[str]) -> bool:
        return bool(purpose) and (not named or (not self.rolling and named == {"fixed"}))

    def _named_by(self, derived: DerivedValue) -> frozenset[str]:
        return frozenset(kind for ref in derived["inputs"] if (source := self.sources.get(ref["source"])) for kind in source.named)

    def with_purpose(self, ir: QueryIR, dates: Sequence[DateRange]) -> QueryIR:
        if self._keeps_purpose(ir.purpose, frozenset([ir.period.kind] if ir.period else [])):
            return ir
        name = self.metric_label(ir) if metric_specs(ir) else readable_name(query_tables(ir)[0])
        if isinstance(ir, SERIES_IRS):
            return replace(ir, purpose=f"{name} by {ir.grain}")
        groups = ", ".join(readable_name(g).lower() for g in group_columns(ir))
        title = f"{name} by {groups}" if groups else name
        spans = " against ".join(describe_range(r.start, r.end) for r in dates if r.start and r.end)
        return replace(ir, purpose=f"{title}, {spans}" if spans else title)

    def pick_rows(self, source: Source, column: str | None, pick: RowPick) -> list[int]:
        total = len(source.rows)
        by, index, count = pick["by"], pick.get("index", 0), pick.get("count", 0)
        if by == "all":
            return list(range(total))
        if by == "first":
            return list(range(min(count, total)))
        if by == "last":
            return list(range(max(0, total - count), total))
        if by in ("index", "end"):
            row = index if by == "index" else total - 1 - index
            return [row] if 0 <= row < total else []
        if by == "label":
            wanted = [(source.at(name), value) for name, value in pick.get("labels", {}).items()]
            return [i for i, row in enumerate(source.rows) if all(row[at] == value for at, value in wanted)][:1]
        values = [(number, i) for i, row in enumerate(source.rows) if (number := cell_number(row[source.at(str(column))])) is not None]
        return [(max if by == "max" else min)(values)[1]] if values else []

    def _input_cells(self, ref: CellRef) -> list[dict[str, Any]]:
        source, column = self.sources.get(ref["source"]), str(ref["column"])
        if source is None:
            return []
        return [
            {"evidence_id": source.evidence["evidence_id"], "row": row, "column": column, "value": str(number)}
            for row in self.pick_rows(source, column, ref["row"])
            if (number := cell_number(source.rows[row][source.at(column)])) is not None
        ]

    def derive(self, derived: DerivedValue) -> None:
        cells = [self._input_cells(ref) for ref in derived["inputs"]]
        if not all(cells):
            return
        named = self._named_by(derived)
        purpose = derived["purpose"] if self._keeps_purpose(derived["purpose"], named) else ""
        try:
            evidence = calculated_evidence(
                derived["operation"], [c for group in cells for c in group], purpose=purpose, snapshot_id=self.snapshot.get("snapshot_id")
            )
        except (DivisionByZero, InvalidOperation):
            self.without_baseline.add(derived["key"])
            return
        self.sources[derived["key"]] = Source({**evidence, "key": derived["key"]}, named=named)

    def metric_label(self, ir: QueryIR, alias: str = "") -> str:
        spec = next((m for m in metric_specs(ir) if not alias or m.alias == alias), None)
        if spec is None:
            return readable_name(alias)
        if self.names.get(spec.metric_id):
            return self.names[spec.metric_id]
        if spec.alias.lower() in _VAGUE_NAMES:
            return readable_name(f"{spec.alias} {query_tables(ir)[0] if spec.field_id == ROW_COUNT_FIELD else spec.field_id}")
        return readable_name(spec.alias)

    def _ranges(self, source: Source) -> list[tuple[DateRange, str]]:
        assert source.ir is not None and source.query is not None
        labels = {(s["target"], s["lower"], s["upper"]): str(s["period"]["label"]) for s in source.query["dates"]} if self.rolling else {}
        found = query_date_ranges(source.ir, table_kinds(source.ir, self.kinds))[0]
        return [
            (r, labels.get((r.target, r.lower, r.upper)) or (describe_range(r.start, r.end) if r.start and r.end else "")) for r in found
        ]

    def _period_label(self, source: Source, target: str) -> str:
        return next((label for r, label in self._ranges(source) if r.target == target), "")

    def _column_label(self, source: Source, column: str) -> str:
        ir = source.ir
        if isinstance(ir, ComparePeriodsQueryIR) and column in ("current_value", "previous_value"):
            name = self.metric_label(ir)
            return name if column == "current_value" else f"{name}, {self._period_label(source, 'previous')}"
        if isinstance(ir, (ForecastQueryIR, AnomaliesQueryIR)):
            extra = {"forecast": "forecast", "lower": "forecast low", "upper": "forecast high", "expected": "expected"}.get(column)
            return f"{self.metric_label(ir)}, {extra}" if extra else self.metric_label(ir)
        if isinstance(ir, TrendQueryIR):
            changed = f"change from the {ir.grain} before"
            extra = {"moving_average": f"{ir.window}-{ir.grain} average", "change": changed, "growth": changed, "running_total": "running total"}.get(column)
            return f"{self.metric_label(ir)}, {extra}" if extra else self.metric_label(ir)
        if isinstance(ir, PercentilesQueryIR) and column.startswith("p"):
            return readable_name(f"{column} of {ir.field_id}")
        return self.metric_label(ir, column) if ir is not None else readable_name(column)

    def row_label(self, source: Source, row: int) -> str:
        ir = source.ir
        if ir is None:
            return ""
        columns = [g for g in group_columns(ir) if g in source.evidence["columns"]]
        values = [source.rows[row][source.at(g)] for g in columns]
        if values and is_chronological(ir, self.kinds):
            return period_text(values[0], getattr(ir, "grain", "day"))
        return ", ".join("(blank)" if v in (None, "") else str(v) for v in values)

    def _derived_label(self, derived: DerivedValue) -> tuple[str, str]:
        operation, inputs = derived["operation"], derived["inputs"]
        purpose = derived["purpose"] if self._keeps_purpose(derived["purpose"], self._named_by(derived)) else ""
        fallback = ((purpose or readable_name(operation))[:MAX_LABEL_CHARS], "")
        sources = [self.sources.get(ref["source"]) for ref in inputs]
        first, last = sources[0], sources[-1]
        if first is None or last is None or first.ir is None or last.ir is None:
            return fallback
        if operation == "sum":
            pick = inputs[0]["row"]
            if len(inputs) > 1 or pick["by"] not in _SPAN_TEXT:
                return fallback
            return self._column_label(first, str(inputs[0]["column"])), _SPAN_TEXT[pick["by"]].format(count=pick.get("count"))
        change = operation in ("difference", "percent_change")
        if change and [ref["column"] for ref in inputs] == ["current_value", "previous_value"]:
            return "Change", f"vs {self._period_label(last, 'previous')}"
        if inputs[0]["source"] == inputs[1]["source"]:
            rows = [self.pick_rows(first, ref["column"], ref["row"]) for ref in inputs]
            if not all(rows) or rows[0] == rows[1]:
                return fallback
            labels = [self.row_label(first, picked[0]) for picked in rows]
            name = "Change" if change and is_chronological(first.ir, self.kinds) else readable_name(operation)
            return name, f" {_PAIR_SIGNS[operation]} ".join(labels)
        earlier = self._period_label(last, "filters")
        if change and earlier and earlier != self._period_label(first, "filters"):
            return "Change", f"vs {earlier}"
        return fallback

    def figure(self, figure: CardFigure) -> dict[str, Any]:
        source, column = self.sources.get(figure["source"]), figure["column"]
        derived = self.derived.get(figure["source"])
        row: int | None = None
        value: Decimal | None = None
        label, detail = self._derived_label(derived) if derived else ("", "")
        if source is not None and column is None:
            assert source.ir is not None
            value = Decimal(int(source.evidence["row_count"]))
            label = readable_name(next(iter(group_columns(source.ir)), query_tables(source.ir)[0]))
        elif source is not None:
            row = next(iter(self.pick_rows(source, column, figure["row"])), None)
            value = cell_number(source.rows[row][source.at(str(column))]) if row is not None else None
            if derived is None:
                label = self._column_label(source, str(column))
                wanted = ", ".join(str(v) for v in figure["row"].get("labels", {}).values())
                detail = self.row_label(source, row) if row is not None else wanted
                detail += {"max": ", the highest", "min": ", the lowest"}.get(figure["row"]["by"], "")
        shown = None if value is None else value * figure["factor"]
        missing = NO_BASELINE if figure["source"] in self.without_baseline else NO_DATA
        return {
            "label": label,
            "detail": detail,
            "text": missing if shown is None else restate_figure(figure["style"], shown, signed=figure["signed"], power=figure.get("power", 0)),
            "value": None if shown is None else float(shown),
            "percent": figure["style"].endswith("%"),
            "change": figure["signed"],
            "evidence_id": source.evidence["evidence_id"] if source else None,
            "row": row,
            "column": column,
        }

    def table(self, key: str) -> dict[str, Any]:
        evidence, spec = self.sources[key].evidence, self.spec
        alone = not (spec["headline"] or spec["figures"] or spec["charts"]) and len(spec["tables"]) == 1
        return {
            "title": evidence["purpose"],
            "columns": evidence["columns"],
            "rows": evidence["rows"][: MAX_LONE_TABLE_ROWS if alone else MAX_TABLE_ROWS],
            "row_count": evidence["row_count"],
            "currencies": evidence["currencies"],
            "percent_columns": evidence["percent_columns"],
            "evidence_id": evidence["evidence_id"],
        }

    def main_query(self) -> str:
        key = self.spec["headline"]["source"] if self.spec["headline"] else self.spec["queries"][0]["key"]
        while key in self.derived:
            key = self.derived[key]["inputs"][0]["source"]
        return key

    def periods(self) -> list[dict[str, Any]]:
        return [
            {
                "role": "previous" if r.target == "previous" else "current",
                "label": label,
                "text": describe_range(r.start, r.end) if r.start and r.end else "",
                "start": r.start.isoformat() if r.start else None,
                "end": r.end.isoformat() if r.end else None,
            }
            for r, label in self._ranges(self.sources[self.main_query()])
        ]

    def definitions(self) -> dict[str, dict[str, str]]:
        used = {m for source in self.sources.values() for m in source.evidence.get("metric_ids") or []}
        return {
            str(d["metric_id"]): {
                "name": str(d.get("display_name") or d["metric_id"]),
                "expression": readable_expression(*metric_parts(d), definition_filters(d)),
            }
            for d in self.semantics.get("metrics") or []
            if d.get("metric_id") in used
        }

    def stale_data_note(self, data_ends: date | None) -> list[str]:
        imported = self.imported_on()
        asked = next((p for p in self.periods() if p["role"] == "current" and p["end"]), None)
        if asked is None:
            return []
        wanted, period = min(date.fromisoformat(asked["end"]), self.today), asked["text"] or asked["label"]
        if data_ends and (wanted - data_ends).days > 1:
            part = "" if asked["start"] and data_ends.isoformat() < asked["start"] else "all of "
            return [f"The data ends on {describe_range(data_ends, data_ends)}, so it doesn't cover {part}{period}."]
        if self.rolling and imported and wanted > imported:
            return [f"The data was imported on {describe_range(imported, imported)}, so it may not cover all of {period}."]
        return []


def _canonical(value: Any) -> Any:
    return format(value, ".12g") if isinstance(value, float) else value


def same_rows(one: dict[str, Any], other: dict[str, Any]) -> bool:
    def content(evidence: dict[str, Any]) -> tuple[list[str], list[str]]:
        return evidence["columns"], sorted(json.dumps([_canonical(value) for value in row], default=str) for row in evidence["rows"])

    return content(one) == content(other)


def _result_hash(sources: dict[str, Source]) -> str:
    content = {
        key: [s.evidence["columns"], [[_canonical(v) for v in row] for row in s.rows], s.evidence["row_count"], s.evidence["truncated"]]
        for key, s in sources.items()
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _definition_changes(before: dict[str, Any], now: dict[str, dict[str, str]]) -> list[str]:
    return [
        f"{definition['name']} is now {definition['expression']}; it was {before[metric_id]['expression']}."
        for metric_id, definition in now.items()
        if metric_id in before and before[metric_id]["expression"] != definition["expression"]
    ]


def _on_calendar(query: CardQuery, today: date) -> QueryIR:
    ir = parse_query_ir(query["ir"])
    for slot in query["dates"]:
        start, end = RelativePeriod.from_dict(slot["period"]).resolve(today)
        ir = with_date_range(ir, DateRange(slot["target"], start, end, slot["lower"], slot["upper"]))
    return ir


def fix_dates(spec: CardSpec, today: date) -> CardSpec:
    queries: list[CardQuery] = []
    dated: set[str] = set()
    for query in spec["queries"]:
        held = query_ir_to_dict(_on_calendar(query, today))
        if held.get("period"):
            dated.add(query["key"])
        ir = {**{key: held[key] for key in query["ir"]}, "purpose": "" if held.get("period") else held["purpose"]}
        queries.append({"key": query["key"], "ir": ir, "dates": query["dates"]})
    derived: list[DerivedValue] = []
    for item in spec["derived"]:
        if any(cell["source"] in dated for cell in item["inputs"]):
            dated.add(item["key"])
        derived.append({**item, "purpose": "" if item["key"] in dated else item["purpose"]})
    return {**spec, "queries": queries, "derived": derived, "dates": {**spec["dates"], "mode": "fixed"}}


def card_markdown(result: dict[str, Any]) -> str:

    def line(figure: dict[str, Any], span: str = "") -> str:
        name = ", ".join(part for part in (figure["label"], figure["detail"], span) if part)
        cited = f" [{figure['evidence_id']}]" if figure["evidence_id"] else ""
        return f"{name}: **{figure['text']}**{cited}"

    span = next((p["text"] for p in result["periods"] if p["role"] == "current"), "")
    parts = [line(result["headline"], span)] if result["headline"] else [span] if span else []
    compared = (result.get("kpi") or {}).get("previous")
    parts += [f"{result['kpi']['summary']} [{compared['evidence_id']}]"] if compared else []
    figures = [figure for figure in result["figures"] if not figure.get("in_kpi")]
    parts += ["\n".join(f"- {line(figure)}" for figure in figures)] if figures else []
    for table in result["tables"]:
        rows = [table["columns"], ["---"] * len(table["columns"]), *table["rows"]]
        lines = ["| " + " | ".join("" if cell is None else str(cell) for cell in row) + " |" for row in rows]
        parts.append(f"### {table['title']}\n\n" + "\n".join(lines) + f"\n\n{table['row_count']} rows [{table['evidence_id']}]")
    return "\n\n".join(parts)


def card_answer(run_id: str, result: dict[str, Any]) -> Answer:
    return Answer(
        answer_id=result["result_id"],
        run_id=run_id,
        summary_markdown=card_markdown(result),
        claims=(),
        charts=tuple(chart_from_dict(chart) for chart in result["charts"]),
        limitations=tuple(result["notes"]),
        snapshot_id=result["snapshot_id"],
        semantic_version_id=result["semantic_version_id"],
        created_at=as_moment(result["executed_at"]),
    )


def execute_card(
    spec: CardSpec,
    snapshot: dict[str, Any],
    semantics: dict[str, Any] | None,
    engine: SnapshotQueryPort,
    *,
    today: date,
    business_timezone: str,
    previous_definitions: dict[str, Any] | None = None,
    extra_filters: Sequence[FilterPredicate] = (),
    clock: Callable[[], float] = time.monotonic,
) -> CardRun:
    started = clock()
    if snapshot.get("unavailable_tables"):
        missing = ", ".join(snapshot["unavailable_tables"])
        raise refused(f"this dataset is missing files for {missing} after a restore; re-import it on the Data page")
    execution = CardExecution(spec, snapshot, semantics or {}, engine, today, business_timezone)
    unfiltered: list[str] = []
    for query in spec["queries"]:
        requested = _on_calendar(query, today) if execution.rolling else parse_query_ir(query["ir"])
        known = table_kinds(requested, execution.kinds)
        requested = execution.with_purpose(requested, query_date_ranges(requested, known)[0])
        applied = tuple(f for f in extra_filters if f.field_id in known)
        if len(applied) < len(extra_filters):
            unfiltered.append(query["key"])
        requested = replace(requested, filters=(*requested.filters, *applied))
        resolved = execution.rebind(requested)
        try:
            execution.sources[query["key"]] = execution.query(query["key"], requested, resolved, query)
        except QueryValidationError as exc:
            raise refused(str(exc).rstrip(".")) from exc
        except DomainError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise refused(f"a query failed: {' '.join(str(exc).split())}"[:MAX_REASON_CHARS].rstrip(".")) from exc
    for derived in spec["derived"]:
        execution.derive(derived)
    comparison = HeadlineKpi(execution)
    kpi = comparison.build()
    charted = [execution.sources[key].evidence for key in spec["charts"]]
    definitions = execution.definitions()
    shown = [source.evidence for source in execution.sources.values()]
    result_json = {
        "as_of": today.isoformat(),
        "semantic_version_id": str((semantics or {}).get("semantic_version_id") or ""),
        "headline": execution.figure(spec["headline"]) if spec["headline"] else None,
        "kpi": kpi,
        "figures": [{**execution.figure(item), "in_kpi": comparison.tells(item)} for item in spec["figures"]],
        "charts": [asdict(chart) for chart in build_answer_charts(charted, {str(e["evidence_id"]) for e in charted})],
        "tables": [execution.table(key) for key in spec["tables"]],
        "periods": execution.periods(),
        "definitions": definitions,
        "notes": [
            *execution.stale_data_note(comparison.data_ends),
            *method_notes(shown, {str(e["evidence_id"]) for e in shown}),
            *_definition_changes(previous_definitions or {}, definitions),
        ],
        "unfiltered": unfiltered,
        "evidence": shown,
    }
    return CardRun(
        json.loads(json.dumps(result_json, default=str)), _result_hash(execution.sources), int((clock() - started) * 1000)
    )
