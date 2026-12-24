import hashlib
import json
import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal, DivisionByZero, InvalidOperation
from enum import Enum
from typing import Any

from opentelemetry import trace

from app.application.ports.providers import ToolCallResult, ToolDefinition
from app.application.ports.query import QueryResult, RecordCounts, SnapshotQueryPort
from app.application.services.charts import build_answer_charts
from app.application.services.dashboard_desk import (
    DASHBOARD_TOOLS,
    EDIT_DASHBOARD_TOOL,
    READ_DASHBOARD_TOOL,
    DashboardDesk,
)
from app.application.services.mix_effect import mix_caution
from app.application.services.sealed_values import shown_value
from app.application.services.semantic_metrics import (
    resolve_metric_refs,
)
from app.application.services.text_utils import sealed_reference
from app.application.services.tool_definitions import (
    CALCULATE_TOOL,
    EXPLAIN_CHANGE_TOOL,
    EXPLAIN_KEYS,
    INSPECT_SCHEMA_TOOL,
    MAX_CALCULATE_REFS,
    MAX_ROWS_TO_MODEL,
    PAIRWISE_OPERATIONS,
    PAIRWISE_REFS,
    PROPOSE_DASHBOARD_TOOL,
    QUERY_TOOLS,
    REMEMBER_TOOL,
    RUN_QUERY_TOOL,
    STATE_ASSUMPTIONS_TOOL,
    TOOL_SPECS,
)
from app.application.services.tool_evidence import (
    CHANGE_READING,
    args_fingerprint,
    calculated_evidence,
    cell_number,
    change_evidence,
    column_details,
    constant_operand,
    counts_every_row,
    is_requested_cut,
    json_number,
    plain_number,
    query_evidence,
    shown_rows,
)
from app.application.services.why_changed import (
    BLANK_SEGMENT,
    DimensionVerdict,
    Kind,
    Segment,
    decompose,
)
from app.domain.cards import PART_SEPARATOR
from app.domain.errors import (
    BudgetExhaustedError,
    DomainError,
    JoinFanoutError,
    LimitExceededError,
    NotFoundError,
    QueryTimeoutError,
    QueryValidationError,
    SecurityPolicyError,
    VersionConflictError,
    public_message,
)
from app.domain.limits import (
    ASSUMPTION_CHARS,
    ASSUMPTION_TOPICS,
    CARD_TITLE_CHARS,
    DATASET_NOTE_CHARS,
    DEFAULT_MIN_SHARE,
    DISPLAY_NAME_CHARS,
    ERROR_DETAIL_CHARS,
    LOG_EXCERPT_CHARS,
    MAX_ASSUMPTION_CHOICES,
    MAX_ASSUMPTIONS,
    MAX_EXPLAIN_DIMENSIONS,
    MAX_MIN_SHARE,
    MAX_PROPOSED_CARDS,
    PUBLIC_ERROR_CHARS,
    ROW_LEVEL_MIN_GROUPS,
    ROW_LEVEL_SHEET_REPEATS,
)
from app.domain.query_ir import (
    SERIES_IRS,
    AggregateQueryIR,
    ComparePeriodsQueryIR,
    DistributionQueryIR,
    OutliersQueryIR,
    PercentilesQueryIR,
    QueryIR,
    ReconciliationLookupQueryIR,
    parse_query_ir,
)
from app.domain.query_parts import (
    MAX_QUERY_ROWS,
    AggregateFunction,
    AggregateMetricSpec,
    FilterOperator,
    FilterPredicate,
    Lookup,
    QueryIRParseError,
)
from app.domain.skills import SKILLS
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE, business_date

logger = logging.getLogger(__name__)
_tracer = trace.get_tracer("stitch.query")
_RANGES = frozenset({FilterOperator.GT, FilterOperator.GTE, FilterOperator.LT, FilterOperator.LTE})
_PICKS = frozenset({FilterOperator.EQ, FilterOperator.IN})
_SHOWN_VALUES = ("dimension_field", "group_field", "item_field")



class ToolErrorCode(str, Enum):
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    NOT_FOUND = "NOT_FOUND"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    UNAVAILABLE = "UNAVAILABLE"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    TIMEOUT = "TIMEOUT"
    POLICY_DENIED = "POLICY_DENIED"
    DUPLICATE_FAILED_CALL = "DUPLICATE_FAILED_CALL"
    CANCELLED = "CANCELLED"
    INTERNAL = "INTERNAL"
    JOIN_FANOUT = "JOIN_FANOUT"
    NON_ADDITIVE_ROLLUP = "NON_ADDITIVE_ROLLUP"


_DENIED_CODES = frozenset(
    {
        ToolErrorCode.BUDGET_EXHAUSTED,
        ToolErrorCode.LIMIT_EXCEEDED,
        ToolErrorCode.POLICY_DENIED,
        ToolErrorCode.DUPLICATE_FAILED_CALL,
        ToolErrorCode.CANCELLED,
    }
)


def _code_for(exc: DomainError) -> ToolErrorCode:
    if isinstance(exc, JoinFanoutError):
        return ToolErrorCode.JOIN_FANOUT
    if isinstance(exc, QueryValidationError):
        return ToolErrorCode.INVALID_ARGUMENT
    if isinstance(exc, QueryTimeoutError):
        return ToolErrorCode.TIMEOUT
    if isinstance(exc, NotFoundError):
        return ToolErrorCode.NOT_FOUND
    if isinstance(exc, BudgetExhaustedError):
        return ToolErrorCode.BUDGET_EXHAUSTED
    if isinstance(exc, LimitExceededError):
        return ToolErrorCode.LIMIT_EXCEEDED
    if isinstance(exc, SecurityPolicyError):
        return ToolErrorCode.POLICY_DENIED
    return ToolErrorCode.INTERNAL


def _success(summary: str, snapshot_id: Any, evidence_refs: list[str], data: dict[str, Any], *, status: str = "success") -> dict[str, Any]:
    return {
        "status": status,
        "summary": summary,
        "evidence_refs": evidence_refs,
        "freshness": {"snapshot_id": snapshot_id},
        **data,
    }

