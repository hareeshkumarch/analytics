import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from app.application.services.tool_definitions import CALCULATED_PREFIX
from app.application.services.tool_evidence import cell_number
from app.application.services.charts import build_answer_charts
from app.application.services.semantic_metrics import ROW_COUNT_FIELD, metric_specs, resolve_metric_refs
from app.application.services.text_scan import evidence_ids_in
from app.application.services.verification import Match, StatedFigure, cited_figures, figure_match, headline_figure, stated_figure
from app.domain.cards import PART_SEPARATOR, CardFigure, CardQuery, CardSpec, CellRef, DateSlot, DerivedValue, RowPick
from app.domain.column_types import ColumnKind, column_kind
from app.domain.periods import (
    PeriodCandidate,
    RelativePeriod,
    TimeFrame,
    match_comparison,
    match_period,
    matching_comparison,
)
from app.domain.query_dates import DateRange, query_date_ranges
from app.domain.query_ir import (
    AggregateQueryIR,
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    DetailQueryIR,
    QueryIR,
    ReconciliationLookupQueryIR,
    SERIES_IRS,
    parse_query_ir,
)
from app.domain.query_parts import MAX_QUERY_ROWS, QueryIRParseError
from app.domain.skill_ir import CompareGroupsQueryIR
from app.domain.skills import SKILLS, key_columns
from app.domain.timezone import business_date

MAX_FIGURES = 4
MAX_TABLES = 2
MIN_ROWS_FOR_EXTREME = 3
CHANGE_COLUMNS = frozenset({"change", "growth", "change_on_year", "growth_on_year", "difference", "relative_difference"})
CHANGE_OPERATIONS = frozenset({f"{CALCULATED_PREFIX}difference", f"{CALCULATED_PREFIX}percent_change"})
CURRENCY_SIGNS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}

_COLUMN_FIELDS = (
    "date_field",
    "end_date_field",
    "field_id",
    "dimension_field",
    "entity_field",
    "step_field",
    "group_field",
    "order_field",
    "basket_field",
    "item_field",
)

ColumnKinds = dict[str, dict[str, ColumnKind]]


class NotRepeatableError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class _Contents:
    headline: CardFigure | None
    figures: list[CardFigure]
    charts: list[str]
    tables: list[str]


def part_evidence_id(part: str) -> str:
    return part.partition(PART_SEPARATOR)[0]


def number_style(value: Decimal | None, currency: str = "") -> str:
    whole = value is None or abs(value) >= 100 or value == value.to_integral_value()
    return CURRENCY_SIGNS.get(currency, f"{currency} " if currency else "") + ("1,234" if whole else "1.23")


def column_kinds(snapshot: dict[str, Any]) -> ColumnKinds:
    return {
        str(table["name"]): {str(c["name"]): column_kind(str(c.get("type") or "")) for c in table.get("columns") or []}
        for table in snapshot.get("table_details") or []
    }


def query_tables(ir: QueryIR) -> tuple[str, ...]:
    return (ir.left_table_id, ir.right_table_id) if isinstance(ir, ReconciliationLookupQueryIR) else (ir.table_id,)


def query_columns(ir: QueryIR, kinds: ColumnKinds) -> list[tuple[str, str]]:
    filtered = [f.field_id for f in ir.filters]
    if isinstance(ir, ReconciliationLookupQueryIR):
        left, right = kinds.get(ir.left_table_id, {}), kinds.get(ir.right_table_id, {})
        return [
            *((ir.left_table_id, c) for c in (ir.left_key, ir.left_amount_field, *(f for f in filtered if f in left or f not in right))),
            *((ir.right_table_id, c) for c in (ir.right_key, ir.right_amount_field, *(f for f in filtered if f in right))),
        ]
    named = [getattr(ir, name, "") for name in _COLUMN_FIELDS]
    if isinstance(ir, CompareGroupsQueryIR):
        filtered += [f.field_id for f in ir.success]
    listed = [*getattr(ir, "group_by", ()), *getattr(ir, "select_fields", ())]
    ordered = [o.field_id for o in ir.order_by] if isinstance(ir, DetailQueryIR) else []
    measured = [m.field_id for m in metric_specs(ir) if m.field_id != ROW_COUNT_FIELD]
    return [(ir.table_id, c) for c in dict.fromkeys([*named, *listed, *ordered, *measured, *filtered]) if c]


def table_kinds(ir: QueryIR, kinds: ColumnKinds) -> dict[str, ColumnKind]:
    return {column: kind for table in query_tables(ir) for column, kind in kinds.get(table, {}).items()}


def group_columns(ir: QueryIR) -> tuple[str, ...]:
    if isinstance(ir, SERIES_IRS):
        return ("period",)
    if isinstance(ir, ContributionBreakdownQueryIR):
        return (ir.dimension_field,)
    if isinstance(ir, ReconciliationLookupQueryIR):
        return ("match_key",)
    if ir.operation in SKILLS:
        return key_columns(ir)
    if ir.operation == "outliers":
        return ("group_value",) if ir.group_by else ()
    if ir.operation == "cohort_retention":
        return ("cohort", "period_number")
    if ir.operation == "funnel":
        return ("step_number", "step")
    return tuple(getattr(ir, "group_by", ()))


def is_chronological(ir: QueryIR, kinds: ColumnKinds) -> bool:
    if isinstance(ir, SERIES_IRS):
        return True
    if not isinstance(ir, AggregateQueryIR) or len(ir.group_by) != 1:
        return False
    column = ir.group_by[0]
    ascending = not ir.order_by or (ir.order_by[0].field_id == column and ir.order_by[0].direction == "asc")
    return ascending and kinds.get(ir.table_id, {}).get(column) == "date"


def _is_ranked_by(ir: QueryIR, column: str) -> bool:
    if isinstance(ir, ContributionBreakdownQueryIR):
        return column == ir.metric.alias
    if isinstance(ir, ComparePeriodsQueryIR):
        return column == "current_value"
    return isinstance(ir, AggregateQueryIR) and bool(ir.order_by) and ir.order_by[0].field_id == column


def _extreme(rows: Sequence[Sequence[Any]], row: int, at: int) -> str | None:
    values = [cell_number(r[at]) for r in rows]
    known = [v for v in values if v is not None]
    if len(rows) < MIN_ROWS_FOR_EXTREME or values[row] is None:
        return None
    for name, edge in (("max", max(known)), ("min", min(known))):
        if values[row] == edge and known.count(edge) == 1:
            return name
    return None