class ToolBudget:
    def __init__(
        self,
        max_invocations: int,
        max_analytical: int,
        *,
        used_invocations: int = 0,
        used_analytical: int = 0,
    ) -> None:
        self._lock = threading.Lock()
        self._invocations_left = max(0, max_invocations - used_invocations)
        self._analytical_left = max(0, max_analytical - used_analytical)
        self.used = max(0, used_invocations)
        self._used_analytical = max(0, used_analytical)

    @property
    def exhausted(self) -> bool:
        with self._lock:
            return self._invocations_left <= 0

    @property
    def analytical_exhausted(self) -> bool:
        with self._lock:
            return self._analytical_left <= 0

    @property
    def used_analytical(self) -> int:
        with self._lock:
            return self._used_analytical

    def refund(self, analytical: bool) -> None:
        with self._lock:
            self._invocations_left += 1
            if analytical:
                self._analytical_left += 1
                self._used_analytical = max(0, self._used_analytical - 1)
            self.used = max(0, self.used - 1)

    def take(self, analytical: bool) -> bool:
        with self._lock:
            if self._invocations_left <= 0 or (analytical and self._analytical_left <= 0):
                return False
            self._invocations_left -= 1
            if analytical:
                self._analytical_left -= 1
                self._used_analytical += 1
            self.used += 1
            return True


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    content: str
    is_error: bool
    summary: dict[str, Any]
    evidence: dict[str, Any] | None = None


def _fits(raw: str, limit: int) -> bool:
    return len(raw.encode("utf-8")) <= limit


def _cap(payload: dict[str, Any], limit: int) -> str:
    raw = json.dumps(payload, default=str)
    if _fits(raw, limit):
        return raw
    rows = list(payload.get("rows") or [])
    while rows and not _fits(raw, limit):
        rows = rows[: len(rows) // 2]
        raw = json.dumps({**payload, "rows": rows, "rows_shown": len(rows), "trimmed_for_size": True}, default=str)
    if _fits(raw, limit):
        return raw
    return json.dumps(
        {
            **{k: payload.get(k) for k in ("summary", "evidence_refs", "freshness", "evidence_id", "row_count")},
            "status": "partial",
            "rows": [],
            "coverage": {**payload.get("coverage", {}), "rows_returned": 0},
            "note": "Result too large to show. Narrow the query with filters, fewer columns or a lower limit.",
        },
        default=str,
    )


def _with_added_messages(content: str, added: list[str]) -> str:
    try:
        payload = json.loads(content)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        payload = {"result": content}
    payload["person_added_while_you_worked"] = added
    payload["added_note"] = "The person sent this while you worked. Take it into account in what you run next and in your reply."
    return json.dumps(payload, default=str)


def _segment_key(value: Any) -> Any:
    return None if value is None or value == "" else value


def _cell(row: tuple[Any, ...] | None, index: int) -> Decimal:
    return (cell_number(row[index]) if row is not None else None) or Decimal(0)



def _cap_schema(payload: dict[str, Any], limit: int) -> str:
    raw = json.dumps(payload, default=str)
    if _fits(raw, limit):
        return raw
    compact = [
        {
            "table_id": t["table_id"],
            "row_count": t["row_count"],
            "columns": [f"{c['name']}:{c['type']}" + (f":{c['currency']}" if c.get("currency") else "") for c in t["columns"]],
        }
        for t in payload["tables"]
    ]
    raw = json.dumps({**payload, "tables": compact, "schema_compacted": True}, default=str)
    if _fits(raw, limit):
        return raw
    listed = [{"table_id": t["table_id"], "row_count": t["row_count"], "column_count": len(t["columns"])} for t in payload["tables"]]
    return json.dumps(
        {
            **{k: payload.get(k) for k in ("status", "summary", "evidence_refs", "freshness")},
            "snapshot_id": payload.get("snapshot_id"),
            "definitions_approved": payload.get("definitions_approved"),
            "business_timezone": payload.get("business_timezone"),
            "today": payload.get("today"),
            "tables": listed,
            "note": "The full schema is too large. Call inspect_schema with a table_id to see that table's columns.",
        },
        default=str,
    )


@dataclass
class AnalyticsToolbox:
    engine: SnapshotQueryPort
    snapshot: dict[str, Any] | None
    semantics: dict[str, Any] | None
    budget: ToolBudget
    max_rows_to_model: int = MAX_ROWS_TO_MODEL
    raw_record_egress: bool = False
    business_timezone: str = DEFAULT_BUSINESS_TIMEZONE
    definitions: tuple[ToolDefinition, ...] = field(default=(INSPECT_SCHEMA_TOOL, *QUERY_TOOLS))
    keep_note: Callable[[str], dict[str, Any] | None] | None = None
    dashboards: DashboardDesk | None = None
    inbox: Callable[[], list[str]] | None = None
    _results: dict[str, dict[str, Any]] = field(default_factory=dict, init=False, repr=False)
    _failed_calls: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.keep_note is not None and REMEMBER_TOOL not in self.definitions:
            self.definitions = (*self.definitions, REMEMBER_TOOL)
        if self.dashboards is not None:
            self.definitions = (*self.definitions, *(tool for tool in DASHBOARD_TOOLS if tool not in self.definitions))

    @property
    def available(self) -> bool:
        return bool(self.snapshot and self.snapshot.get("table_details"))

    def failure(self, tool: str, message: str, code: ToolErrorCode = ToolErrorCode.INTERNAL) -> ToolOutcome:
        return self._error(tool, message, code)

    def restore(self, evidence: list[dict[str, Any]]) -> None:
        for item in evidence:
            if "rows_withheld" in item:
                self._results[str(item["evidence_id"])] = item

    def _error(
        self, tool: str, message: str, code: ToolErrorCode, *, retryable: bool = False, failed_fields: tuple[str, ...] = ()
    ) -> ToolOutcome:
        status = "denied" if code in _DENIED_CODES else "failed"
        envelope = {
            "status": status,
            "code": code.value,
            "retryable": retryable,
            "safe_message": message,
            "failed_fields": list(failed_fields),
        }
        return ToolOutcome(
            content=json.dumps(envelope),
            is_error=True,
            summary={"tool": tool, "ok": False, "status": status, "code": code.value, "error": message[:LOG_EXCERPT_CHARS]},
        )

    def _invalid(self, tool: str, message: str, *, failed_fields: tuple[str, ...] = ()) -> ToolOutcome:
        return self._error(tool, message, ToolErrorCode.INVALID_ARGUMENT, failed_fields=failed_fields)

    def execute(self, call: ToolCallResult) -> ToolOutcome:
        started = time.monotonic()
        arguments = call.arguments if isinstance(call.arguments, dict) else {}
        outcome = self._dispatch(call.tool_name, arguments)
        added = self.inbox() if self.inbox is not None else []
        if added:
            outcome = replace(outcome, content=_with_added_messages(outcome.content, added))
        spec = TOOL_SPECS.get(call.tool_name)
        summary = {
            **outcome.summary,
            "status": outcome.summary.get("status") or ("failed" if outcome.is_error else "success"),
            "tool_version": spec.version if spec else "",
            "args_fingerprint": args_fingerprint(call.tool_name, arguments),
            "duration_ms": int((time.monotonic() - started) * 1000),
        }
        return replace(outcome, summary=summary)

    def _dispatch(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        names = [d.name for d in self.definitions]
        if name not in names:
            return self._error(name, f"Unknown tool {name!r}. Available: {', '.join(names)}.", ToolErrorCode.UNKNOWN_TOOL)
        if not self.available:
            return self._error(name, "No dataset snapshot is bound to this run.", ToolErrorCode.UNAVAILABLE)
        spec = TOOL_SPECS.get(name)
        if spec is not None and len(json.dumps(arguments, default=str).encode("utf-8")) > spec.max_argument_bytes:
            return self._error(
                name,
                f"Tool arguments are larger than {spec.max_argument_bytes} bytes. Send a shorter purpose and fewer values.",
                ToolErrorCode.LIMIT_EXCEEDED,
            )
        fingerprint = args_fingerprint(name, arguments)
        earlier = self._failed_calls.get(fingerprint)
        if earlier is not None:
            return self._error(
                name,
                f"This exact call already failed ({earlier[:ERROR_DETAIL_CHARS]}). It was not run again; change the arguments or answer with the evidence you have.",
                ToolErrorCode.DUPLICATE_FAILED_CALL,
            )
        if not self.budget.take(analytical=name in (RUN_QUERY_TOOL.name, EXPLAIN_CHANGE_TOOL.name)):
            return self._error(
                name, "Tool budget for this run is used up. Answer with the results you already have.", ToolErrorCode.BUDGET_EXHAUSTED
            )
        if name == INSPECT_SCHEMA_TOOL.name:
            outcome = self._inspect_schema(arguments.get("table_id"))
        elif name == CALCULATE_TOOL.name:
            outcome = self._calculate(arguments)
        elif name == REMEMBER_TOOL.name:
            outcome = self._remember(arguments)
        elif name == PROPOSE_DASHBOARD_TOOL.name:
            outcome = self._propose_dashboard(arguments)
        elif name in (READ_DASHBOARD_TOOL.name, EDIT_DASHBOARD_TOOL.name):
            outcome = self._dashboard(name, arguments)
        elif name == STATE_ASSUMPTIONS_TOOL.name:
            outcome = self._state_assumptions(arguments)
        elif name == EXPLAIN_CHANGE_TOOL.name:
            outcome = self._explain_change(arguments)
        else:
            outcome = self._run_query(arguments)
        if outcome.is_error:
            self._failed_calls[fingerprint] = str(outcome.summary.get("error") or "")
        return outcome

    def _dashboard(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        assert self.dashboards is not None and self.snapshot is not None
        try:
            payload, told = self.dashboards.handle(name, arguments)
        except DomainError as exc:
            code = ToolErrorCode.NOT_FOUND if isinstance(exc, NotFoundError) else ToolErrorCode.INVALID_ARGUMENT
            return self._error(name, public_message(exc), code, retryable=isinstance(exc, VersionConflictError), failed_fields=exc.failed_fields)
        done = "Changed; the person sees it now and can undo it." if name == EDIT_DASHBOARD_TOOL.name else "Read."
        return ToolOutcome(
            content=json.dumps(_success(done, self.snapshot.get("snapshot_id"), [], payload), default=str),
            is_error=False,
            summary={"tool": name, "ok": True, **told},
        )

    def _inspect_schema(self, table_id: Any = None) -> ToolOutcome:
        assert self.snapshot is not None
        details = self.snapshot.get("table_details", [])
        if isinstance(table_id, str) and table_id:
            details = [t for t in details if t["name"] == table_id]
            if not details:
                return self._error(
                    INSPECT_SCHEMA_TOOL.name,
                    f"Unknown table_id {table_id!r}. Call inspect_schema without it to list tables.",
                    ToolErrorCode.NOT_FOUND,
                    failed_fields=("table_id",),
                )
        tables = [
            {
                "table_id": t["name"],
                "row_count": t.get("row_count"),
                "columns": [
                    {
                        "name": c["name"],
                        "type": c.get("type"),
                        "nullable": c.get("nullable", True),
                        **({"currency": c["currency"]} if c.get("currency") else {}),
                        **({"identifier_with_leading_zeros": True} if c.get("leading_zero_id") else {}),
                    }
                    for c in t.get("columns", [])
                ],
            }
            for t in details
        ]
        semantics = self.semantics or {}
        payload = {
            **_success(f"{len(tables)} table(s)", self.snapshot.get("snapshot_id"), [], {}),
            "snapshot_id": self.snapshot.get("snapshot_id"),
            "definitions_approved": bool(semantics.get("approved")),
            "business_timezone": self.business_timezone,
            "today": business_date(datetime.now(timezone.utc), self.business_timezone).isoformat(),
            "metric_definitions": [
                {
                    "metric_id": m.get("metric_id"),
                    "display_name": m.get("display_name"),
                    "table": m.get("grain"),
                    "calculation": m.get("expression"),
                    "unit": m.get("unit"),
                    "currency": m.get("currency"),
                    **({"filters": m["filters"]} if m.get("filters") else {}),
                }
                for m in semantics.get("metrics", [])
            ],
            "tables": tables,
        }
        notes = [str(n) for n in (self.snapshot.get("dataset_notes") or []) if str(n).strip()]
        if notes:
            payload["notes_from_user"] = notes
        return ToolOutcome(
            content=_cap_schema(payload, TOOL_SPECS[INSPECT_SCHEMA_TOOL.name].max_inline_bytes),
            is_error=False,
            summary={"tool": INSPECT_SCHEMA_TOOL.name, "ok": True, "tables": len(tables)},
        )

    def _propose_dashboard(self, arguments: dict[str, Any]) -> ToolOutcome:
        assert self.snapshot is not None
        tool = PROPOSE_DASHBOARD_TOOL.name
        name = " ".join(str(arguments.get("name") or "").split())
        cards = arguments.get("cards")
        if not 1 <= len(name) <= DISPLAY_NAME_CHARS:
            return self._invalid(tool, f"Give the dashboard a name of 1 to {DISPLAY_NAME_CHARS} characters.", failed_fields=("name",))
        if not isinstance(cards, list) or not 1 <= len(cards) <= MAX_PROPOSED_CARDS:
            return self._invalid(tool, f"Give 1 to {MAX_PROPOSED_CARDS} cards.", failed_fields=("cards",))
        laid_out: list[dict[str, Any]] = []
        for position, card in enumerate(cards):
            shown = self._proposed_card(card)
            if isinstance(shown, str):
                return self._invalid(tool, f"Card {position + 1}: {shown}", failed_fields=("cards",))
            if shown["part"] in {c["part"] for c in laid_out}:
                return self._invalid(tool, f"Card {position + 1} repeats an earlier card.", failed_fields=("cards",))
            laid_out.append(shown)
        return ToolOutcome(
            content=json.dumps(
                _success(
                    f"Proposed {len(laid_out)} card(s). The person sees a preview and decides; tell them what the dashboard holds.",
                    self.snapshot.get("snapshot_id"),
                    [c["part"].partition(PART_SEPARATOR)[0] for c in laid_out],
                    {"name": name},
                )
            ),
            is_error=False,
            summary={"tool": tool, "ok": True, "dashboard": {"name": name, "cards": laid_out}},
        )

    def _proposed_card(self, card: Any) -> dict[str, Any] | str:
        if not isinstance(card, dict):
            return "each card is an object with evidence_id and title."
        title = " ".join(str(card.get("title") or "").split())
        item = self._results.get(str(card.get("evidence_id") or ""))
        column = str(card.get("column") or "")
        if not 1 <= len(title) <= CARD_TITLE_CHARS:
            return f"give a title of 1 to {CARD_TITLE_CHARS} characters."
        if item is None:
            return "evidence_id must be a result of run_query_ir or calculate in this run."
        evidence_id, rows, columns = str(item["evidence_id"]), item.get("rows") or [], list(item.get("columns") or [])
        if not rows:
            return f"{evidence_id} has no rows to show."
        if len(rows) > 1:
            if column:
                return f"{evidence_id} has {len(rows)} rows; leave out column to show it as a chart or table."
            chart = build_answer_charts([item], {evidence_id})
            return {"part": evidence_id, "title": title, "shows": "chart" if chart else "table", "rows": len(rows), **({"chart": asdict(chart[0])} if chart else {})}
        numbers = [c for c, v in zip(columns, rows[0]) if cell_number(v) is not None]
        column = column or ("current_value" if "current_value" in numbers else numbers[0] if numbers else "")
        if column not in numbers:
            return f"name a numeric column of {evidence_id} for the figure: {', '.join(numbers) or 'it has none'}."
        value = rows[0][columns.index(column)]
        return {"part": f"{evidence_id}{PART_SEPARATOR}{column}", "title": title, "shows": "figure", "value": shown_value(json_number(value))}

    def _state_assumptions(self, arguments: dict[str, Any]) -> ToolOutcome:
        assert self.snapshot is not None
        tool = STATE_ASSUMPTIONS_TOOL.name
        items = arguments.get("assumptions")
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_ASSUMPTIONS:
            return self._invalid(tool, f"Give 1 to {MAX_ASSUMPTIONS} assumptions.", failed_fields=("assumptions",))
        stated: list[dict[str, Any]] = []
        for position, item in enumerate(items, start=1):
            read = self._assumption(item)
            if isinstance(read, str):
                return self._invalid(tool, f"Assumption {position}: {read}", failed_fields=("assumptions",))
            if read["assumption_id"] in {a["assumption_id"] for a in stated}:
                return self._invalid(tool, f"Assumption {position} repeats an earlier one.", failed_fields=("assumptions",))
            stated.append(read)
        return ToolOutcome(
            content=json.dumps(
                _success(
                    f"{len(stated)} assumption(s) shown to the person, who can flip each one.",
                    self.snapshot.get("snapshot_id"),
                    list(dict.fromkeys(e for a in stated for e in a["evidence_ids"])),
                    {},
                )
            ),
            is_error=False,
            summary={"tool": tool, "ok": True, "assumptions": stated},
        )

    def _assumption(self, item: Any) -> dict[str, Any] | str:
        if not isinstance(item, dict):
            return "each assumption is an object with about, assumed, alternatives and evidence_ids."
        about = item.get("about")
        assumed = " ".join(str(item.get("assumed") or "").split())
        choices = item.get("alternatives")
        evidence_ids = item.get("evidence_ids")
        if about not in ASSUMPTION_TOPICS:
            return f"about is one of {', '.join(ASSUMPTION_TOPICS)}."
        if not 1 <= len(assumed) <= ASSUMPTION_CHARS:
            return f"assumed is a phrase of 1 to {ASSUMPTION_CHARS} characters."
        if not isinstance(choices, list) or not 1 <= len(choices) <= MAX_ASSUMPTION_CHOICES:
            return f"give 1 to {MAX_ASSUMPTION_CHOICES} alternatives."
        alternatives = [" ".join(str(choice).split()) for choice in choices]
        folded = [a.casefold() for a in alternatives]
        if any(not 1 <= len(a) <= ASSUMPTION_CHARS for a in alternatives) or len(set(folded)) < len(folded) or assumed.casefold() in folded:
            return f"alternatives are distinct phrases of 1 to {ASSUMPTION_CHARS} characters, each different from what you assumed."
        if not isinstance(evidence_ids, list) or not evidence_ids or any(str(e) not in self._results for e in evidence_ids):
            return "evidence_ids must name results of run_query_ir or calculate in this run."
        return {
            "assumption_id": "asm_" + hashlib.sha256(f"{about}:{assumed.casefold()}".encode("utf-8")).hexdigest()[:10],
            "about": about,
            "assumed": assumed,
            "alternatives": alternatives,
            "evidence_ids": list(dict.fromkeys(map(str, evidence_ids))),
        }

    def _remember(self, arguments: dict[str, Any]) -> ToolOutcome:
        assert self.snapshot is not None
        text = " ".join(str(arguments.get("note") or "").split())
        if not 3 <= len(text) <= DATASET_NOTE_CHARS:
            return self._invalid(REMEMBER_TOOL.name, f"A note is one sentence of 3 to {DATASET_NOTE_CHARS} characters.", failed_fields=("note",))
        kept = [str(n) for n in self.snapshot.get("dataset_notes") or []]
        if text.casefold() in {n.casefold() for n in kept}:
            return ToolOutcome(
                content=json.dumps(_success("This note is already kept.", self.snapshot.get("snapshot_id"), [], {"note": text})),
                is_error=False,
                summary={"tool": REMEMBER_TOOL.name, "ok": True, "already_kept": True},
            )
        assert self.keep_note is not None
        try:
            note = self.keep_note(text)
        except Exception:  # noqa: BLE001
            logger.warning("A note could not be saved", exc_info=True)
            return self._error(REMEMBER_TOOL.name, "The note could not be saved; apply it in this answer.", ToolErrorCode.INTERNAL, retryable=True)
        if note is None:
            return self._error(
                REMEMBER_TOOL.name,
                "This data source already holds as many notes as it may. Apply the rule in this answer and tell the "
                "person they can delete notes they no longer need on the Data page.",
                ToolErrorCode.LIMIT_EXCEEDED,
            )
        self.snapshot["dataset_notes"] = [*kept, text]
        return ToolOutcome(
            content=json.dumps(_success("Kept as a note on this data source; apply it from now on.", self.snapshot.get("snapshot_id"), [], {"note": text})),
            is_error=False,
            summary={"tool": REMEMBER_TOOL.name, "ok": True, "note_id": note["note_id"], "note": text},
        )

    def _calculate(self, arguments: dict[str, Any]) -> ToolOutcome:
        assert self.snapshot is not None
        operation = arguments.get("operation")
        refs = arguments.get("values")
        if operation not in ("sum", *PAIRWISE_OPERATIONS) or not isinstance(refs, list) or not 1 <= len(refs) <= MAX_CALCULATE_REFS:
            return self._invalid(
                CALCULATE_TOOL.name,
                f"Give an operation ({', '.join(('sum', *PAIRWISE_OPERATIONS))}) and 1-50 values.",
                failed_fields=("operation", "values"),
            )
        if operation in PAIRWISE_OPERATIONS and len(refs) != PAIRWISE_REFS:
            return self._invalid(
                CALCULATE_TOOL.name,
                f"{operation} takes exactly two values: current first, then baseline.",
                failed_fields=("values",),
            )
        inputs: list[dict[str, Any]] = []
        sealed = False
        adds_up = False
        for position, ref in enumerate(refs):
            if isinstance(ref, dict) and "evidence_id" not in ref and ("days" in ref or "number" in ref):
                try:
                    inputs.append(constant_operand(ref))
                except ValueError as exc:
                    return self._invalid(CALCULATE_TOOL.name, str(exc), failed_fields=("values",))
                continue
            source = self._results.get(str(ref.get("evidence_id"))) if isinstance(ref, dict) else None
            if source is None:
                return self._error(
                    CALCULATE_TOOL.name,
                    "Each value must reference an evidence_id returned by run_query_ir or calculate in this run.",
                    ToolErrorCode.NOT_FOUND,
                    failed_fields=("values",),
                )
            row, column = ref.get("row"), ref.get("column")
            if column not in source["columns"] or not isinstance(row, int) or not 0 <= row < len(source["rows"]):
                return self._error(
                    CALCULATE_TOOL.name, f"No row {row!r} / column {column!r} in {ref['evidence_id']}.", ToolErrorCode.NOT_FOUND, failed_fields=("values",)
                )
            number = cell_number(source["rows"][row][source["columns"].index(column)])
            if number is None:
                return self._invalid(
                    CALCULATE_TOOL.name,
                    f"{ref['evidence_id']} row {row} column {column!r} is not a number.",
                    failed_fields=("values",),
                )
            if operation == "sum" and len(refs) > 1 and column not in source.get("additive_columns", ()):
                return self._error(
                    CALCULATE_TOOL.name,
                    f"{column!r} in {ref['evidence_id']} is an average, a distinct count, a smallest or largest value or a ratio, "
                    "so adding its values gives a wrong total. Run the query again without the grouping, or sum the underlying "
                    "column, to get the overall figure.",
                    ToolErrorCode.NON_ADDITIVE_ROLLUP,
                    failed_fields=("values",),
                )
            inputs.append({"evidence_id": ref["evidence_id"], "row": row, "column": column, "value": str(number)})
            sealed = sealed or bool(source["rows_withheld"])
            adds_up = adds_up or (position == 0 and column in source.get("additive_columns", ()))
        try:
            evidence = calculated_evidence(
                operation,
                inputs,
                purpose=str(arguments.get("purpose") or "")[:PUBLIC_ERROR_CHARS],
                snapshot_id=self.snapshot.get("snapshot_id"),
                sealed=sealed,
                adds_up=adds_up,
            )
        except (DivisionByZero, InvalidOperation):
            return self._invalid(
                CALCULATE_TOOL.name,
                "The baseline value is zero, so this can't be computed.",
                failed_fields=("values",),
            )
        evidence_id = evidence["evidence_id"]
        result_text = evidence["rows"][0][0]
        self._results[evidence_id] = evidence
        shown: dict[str, Any] = {"evidence_id": evidence_id, "result": result_text, "formula": evidence["sql"]}
        if sealed:
            shown = {
                "evidence_id": evidence_id,
                "formula": evidence["sql"],
                "rows_withheld": True,
                "note": f"Worked out from withheld values, so it is withheld too. Write {sealed_reference(evidence_id, 0, 'result')} where it belongs.",
            }
        return ToolOutcome(
            content=json.dumps(
                _success(
                    f"{operation} worked out" if sealed else f"{operation} = {result_text}",
                    self.snapshot.get("snapshot_id"),
                    [evidence_id, *dict.fromkeys(i["evidence_id"] for i in inputs if "evidence_id" in i)],
                    shown,
                )
            ),
            is_error=False,
            summary={"tool": CALCULATE_TOOL.name, "ok": True, "operation": operation, "purpose": evidence["purpose"], "evidence_id": evidence_id},
            evidence=evidence,
        )

    def _explain_change(self, arguments: dict[str, Any]) -> ToolOutcome:
        assert self.snapshot is not None
        tool = EXPLAIN_CHANGE_TOOL.name
        spec = TOOL_SPECS[tool]
        dimensions = arguments.get("dimensions")
        if not isinstance(dimensions, list) or not 1 <= len(dimensions) <= MAX_EXPLAIN_DIMENSIONS or not all(isinstance(d, str) and d for d in dimensions):
            self.budget.refund(analytical=True)
            return self._invalid(tool, f"Give 1 to {MAX_EXPLAIN_DIMENSIONS} column names in dimensions.", failed_fields=("dimensions",))
        min_share = arguments.get("min_share", DEFAULT_MIN_SHARE)
        if isinstance(min_share, bool) or not isinstance(min_share, (int, float)) or not 0 <= min_share <= MAX_MIN_SHARE:
            self.budget.refund(analytical=True)
            return self._invalid(tool, f"min_share is a number from 0 to {MAX_MIN_SHARE}.", failed_fields=("min_share",))
        try:
            base, kind, weight = self._change_query(arguments)
        except QueryIRParseError as exc:
            self.budget.refund(analytical=True)
            return self._invalid(tool, f"Invalid request (not counted against the budget): {exc}", failed_fields=exc.failed_fields)
        semantic_version_id = str((self.semantics or {}).get("semantic_version_id") or "")
        verdicts: list[DimensionVerdict] = []
        sqls: list[str] = []
        withheld_reason = ""
        for dimension in dict.fromkeys(dimensions):
            parts: list[QueryResult] = []
            for metric in (base.metric, weight):
                ir = replace(base, group_by=(dimension,), metric=metric, limit=MAX_QUERY_ROWS)
                try:
                    result, sql = self.engine.run(
                        self.snapshot, ir, semantic_version_id, MAX_QUERY_ROWS, timeout_seconds=spec.timeout_seconds, business_timezone=self.business_timezone
                    )
                except QueryValidationError as exc:
                    self.budget.refund(analytical=True)
                    return self._invalid(tool, f"Invalid request (not counted against the budget): {exc}", failed_fields=exc.failed_fields)
                except DomainError as exc:
                    return self._error(tool, f"{exc}", _code_for(exc), retryable=exc.retryable)
                except Exception:  # noqa: BLE001
                    logger.warning("explain_change could not run its query for %s", dimension, exc_info=True)
                    return self._error(tool, "The query engine could not run this breakdown; the details are in the server log.", ToolErrorCode.INTERNAL)
                if result.truncated:
                    return self._invalid(tool, f"{dimension!r} has more than {MAX_QUERY_ROWS} values; choose a coarser column.", failed_fields=("dimensions",))
                if not self.raw_record_egress and not withheld_reason:
                    withheld_reason = self._row_level_reason(ir, semantic_version_id, spec.timeout_seconds)
                parts.append(result)
                sqls.append(sql)
            numerators, weights = ({_segment_key(row[0]): row for row in part.rows} for part in parts)
            segments = [
                Segment(
                    BLANK_SEGMENT if key is None else str(key),
                    _cell(numerators.get(key), 2),
                    _cell(numerators.get(key), 1),
                    _cell(weights.get(key), 2),
                    _cell(weights.get(key), 1),
                )
                for key in dict.fromkeys([*numerators, *weights])
            ]
            if kind == "ratio" and not (sum((s.previous_weight for s in segments), Decimal(0)) and sum((s.current_weight for s in segments), Decimal(0))):
                return self._invalid(tool, "One of the periods has nothing to divide by, so the rate can't be compared.", failed_fields=("per",))
            verdicts.append(decompose(kind, dimension, segments, Decimal(str(min_share))))
        evidence = change_evidence(kind, arguments, base, verdicts, sqls, snapshot_id=self.snapshot.get("snapshot_id"))
        evidence["rows_withheld"] = bool(withheld_reason)
        self._results[evidence["evidence_id"]] = evidence
        shown: dict[str, Any] = {
            "evidence_id": evidence["evidence_id"],
            "kind": kind,
            "reads": CHANGE_READING[kind],
            "columns": evidence["columns"],
        }
        if withheld_reason:
            shown |= {
                "rows_withheld": True,
                "note": f"The data policy keeps row-level values out of the model: {withheld_reason} The person sees the "
                f"breakdown: write {sealed_reference(evidence['evidence_id'], 0, 'effect')} with the row and column where a "
                "value belongs, and never guess or describe the values yourself.",
            }
        else:
            shown |= {
                "rows": evidence["rows"],
                "hypotheses": [
                    {"dimension": v.dimension, "finding": v.finding, "shift_share": plain_number(v.shift_share), "concentration": plain_number(v.concentration)}
                    for v in verdicts
                ],
            }
        return ToolOutcome(
            content=_cap(_success(f"Change explained across {len(verdicts)} column(s)", self.snapshot.get("snapshot_id"), [evidence["evidence_id"]], shown), spec.max_inline_bytes),
            is_error=False,
            summary={"tool": tool, "ok": True, "operation": tool, "purpose": evidence["purpose"], "row_count": evidence["row_count"], "evidence_id": evidence["evidence_id"]},
            evidence=evidence,
        )

    def _change_query(self, arguments: dict[str, Any]) -> tuple[ComparePeriodsQueryIR, Kind, AggregateMetricSpec]:
        payload = {key: value for key, value in arguments.items() if key in EXPLAIN_KEYS}
        parsed, _ = resolve_metric_refs(parse_query_ir({**payload, "operation": "compare_periods"}), self.semantics)
        assert isinstance(parsed, ComparePeriodsQueryIR)
        metric, per = parsed.metric, arguments.get("per")
        if per is not None:
            if not isinstance(per, dict) or per.get("func") not in ("sum", "count") or not isinstance(per.get("field_id"), str) or not per["field_id"]:
                raise QueryIRParseError("per is an object with func sum or count and a field_id", failed_fields=("per",))
            if metric.func not in (AggregateFunction.SUM, AggregateFunction.COUNT):
                raise QueryIRParseError("with per, the metric is a sum or count", failed_fields=("metric",))
            return parsed, "ratio", AggregateMetricSpec("weight", AggregateFunction(per["func"]), per["field_id"])
        if metric.func == AggregateFunction.AVG:
            numerator = replace(metric, func=AggregateFunction.SUM)
            return replace(parsed, metric=numerator), "ratio", AggregateMetricSpec("weight", AggregateFunction.COUNT, metric.field_id)
        if metric.func in (AggregateFunction.SUM, AggregateFunction.COUNT):
            return parsed, "total", AggregateMetricSpec("weight", AggregateFunction.COUNT, "*")
        raise QueryIRParseError(
            f"explain_change takes a sum, count or average, not {metric.func.value}; for a rate set per", failed_fields=("metric",)
        )

    def _column_type(self, table_id: str, column: str) -> str:
        return column_details(self.snapshot or {}, table_id).get(column, {}).get("type") or ""

    def _copied_rows(self, ir: QueryIR) -> dict[str, Any]:
        table_id = str(getattr(ir, "table_id", ""))
        if not table_id or not self.snapshot or getattr(ir, "distinct_rows", False) or not counts_every_row(ir):
            return {}
        try:
            rows = self.engine.copied_rows(self.snapshot, table_id)
        except Exception:  # noqa: BLE001
            return {}
        return {"table": table_id, "rows": rows} if rows else {}

    def _row_level_reason(self, ir: Any, semantic_version_id: str, timeout_seconds: int) -> str:
        if ir.operation == "detail":
            return "detail queries return individual records."
        table_id = str(getattr(ir, "table_id", "") or "")
        metrics = tuple(getattr(ir, "metrics", ()) or ()) + ((ir.metric,) if getattr(ir, "metric", None) is not None else ())
        for metric in metrics:
            if metric.func in (AggregateFunction.MIN, AggregateFunction.MAX) and self._is_text(table_id, metric.field_id):
                return f"the smallest or largest value of the text column {metric.field_id!r} is a stored record value."
        if isinstance(ir, DistributionQueryIR) and self._is_text(table_id, ir.field_id):
            return f"the distribution of the text column {ir.field_id!r} reports its smallest and largest stored values."
        try:
            if isinstance(ir, ReconciliationLookupQueryIR):
                return self._reconciliation_reason(ir)
            return self._record_reason(ir, table_id, metrics, semantic_version_id, timeout_seconds)
        except Exception:  # noqa: BLE001
            logger.warning("The data policy check for a %s query could not run", ir.operation, exc_info=True)
            return "the query could not be checked against the data policy."

    def _counts(self, table_id: str, columns: tuple[str, ...], lookups: tuple[Lookup, ...] = ()) -> RecordCounts:
        return self.engine.record_counts(self.snapshot or {}, table_id, columns, lookups)

    def _names_one(self, table_id: str, column: str, lookups: tuple[Lookup, ...] = ()) -> bool:
        counts = self._counts(table_id, (column,), lookups)
        return counts.distinct[column] >= ROW_LEVEL_MIN_GROUPS and counts.distinct[column] * 2 > counts.filled[column]

    def _records(self, ir: AggregateQueryIR, semantic_version_id: str, timeout_seconds: int) -> list[int]:
        result, _ = self.engine.run(
            self.snapshot or {}, ir, semantic_version_id, MAX_QUERY_ROWS, timeout_seconds=timeout_seconds, business_timezone=self.business_timezone
        )
        return [int(row[-1] or 0) for row in result.rows]

    def _record_reason(
        self, ir: Any, table_id: str, metrics: tuple[AggregateMetricSpec, ...], semantic_version_id: str, timeout_seconds: int
    ) -> str:
        lookups: tuple[Lookup, ...] = ir.lookups
        groups = [*(getattr(ir, "group_by", ()) or ()), *(column for key in _SHOWN_VALUES if (column := getattr(ir, key, "")))]
        for column in groups:
            if self._names_one(table_id, column, lookups):
                return f"grouping by {column!r} gives about one row per value, so each group is an individual record."
        measured = {m.field_id for m in metrics} | ({ir.field_id} if isinstance(ir, (DistributionQueryIR, PercentilesQueryIR, OutliersQueryIR)) else set())
        named = [f.field_id for f in (*ir.filters, *getattr(ir, "success", ())) if f.op in _PICKS and self._names_one(table_id, f.field_id, lookups)]
        ranged = dict.fromkeys(f.field_id for f in ir.filters if f.op in _RANGES and f.field_id not in measured)
        for column in ranged:
            if self._names_one(table_id, column, lookups):
                probe = AggregateQueryIR(
                    table_id=table_id,
                    metrics=(AggregateMetricSpec("records", AggregateFunction.COUNT, "*"),),
                    filters=tuple(f for f in ir.filters if f.field_id == column and f.op in _RANGES),
                    purpose="data policy check",
                    lookups=lookups,
                )
                if sum(self._records(probe, semantic_version_id, timeout_seconds)) <= 1:
                    named.append(column)
        key = tuple(dict.fromkeys([*groups, *(f.field_id for f in ir.filters if f.op in _PICKS), *named]))
        if named:
            reason = f"the filter on {named[0]!r} picks out individual records."
        elif len(key) > 1 and self._names_together(self._counts(table_id, key, lookups), key):
            reason = f"together, {', '.join(map(repr, key))} pick out individual records."
        else:
            return ""
        filters = ir.filters
        if isinstance(ir, ComparePeriodsQueryIR):
            filters += (
                FilterPredicate(ir.date_field, FilterOperator.GTE, min(ir.current_start, ir.previous_start)),
                FilterPredicate(ir.date_field, FilterOperator.LTE, max(ir.current_end, ir.previous_end)),
            )
        probe = AggregateQueryIR(
            table_id=table_id,
            metrics=(AggregateMetricSpec("records", AggregateFunction.COUNT, "*"),),
            group_by=key,
            filters=filters,
            purpose="data policy check",
            lookups=lookups,
        )
        records = self._records(probe, semantic_version_id, timeout_seconds)
        if not records:
            return reason
        return reason if 2 * sum(count <= 1 for count in records) > len(records) else ""

    @staticmethod
    def _names_together(counts: RecordCounts, key: tuple[str, ...]) -> bool:
        if counts.combinations < ROW_LEVEL_MIN_GROUPS or counts.alone * 2 <= counts.rows:
            return False
        cells = math.prod(max(counts.distinct[c], 1) for c in key)
        built_as_sheet = counts.combinations == counts.rows and counts.rows * counts.rows >= 2 * ROW_LEVEL_SHEET_REPEATS * cells
        return not built_as_sheet

    def _reconciliation_reason(self, ir: ReconciliationLookupQueryIR) -> str:
        for table_id, column in ((ir.left_table_id, ir.left_key), (ir.right_table_id, ir.right_key)):
            if self._names_one(table_id, column):
                return f"matching on {column!r} gives about one row per key value, so each row is an individual record."
        columns = {table: set(self._columns(table)) for table in (ir.left_table_id, ir.right_table_id)}
        for f in ir.filters:
            if f.op in _PICKS | _RANGES:
                table_id = ir.left_table_id if f.field_id in columns[ir.left_table_id] else ir.right_table_id
                if self._names_one(table_id, f.field_id):
                    return f"the filter on {f.field_id!r} picks out individual records."
        return ""

    def _columns(self, table_id: str) -> list[str]:
        table: dict[str, Any] = next((t for t in (self.snapshot or {}).get("table_details", []) if t.get("name") == table_id), {})
        return [str(c.get("name")) for c in table.get("columns", [])]

    def _is_text(self, table_id: str, column: str) -> bool:
        kind = self._column_type(table_id, column).lower()
        return any(k in kind for k in ("char", "string", "text", "utf"))

    def _run_query(self, arguments: dict[str, Any]) -> ToolOutcome:
        assert self.snapshot is not None
        spec = TOOL_SPECS[RUN_QUERY_TOOL.name]
        if "_invalid_arguments" in arguments:
            self.budget.refund(analytical=True)
            return self._invalid(RUN_QUERY_TOOL.name, "Tool arguments were not valid JSON. Send a JSON object.")
        try:
            requested = parse_query_ir(arguments)
            ir, _ = resolve_metric_refs(requested, self.semantics)
        except QueryIRParseError as exc:
            self.budget.refund(analytical=True)
            return self._invalid(
                RUN_QUERY_TOOL.name,
                f"Invalid query (not counted against the budget): {exc}",
                failed_fields=exc.failed_fields,
            )
        semantic_version_id = str((self.semantics or {}).get("semantic_version_id") or "")
        try:
            with _tracer.start_as_current_span(
                "query.run", attributes={"query.operation": ir.operation, "snapshot.id": str(self.snapshot.get("snapshot_id") or "")}
            ) as span:
                result, sql = self.engine.run(
                    self.snapshot,
                    ir,
                    semantic_version_id,
                    MAX_QUERY_ROWS,
                    timeout_seconds=spec.timeout_seconds,
                    business_timezone=self.business_timezone,
                )
                span.set_attribute("query.rows", result.row_count)
                span.set_attribute("query.truncated", result.truncated)
        except QueryValidationError as exc:
            self.budget.refund(analytical=True)
            return self._error(
                RUN_QUERY_TOOL.name,
                f"Invalid query (not counted against the budget): {exc}",
                _code_for(exc),
                failed_fields=exc.failed_fields,
            )
        except DomainError as exc:
            return self._error(RUN_QUERY_TOOL.name, f"{exc}", _code_for(exc), retryable=exc.retryable)
        except Exception:  # noqa: BLE001
            logger.warning("Query %s failed in the engine", ir.operation, exc_info=True)
            return self._error(
                RUN_QUERY_TOOL.name,
                "The query engine could not run this query; the details are in the server log. Change the query or answer with the results you have.",
                ToolErrorCode.INTERNAL,
            )
        cap = min(self.max_rows_to_model, spec.max_inline_rows)
        limit_requested = "limit" in arguments
        evidence = query_evidence(
            requested,
            ir,
            result,
            sql,
            snapshot=self.snapshot,
            semantics=self.semantics,
            business_timezone=self.business_timezone,
            max_rows=cap,
            limit_requested=limit_requested,
        )
        copies = self._copied_rows(ir)
        if copies:
            evidence["copied_rows"] = copies
        evidence_id = evidence["evidence_id"]
        is_trend = isinstance(ir, SERIES_IRS)
        requested_cut = is_requested_cut(ir, result, limit_requested)
        shown = shown_rows(ir, result, cap)
        withheld_reason = "" if self.raw_record_egress else self._row_level_reason(ir, semantic_version_id, spec.timeout_seconds)
        withheld = bool(withheld_reason)
        evidence["rows_withheld"] = withheld
        self._results[evidence_id] = evidence
        rows_shown = 0 if withheld else len(shown)
        truncated = (result.truncated and not requested_cut) or len(shown) < result.row_count
        status = "empty" if result.row_count == 0 else "partial" if truncated else "success"
        payload = _success(
            f"{result.row_count} row(s) from {ir.operation}" + (" (truncated)" if truncated else ""),
            result.snapshot_id,
            [evidence_id],
            {
                "evidence_id": evidence_id,
                "columns": list(result.columns),
                "rows": [] if withheld else [list(r) for r in shown],
                "row_count": result.row_count,
                "rows_shown": rows_shown,
                "truncated": truncated,
                "coverage": {"rows_returned": rows_shown, "total_rows_known": not result.truncated, "truncated": truncated},
            },
            status=status,
        )
        if ir.operation in SKILLS:
            payload["reads"] = SKILLS[ir.operation].reads
        notes: list[str] = [] if withheld else list(result.notes)
        mix = "" if withheld else mix_caution(self.engine, self.snapshot, ir, result, semantic_version_id, spec.timeout_seconds, self.business_timezone)
        if mix:
            evidence["cautions"] = [*(evidence.get("cautions") or ()), mix]
            notes.append(mix)
        if withheld:
            payload["rows_withheld"] = True
            notes.append(
                f"The data policy keeps row-level values out of the model: {withheld_reason} The person sees them: "
                f"where a value belongs in your answer, write {sealed_reference(evidence_id, 0, str(result.columns[-1]) if result.columns else 'column')} "
                f"with the row (from r0, in the query's order, up to r{max(len(shown) - 1, 0)}) and the column as listed, "
                "and the app fills it in. You can't see, compare or compute with these values yourself, so never guess "
                "them or describe them as large or small; calculate takes them and returns a withheld result."
            )
        if copies:
            notes.append(
                f"Table {copies['table']} has {copies['rows']:,} {'row that is an exact copy' if copies['rows'] == 1 else 'rows that are exact copies'} "
                "of another row, and this result counts each copy. If a copy is the same record twice, run the query again "
                "with distinct_rows set to true."
            )
        if is_trend and truncated:
            notes.append(
                f"These are the first {len(shown)} periods from starting_from. For later ones move starting_from on or use a coarser grain."
                if getattr(ir, "starting_from", "")
                else f"These are the most recent {len(shown)} periods. For earlier ones use a coarser grain or starting_from."
            )
        elif requested_cut:
            notes.append(
                f"These are the {result.row_count} rows the query's limit asked for; more rows matched. "
                "Report them as a top or first list, not as a total."
            )
        elif result.truncated:
            notes.append(
                f"More than {result.row_count} rows matched, so only the first {result.row_count} were returned. "
                "Totals or counts taken from these rows are incomplete: aggregate in the query or narrow the filters."
            )
        if notes:
            payload["note"] = " ".join(notes)
        return ToolOutcome(
            content=_cap(payload, spec.max_inline_bytes),
            is_error=False,
            summary={
                "tool": RUN_QUERY_TOOL.name,
                "ok": True,
                "status": status,
                "cache_hit": result.cache_hit,
                "operation": ir.operation,
                "purpose": evidence["purpose"],
                "row_count": result.row_count,
                "evidence_id": evidence_id,
                "execution_ms": result.execution_ms,
            },
            evidence=evidence,
        )