class _SpecBuilder:
    def __init__(self, evidence: Iterable[dict[str, Any]], kinds: ColumnKinds) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        for item in evidence:
            self.items.setdefault(str(item.get("evidence_id")), item)
        self.kinds = kinds
        self.queries: list[CardQuery] = []
        self.derived: list[DerivedValue] = []
        self._irs: dict[str, QueryIR] = {}
        self._keys: dict[str, str] = {}

    def is_calculated(self, evidence_id: str) -> bool:
        return str(self.items[evidence_id].get("operation") or "").startswith(CALCULATED_PREFIX)

    def ir(self, evidence_id: str) -> QueryIR:
        if evidence_id not in self._irs:
            stored = (self.items.get(evidence_id) or {}).get("query_ir")
            if not isinstance(stored, dict):
                raise NotRepeatableError(evidence_id)
            self._irs[evidence_id] = parse_query_ir(stored)
        return self._irs[evidence_id]

    def source(self, evidence_id: str) -> str:
        if evidence_id in self._keys:
            return self._keys[evidence_id]
        item = self.items.get(evidence_id)
        if item is None:
            raise NotRepeatableError(evidence_id)
        if self.is_calculated(evidence_id):
            inputs = self._inputs(item)
            key = f"d{len(self.derived) + 1}"
            operation = str(item["operation"]).removeprefix(CALCULATED_PREFIX)
            self.derived.append({"key": key, "operation": operation, "purpose": str(item.get("purpose") or ""), "inputs": inputs})
        else:
            self.ir(evidence_id)
            key = f"q{len(self.queries) + 1}"
            self.queries.append({"key": key, "ir": item["query_ir"], "dates": []})
        self._keys[evidence_id] = key
        return key

    def _inputs(self, item: dict[str, Any]) -> list[CellRef]:
        refs = [(str(i["evidence_id"]), int(i["row"]), str(i["column"])) for i in item.get("inputs") or []]
        if not refs or item.get("constants") or any(evidence_id not in self.items for evidence_id, _, _ in refs):
            raise NotRepeatableError(item.get("evidence_id"))
        span = self._summed_rows(refs) if str(item["operation"]) == f"{CALCULATED_PREFIX}sum" else None
        if span is not None:
            return [{"source": self.source(refs[0][0]), "column": refs[0][2], "row": span}]
        return [
            {"source": self.source(evidence_id), "column": column, "row": self.row_pick(evidence_id, row, column, ranked=False)}
            for evidence_id, row, column in refs
        ]

    def _summed_rows(self, refs: list[tuple[str, int, str]]) -> RowPick | None:
        evidence_id, _, column = refs[0]
        rows = sorted(row for _, row, _ in refs)
        if len(rows) == 1 or len({(ref[0], ref[2]) for ref in refs}) > 1 or self.is_calculated(evidence_id):
            return None
        item = self.items[evidence_id]
        total, count = len(item.get("rows") or []), len(rows)
        if rows == list(range(total)) and item.get("row_count") == total:
            return {"by": "all"}
        if rows == list(range(count)):
            return {"by": "first", "count": count}
        if rows == list(range(total - count, total)) and is_chronological(self.ir(evidence_id), self.kinds):
            return {"by": "last", "count": count}
        return None

    def row_pick(self, evidence_id: str, row: int, column: str, *, ranked: bool) -> RowPick:
        item = self.items[evidence_id]
        rows, columns = item.get("rows") or [], [str(c) for c in item.get("columns") or []]
        last = len(rows) - 1
        if last <= 0 or self.is_calculated(evidence_id):
            return {"by": "index", "index": 0}
        ir = self.ir(evidence_id)
        if is_chronological(ir, self.kinds):
            if last - row <= 1:
                return {"by": "end", "index": last - row}
            extreme = _extreme(rows, row, columns.index(column))
            if ranked and extreme is not None:
                return {"by": "max" if extreme == "max" else "min"}
            if row == 0:
                return {"by": "index", "index": 0}
        elif ranked and row == 0 and _is_ranked_by(ir, column):
            return {"by": "index", "index": 0}
        groups = [g for g in group_columns(ir) if g in columns]
        if groups:
            return {"by": "label", "labels": {g: rows[row][columns.index(g)] for g in groups}}
        return {"by": "index", "index": row}

    def _cells(self, evidence_id: str) -> Iterable[tuple[int, str, Decimal]]:
        item = self.items[evidence_id]
        calculated = self.is_calculated(evidence_id)
        labels = () if calculated else group_columns(self.ir(evidence_id))
        rows = list(enumerate(item.get("rows") or []))
        if not calculated and is_chronological(self.ir(evidence_id), self.kinds):
            rows.reverse()
        for at, column in enumerate(str(c) for c in item.get("columns") or []):
            if column in labels:
                continue
            for index, row in rows:
                number = cell_number(row[at])
                if number is not None:
                    yield index, column, number

    def is_table(self, evidence_id: str) -> bool:
        item = self.items[evidence_id]
        return isinstance(item.get("query_ir"), dict) and len(item.get("rows") or []) > 1

    def figure(self, stated: StatedFigure, evidence_ids: Iterable[str]) -> CardFigure | None:
        for evidence_id in evidence_ids:
            item = self.items.get(evidence_id)
            if item is None or not (self.is_calculated(evidence_id) or isinstance(item.get("query_ir"), dict)):
                continue
            for row, column, number in self._cells(evidence_id):
                found = figure_match(stated, number)
                if found is not None:
                    return self._cell_figure(evidence_id, row, column, stated, found)
            counted = None if stated.percent or not self._counts_every_row(evidence_id) else figure_match(stated, Decimal(item["row_count"]))
            if counted is not None:
                return {
                    "source": self.source(evidence_id),
                    "column": None,
                    "row": {"by": "all"},
                    "style": stated.style(counted.power),
                    "factor": 1,
                    "signed": False,
                    "power": counted.power,
                }
        return None

    def _cell_figure(self, evidence_id: str, row: int, column: str, stated: StatedFigure, found: Match) -> CardFigure:
        return {
            "source": self.source(evidence_id),
            "column": column,
            "row": self.row_pick(evidence_id, row, column, ranked=True),
            "style": stated.style(found.power),
            "factor": found.factor,
            "signed": self.items[evidence_id].get("operation") in CHANGE_OPERATIONS or column in CHANGE_COLUMNS,
            "power": found.power,
        }

    def linked_figure(self, linked: dict[str, Any]) -> CardFigure | None:
        evidence_id, row, column = str(linked["evidence_id"]), int(linked["row"]), str(linked["column"])
        item = self.items.get(evidence_id)
        written = stated_figure(str(linked.get("text") or ""))
        if item is None or written is None or not (self.is_calculated(evidence_id) or isinstance(item.get("query_ir"), dict)):
            return None
        stated = replace(written, power=int(linked.get("power") or 0))
        number = next((n for r, c, n in self._cells(evidence_id) if (r, c) == (row, column)), None)
        found = None if number is None else figure_match(stated, number)
        return None if found is None else self._cell_figure(evidence_id, row, column, stated, found)

    def only_figure(self, evidence_id: str, wanted: str = "") -> CardFigure:
        cells = {column: (row, number) for row, column, number in self._cells(evidence_id)}
        column = wanted or ("current_value" if "current_value" in cells else next(iter(cells), ""))
        if column not in cells:
            raise NotRepeatableError(evidence_id)
        row, number = cells[column]
        operation = self.items[evidence_id].get("operation")
        percent = operation == f"{CALCULATED_PREFIX}percent_change"
        return {
            "source": self.source(evidence_id),
            "column": column,
            "row": self.row_pick(evidence_id, row, column, ranked=False),
            "style": "1.2%" if percent else number_style(number, self._currency(evidence_id, column)),
            "factor": 1,
            "signed": operation in CHANGE_OPERATIONS,
        }

    def _currency(self, evidence_id: str, column: str) -> str:
        item = self.items[evidence_id]
        if not self.is_calculated(evidence_id):
            return str((item.get("currencies") or {}).get(column) or "")
        if str(item["operation"]) == f"{CALCULATED_PREFIX}ratio":
            return ""
        found = {self._currency(str(cell["evidence_id"]), str(cell["column"])) for cell in item["inputs"]}
        return found.pop() if len(found) == 1 else ""

    def _counts_every_row(self, evidence_id: str) -> bool:
        item = self.items[evidence_id]
        if self.is_calculated(evidence_id) or item.get("truncated") or item.get("row_count") is None:
            return False
        count = int(item["row_count"])
        return count != 1 and count < int(item["query_ir"].get("limit") or MAX_QUERY_ROWS)


def _date_slots(irs: Sequence[QueryIR], kinds: ColumnKinds, today: date, frames: Sequence[TimeFrame]) -> tuple[list[list[DateSlot]], bool]:
    slots: list[list[DateSlot]] = [[] for _ in irs]
    unmatched: list[tuple[int, DateRange]] = []
    matched: list[PeriodCandidate] = []
    complete = True

    def add(index: int, found: DateRange, period: RelativePeriod) -> None:
        slots[index].append({"target": found.target, "lower": found.lower, "upper": found.upper, "period": period.to_dict()})

    for index, ir in enumerate(irs):
        ranges, understood = query_date_ranges(ir, table_kinds(ir, kinds))
        complete = complete and understood
        by_target = {r.target: r for r in ranges if r.target != "filters"}
        current, previous = by_target.get("current"), by_target.get("previous")
        if current and previous:
            pair = match_comparison((current.start, current.end), (previous.start, previous.end), today, frames)
            complete = complete and pair is not None
            if pair:
                add(index, current, pair[0])
                add(index, previous, pair[1])
        for found in (r for r in ranges if r.target not in ("current", "previous")):
            candidates = match_period(found.start, found.end, today, frames)
            if candidates:
                add(index, found, candidates[0].period)
                matched += candidates
            else:
                unmatched.append((index, found))
    for index, found in unmatched:
        periods = (matching_comparison(candidate, (found.start, found.end), today) for candidate in matched)
        earlier = next((period for period in periods if period is not None), None)
        complete = complete and earlier is not None
        if earlier:
            add(index, found, earlier)
    return slots, complete


def _rolls_forward(frames: Sequence[TimeFrame]) -> bool:
    return {frame.kind for frame in frames} == {"relative"}


def as_moment(value: Any) -> datetime:
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _supporting_figures(builder: _SpecBuilder, markdown: str, cited: Sequence[str], headline: CardFigure | None) -> list[CardFigure]:
    def cell(figure: CardFigure) -> str:
        return json.dumps([figure["source"], figure["column"], figure["row"]], sort_keys=True)

    single_row = [i for i in builder.items if len(builder.items[i].get("rows") or []) == 1]
    seen = {cell(headline)} if headline else set()
    figures: list[CardFigure] = []
    for stated, ids in cited_figures(markdown):
        found = builder.figure(stated, [i for i in ids or cited if i in single_row])
        if found is not None and cell(found) not in seen and len(figures) < MAX_FIGURES:
            seen.add(cell(found))
            figures.append(found)
    return figures


def _linked_figures(builder: _SpecBuilder, answer: dict[str, Any]) -> tuple[CardFigure | None, list[CardFigure]] | None:
    linked = [figure for figure in answer.get("figures") or [] if figure.get("evidence_id") in builder.items]
    if not linked:
        return None
    lead = next((figure for figure in linked if figure.get("bold")), None)
    headline = builder.linked_figure(lead) if lead else None
    if lead and headline is None:
        raise NotRepeatableError(str(lead["text"]))
    single_row = {i for i in builder.items if len(builder.items[i].get("rows") or []) == 1}
    seen = {json.dumps([headline["source"], headline["column"], headline["row"]], sort_keys=True)} if headline else set()
    figures: list[CardFigure] = []
    for figure in linked:
        found = builder.linked_figure(figure) if figure is not lead and figure["evidence_id"] in single_row else None
        key = json.dumps([found["source"], found["column"], found["row"]], sort_keys=True) if found else ""
        if found is not None and key not in seen and len(figures) < MAX_FIGURES:
            seen.add(key)
            figures.append(found)
    return headline, figures


def _whole_answer(builder: _SpecBuilder, answer: dict[str, Any]) -> _Contents:
    markdown = str(answer.get("summary_markdown") or "")
    mentioned = [i for i in dict.fromkeys(evidence_ids_in(markdown)) if i in builder.items]
    claimed = [str(i) for claim in answer.get("claims") or [] for i in claim.get("evidence_ids") or []]
    cited = list(dict.fromkeys([*mentioned, *(i for i in claimed if i in builder.items)]))
    charted = [str(c["evidence_id"]) for c in answer.get("charts") or [] if c.get("evidence_id")]
    charts = [builder.source(evidence_id) for evidence_id in charted]
    checked = _linked_figures(builder, answer)
    if checked is not None:
        headline, figures = checked
    else:
        lead = headline_figure(markdown)
        headline = builder.figure(lead[0], [*lead[1], *cited]) if lead else None
        if lead and headline is None:
            raise NotRepeatableError(lead[0].text)
        figures = _supporting_figures(builder, markdown, cited, headline)
    tables = [builder.source(i) for i in mentioned if i not in charted and builder.is_table(i)][:MAX_TABLES]
    return _Contents(headline, figures, charts, tables)


def _single_part(builder: _SpecBuilder, part: str) -> _Contents:
    evidence_id, _, column = part.partition(PART_SEPARATOR)
    if evidence_id not in builder.items:
        raise NotRepeatableError(evidence_id)
    if not builder.is_table(evidence_id):
        return _Contents(builder.only_figure(evidence_id, column), [], [], [])
    source = [builder.source(evidence_id)]
    drawn = bool(build_answer_charts([builder.items[evidence_id]], {evidence_id}))
    return _Contents(None, [], source if drawn else [], [] if drawn else source)


def build_card_spec(
    run: dict[str, Any],
    evidence: Sequence[dict[str, Any]],
    snapshot: dict[str, Any],
    semantics: dict[str, Any] | None,
    business_timezone: str,
    part: str = "",
) -> CardSpec | None:
    kinds = column_kinds(snapshot)
    builder = _SpecBuilder(evidence, kinds)
    zones = [str(item["business_timezone"]) for item in evidence if item.get("business_timezone")]
    today = business_date(as_moment(run["created_at"]), zones[0] if zones else business_timezone)
    columns: ColumnKinds = {}
    frames: list[TimeFrame] = []
    try:
        shown = _single_part(builder, part) if part else _whole_answer(builder, run.get("answer") or {})
        irs = [parse_query_ir(query["ir"]) for query in builder.queries]
        frames = [ir.period for ir in irs if ir.period is not None]
        slots, complete = _date_slots(irs, kinds, today, frames)
        for query, ir, dates in zip(builder.queries, irs, slots):
            query["dates"] = dates
            for table, column in query_columns(resolve_metric_refs(ir, semantics)[0], kinds):
                kind = kinds.get(table, {}).get(column)
                if kind is not None:
                    columns.setdefault(table, {})[column] = kind
    except (NotRepeatableError, QueryIRParseError):
        return None
    if not builder.queries:
        return None
    has_dates = any(query["dates"] for query in builder.queries)
    can_roll = complete and has_dates
    return {
        "run_id": str(run["run_id"]),
        "queries": builder.queries,
        "derived": builder.derived,
        "headline": shown.headline,
        "figures": shown.figures,
        "charts": shown.charts,
        "tables": shown.tables,
        "columns": columns,
        "dates": {
            "mode": "rolling" if can_roll and _rolls_forward(frames) else "none" if complete and not has_dates else "fixed",
            "can_roll": can_roll,
        },
    }
