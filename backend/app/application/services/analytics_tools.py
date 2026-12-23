import hashlib
import json
import logging
import math
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timezone
from decimal import Decimal, DivisionByZero, InvalidOperation
from enum import Enum
from typing import Any

from opentelemetry import trace

from app.application.ports.providers import ToolCallResult, ToolDefinition
from app.application.ports.query import QueryResult, RecordCounts, SnapshotQueryPort
from app.application.services.charts import build_answer_charts
from app.application.services.dashboard_desk import DASHBOARD_TOOLS, EDIT_DASHBOARD_TOOL, READ_DASHBOARD_TOOL, DashboardDesk
from app.application.services.profiling import detect_currency
from app.application.services.sealed_values import shown_value
from app.application.services.text_utils import sealed_reference
from app.application.services.why_changed import ALL_SEGMENTS, BLANK_SEGMENT, DimensionVerdict, Kind, Segment, decompose, drivers
from app.application.services.semantic_metrics import (
    MetricDefinitionError,
    definition_filters,
    metric_parts,
    resolve_metric_refs,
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
    MAX_ASSUMPTION_CHOICES,
    MAX_ASSUMPTIONS,
    MAX_EXPLAIN_DIMENSIONS,
    DEFAULT_MIN_SHARE,
    MAX_MIN_SHARE,
    CARD_TITLE_CHARS,
    DATASET_NOTE_CHARS,
    MAX_PROPOSED_CARDS,
    DEFAULT_GLOBAL_LIMITS,
    DISPLAY_NAME_CHARS,
    ERROR_DETAIL_CHARS,
    LOG_EXCERPT_CHARS,
    PUBLIC_ERROR_CHARS,
    ROW_LEVEL_MIN_GROUPS,
    ROW_LEVEL_SHEET_REPEATS,
)
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE, business_date
from app.domain.periods import TIME_FRAME_KINDS, TIME_FRAME_UNITS
from app.domain.polarity import POLARITIES
from app.domain.query_ir import (
    MAX_COHORT_PERIODS,
    MAX_FORECAST_HORIZON,
    MAX_LOOKUPS,
    SERIES_IRS,
    ForecastQueryIR,
    AggregateQueryIR,
    ComparePeriodsQueryIR,
    Lookup,
    MAX_BUCKETS,
    MAX_PERIOD_COUNT,
    MAX_QUERY_ROWS,
    AggregateFunction,
    AggregateMetricSpec,
    DistributionQueryIR,
    FilterOperator,
    FilterPredicate,
    OutliersQueryIR,
    PercentilesQueryIR,
    QueryIR,
    QueryIRParseError,
    ReconciliationLookupQueryIR,
    parse_query_ir,
    query_ir_to_dict,
)

logger = logging.getLogger(__name__)
_tracer = trace.get_tracer("stitch.query")
_RANGES = frozenset({FilterOperator.GT, FilterOperator.GTE, FilterOperator.LT, FilterOperator.LTE})
_PICKS = frozenset({FilterOperator.EQ, FilterOperator.IN})
_COUNTING = frozenset({AggregateFunction.COUNT, AggregateFunction.COUNT_DISTINCT})
_ADDING = frozenset({AggregateFunction.SUM, AggregateFunction.COUNT})
_ADDING_OPERATIONS = frozenset({"sum", "difference"})
_COPY_SENSITIVE = frozenset({AggregateFunction.SUM, AggregateFunction.COUNT, AggregateFunction.AVG})


def _column_details(snapshot: dict[str, Any], table_id: str) -> dict[str, dict[str, Any]]:
    details: dict[str, dict[str, Any]] = {}
    for table in snapshot.get("table_details") or []:
        own = table.get("name") == table_id
        for column in table.get("columns") or []:
            details[str(column.get("name")) if own else f"{table.get('name')}.{column.get('name')}"] = column
    return details


_VALUE_COLUMNS = {
    "distribution": ("bucket_min", "bucket_max", "min_val", "max_val", "avg_val"),
    "percentiles": (),
    "outliers": ("q1", "q3", "lower_bound", "upper_bound", "min_value", "max_value"),
}


def _metric_currencies(ir: QueryIR, snapshot: dict[str, Any]) -> dict[str, str]:
    currency_of = {name: column.get("currency") for name, column in _column_details(snapshot, getattr(ir, "table_id", "")).items()}
    metric = getattr(ir, "metric", None)
    specs = [*getattr(ir, "metrics", ()), *([metric] if isinstance(metric, AggregateMetricSpec) else [])]
    found = {m.alias: detect_currency(m.field_id, currency_of[m.field_id]) for m in specs if m.func not in _COUNTING and m.field_id in currency_of}
    if isinstance(ir, ComparePeriodsQueryIR):
        found = {column: found.get(ir.metric.alias) for column in ("current_value", "previous_value")}
    elif isinstance(ir, SERIES_IRS):
        found |= {column: found.get(ir.metric.alias) for column in ("moving_average", "change", "running_total", "forecast", "lower", "upper", "expected")}
    elif isinstance(ir, (DistributionQueryIR, PercentilesQueryIR, OutliersQueryIR)) and ir.field_id in currency_of:
        currency = detect_currency(ir.field_id, currency_of[ir.field_id])
        found = {column: currency for column in _VALUE_COLUMNS[ir.operation]} | (
            {f"p{format(p * 100, 'g').replace('.', '_')}": currency for p in ir.percentiles} if isinstance(ir, PercentilesQueryIR) else {}
        )
    return {column: currency for column, currency in found.items() if currency}


def _counts_every_row(ir: QueryIR) -> bool:
    metric = getattr(ir, "metric", None)
    specs = [*getattr(ir, "metrics", ()), *([metric] if isinstance(metric, AggregateMetricSpec) else [])]
    return any(m.func in _COPY_SENSITIVE for m in specs)


def copied_rows_notes(evidence: list[dict[str, Any]], cited: Iterable[str]) -> list[str]:
    by_id = {str(item.get("evidence_id")): item for item in evidence}
    tables: dict[str, int] = {}
    seen: set[str] = set()
    waiting = list(cited)
    while waiting:
        evidence_id = waiting.pop()
        item = by_id.get(evidence_id)
        if item is None or evidence_id in seen:
            continue
        seen.add(evidence_id)
        copied = item.get("copied_rows") or {}
        if copied.get("rows"):
            tables[str(copied["table"])] = int(copied["rows"])
        waiting += [str(source["evidence_id"]) for source in item.get("inputs") or ()]
    return [
        f"Table {name} has {rows:,} {'row that is an exact copy' if rows == 1 else 'rows that are exact copies'} of another row; "
        f"a sum, count or average taken straight from it counts each copy again."
        for name, rows in sorted(tables.items())
    ]


def _additive_columns(ir: QueryIR) -> list[str]:
    metric = getattr(ir, "metric", None)
    specs = [*getattr(ir, "metrics", ()), *([metric] if isinstance(metric, AggregateMetricSpec) else [])]
    additive = [m.alias for m in specs if m.func in _ADDING]
    if isinstance(ir, ForecastQueryIR):
        return [*additive, "forecast"] if additive else []
    if isinstance(ir, ComparePeriodsQueryIR):
        return ["current_value", "previous_value"] if additive else []
    return additive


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

MAX_ROWS_TO_MODEL = 50

_STRING_LIST = {"type": "array", "items": {"type": "string"}}
_METRIC = {
    "type": "object",
    "description": "Either metric_id (an approved metric) or func and field_id.",
    "properties": {
        "alias": {"type": "string", "description": "Output column name for the result, e.g. total_amount."},
        "metric_id": {
            "type": "string",
            "description": "An approved metric's metric_id: computed exactly as approved, including its filters.",
        },
        "func": {"type": "string", "enum": [f.value for f in AggregateFunction]},
        "field_id": {"type": "string", "description": "Column to aggregate; '*' with count counts rows."},
        "polarity": {
            "type": "string",
            "enum": list(POLARITIES),
            "description": (
                "Whether a rise in this figure, with these filters, is good news for the business: revenue "
                "higher_is_better, refunded orders or delivery days lower_is_better, temperature neutral."
            ),
        },
    },
    "required": ["alias"],
}

RUN_QUERY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "operation": {
            "type": "string",
            "enum": [
                "aggregate",
                "detail",
                "compare_periods",
                "contribution_breakdown",
                "distribution",
                "reconciliation_lookup",
                "trend",
                "forecast",
                "anomalies",
                "percentiles",
                "outliers",
                "cohort_retention",
            ],
            "description": (
                "aggregate: metrics grouped by columns. detail: raw rows. compare_periods: one metric for two "
                "date ranges; an empty range is 0 for sum and count, and calculate gives the change. contribution_breakdown: one metric per value of a dimension, largest first, with share as a fraction of the total over every value. "
                "distribution: for a numeric column, a histogram with `buckets` bins plus min/max/avg/count; for other "
                "columns, min/max/count/distinct count. reconciliation_lookup: join two tables on a key "
                "and compare amount totals, largest variance first, with mismatched_keys and keys_compared counted over every key; "
                "each filter applies to whichever table has that column. "
                "trend: one metric per day, week, month, quarter or year, every period from the first to the last (a period "
                "with no rows is 0 for sum and count, null otherwise), with its moving average over `window` periods, the "
                "change from the period before, and growth as a fraction of the size of the period before (0.18 means +18%); "
                "for sum and count it also gives running_total, the total from the first period up to that one; "
                "when there are more periods than fit, the most recent are kept. "
                "percentiles: chosen percentiles of a numeric column (median is 0.5), overall or per group. "
                "forecast: the metric per period like trend, then `horizon` periods ahead with lower and upper bounds (95%), the "
                "method picked by testing each on the latest periods, and its backtest_error (mean absolute error as a share of the "
                "values). anomalies: the metric per period with the value expected from the 12 periods before, how many standard "
                "deviations it lies away (score) and unusual when that is 3 or more; the first 6 periods have too little history. "
                "outliers: how many values of a numeric column lie beyond 1.5 interquartile ranges, with the bounds. "
                "cohort_retention: groups each entity_field value (a customer, a user) by the period of its first row, then for "
                "that period and each of the next `periods` periods counts how many of them have a row again: one line per "
                "cohort and period_number (0 is the first period), with cohort_size, active_count and retention as a fraction "
                "of cohort_size (0.4 means 40%); periods not reached yet are left out."
            ),
        },
        "purpose": {"type": "string", "description": "One sentence: what this query is for."},
        "period": {
            "type": "object",
            "description": (
                "Set whenever the question limits the dates, so a dashboard card made from this answer keeps meaning the "
                "same dates. kind relative: the words move with today (last month, the past 30 days, this year so far, "
                "yesterday, the quarter to date). kind fixed: the words name dates on the calendar (March 2026, Q1, 2025, "
                "since 1 June). unit and count say how it was named: last 3 months is month and 3, yesterday is day and 1."
            ),
            "properties": {
                "kind": {"type": "string", "enum": list(TIME_FRAME_KINDS)},
                "unit": {"type": "string", "enum": list(TIME_FRAME_UNITS)},
                "count": {"type": "integer", "minimum": 1, "maximum": MAX_PERIOD_COUNT},
                "column": {
                    "type": "string",
                    "description": "Only when the dates are limited through a column that is not a date, such as a year or month number.",
                },
            },
            "required": ["kind"],
        },
        "table_id": {"type": "string", "description": "Table name, as the dataset lists it."},
        "distinct_rows": {
            "type": "boolean",
            "description": (
                "Count each row of table_id once when the table holds exact copies of a row (the dataset says how many): "
                "set it when a copy is the same record twice, as from a double export. Not for reconciliation_lookup."
            ),
        },
        "lookups": {
            "type": "array",
            "maxItems": MAX_LOOKUPS,
            "description": (
                "Bring in columns of other tables, matched row by row: on is a column of table_id, key the matching column "
                "of the other table, whose values must be unique. Name a looked-up column as table.column anywhere a column "
                "goes (group_by, filters, metrics). Every row of table_id is kept once, so totals stay the same; rows with no "
                "match group under null. Not for reconciliation_lookup."
            ),
            "items": {
                "type": "object",
                "properties": {"table_id": {"type": "string"}, "on": {"type": "string"}, "key": {"type": "string"}},
                "required": ["table_id", "on", "key"],
            },
        },
        "metrics": {"type": "array", "items": _METRIC, "description": "aggregate only."},
        "metric": {**_METRIC, "description": "compare_periods, contribution_breakdown, trend, forecast and anomalies."},
        "horizon": {"type": "integer", "minimum": 1, "maximum": MAX_FORECAST_HORIZON, "description": "forecast only: periods ahead."},
        "entity_field": {"type": "string", "description": "cohort_retention only: the column that names who returns, such as customer_id."},
        "periods": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_COHORT_PERIODS,
            "description": "cohort_retention only: periods after the first to follow; default 6.",
        },
        "cohorts_from": {
            "type": "string",
            "description": (
                "cohort_retention only: ISO date; keep only cohorts whose first period starts on or after it. Use this, "
                "not a date filter, to pick cohorts: a date filter hides earlier rows, so a returning customer looks new."
            ),
        },
        "cohorts_to": {"type": "string", "description": "cohort_retention only: ISO date; keep only cohorts whose first period is on or before it."},
        "group_by": {**_STRING_LIST, "description": "aggregate, compare_periods, percentiles and outliers (one column for outliers)."},
        "select_fields": {**_STRING_LIST, "description": "detail only."},
        "filters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field_id": {"type": "string"},
                    "op": {"type": "string", "enum": [o.value for o in FilterOperator]},
                    "value": {
                        "anyOf": [
                            {"type": "string"},
                            {"type": "number"},
                            {"type": "boolean"},
                            {"type": "array", "items": {"type": "string"}},
                        ],
                        "description": "Omit for is_null / is_not_null; a list for 'in'. On a date column a date-only value means that whole day.",
                    },
                },
                "required": ["field_id", "op"],
            },
        },
        "order_by": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field_id": {"type": "string", "description": "A metric alias or group_by column."},
                    "direction": {"type": "string", "enum": ["asc", "desc"]},
                },
                "required": ["field_id"],
            },
        },
        "date_field": {
            "type": "string",
            "description": (
                "compare_periods, trend, forecast, anomalies and cohort_retention. A text column is read as ISO dates, honouring any time zone offset; "
                "unreadable_dates then counts the rows whose date could not be read, which are left out."
            ),
        },
        "grain": {"type": "string", "enum": ["day", "week", "month", "quarter", "year"], "description": "trend, forecast and anomalies (default month, day for anomalies); cohort_retention takes day, week, month or quarter."},
        "window": {"type": "integer", "description": "trend only: periods in the moving average, 1-24; default 3."},
        "percentiles": {
            "type": "array",
            "items": {"type": "number"},
            "description": "percentiles only: up to 5 values between 0 and 1; default [0.25, 0.5, 0.75, 0.9].",
        },
        "current_start": {"type": "string", "description": "ISO date, compare_periods only: the first day included."},
        "current_end": {"type": "string", "description": "ISO date, compare_periods only: the last day included (March ends 2026-03-31)."},
        "previous_start": {"type": "string", "description": "ISO date, compare_periods only: the first day included."},
        "previous_end": {"type": "string", "description": "ISO date, compare_periods only: the last day included."},
        "dimension_field": {"type": "string", "description": "contribution_breakdown only."},
        "field_id": {"type": "string", "description": "distribution, percentiles and outliers."},
        "buckets": {"type": "integer", "description": f"distribution only, 1-{MAX_BUCKETS}."},
        "left_table_id": {"type": "string", "description": "reconciliation_lookup only."},
        "right_table_id": {"type": "string", "description": "reconciliation_lookup only."},
        "left_key": {"type": "string", "description": "reconciliation_lookup only."},
        "right_key": {"type": "string", "description": "reconciliation_lookup only."},
        "left_amount_field": {"type": "string", "description": "reconciliation_lookup only."},
        "right_amount_field": {"type": "string", "description": "reconciliation_lookup only."},
        "limit": {"type": "integer", "description": "Maximum rows, 1-1000."},
    },
    "required": ["operation", "purpose"],
}

INSPECT_SCHEMA_TOOL = ToolDefinition(
    name="inspect_schema",
    description=(
        "List the tables in the dataset snapshot bound to this run, with column names, types, row counts and "
        "any approved metric definitions. Call this before writing queries. Pass table_id to see one table "
        "when the full schema is too large."
    ),
    parameters_schema={
        "type": "object",
        "properties": {"table_id": {"type": "string", "description": "Only describe this table."}},
    },
    strict=False,
)

RUN_QUERY_TOOL = ToolDefinition(
    name="run_query_ir",
    description=(
        "Run a read-only, typed query against the bound dataset snapshot and get the result rows plus an "
        "evidence_id. Use only the table and column names the dataset lists. Raw SQL is not accepted. "
        "Values of individual records (detail queries, a grouping or filter that picks out single people or orders) "
        "are withheld from you by the data policy; the person still sees them through placeholders, as the result's note explains.\n"
        "Each operation accepts only its own parameters, plus filters, limit, purpose and period; anything else is rejected:\n"
        "- aggregate: table_id, metrics, group_by, order_by\n"
        "- detail: table_id, select_fields, order_by\n"
        "- compare_periods: table_id, date_field, metric, current_start, current_end, previous_start, previous_end, group_by\n"
        "- contribution_breakdown: table_id, metric, dimension_field\n"
        "- distribution: table_id, field_id, buckets\n"
        "- reconciliation_lookup: left_table_id, right_table_id, left_key, right_key, left_amount_field, right_amount_field\n"
        "- trend: table_id, date_field, metric, grain, window\n"
        "- percentiles: table_id, field_id, percentiles, group_by\n"
        "- outliers: table_id, field_id, group_by\n"
        "sum and avg need a numeric column. count counts the rows where field_id is not null; field_id '*' counts all rows.\n"
        "When an approved metric fits, use it instead of func and field_id: "
        '{"alias": "net_sales", "metric_id": "<metric_id>"}. It is computed exactly as approved, including its filters; '
        "set table_id to the metric's table, and put metrics with different filters in separate queries.\n"
        "Example, revenue by region, largest first: "
        '{"operation": "aggregate", "purpose": "Revenue by region", "table_id": "orders", '
        '"metrics": [{"alias": "revenue", "func": "sum", "field_id": "amount"}], "group_by": ["region"], '
        '"order_by": [{"field_id": "revenue", "direction": "desc"}]}\n'
        "Example, this March against last March: "
        '{"operation": "compare_periods", "purpose": "March revenue year on year", "table_id": "orders", '
        '"date_field": "order_date", "metric": {"alias": "revenue", "func": "sum", "field_id": "amount"}, '
        '"current_start": "2026-03-01", "current_end": "2026-03-31", "previous_start": "2025-03-01", "previous_end": "2025-03-31", '
        '"period": {"kind": "fixed", "unit": "month", "count": 1}}\n'
        "compare_periods start and end dates are both inclusive: a date-only end covers that whole day.\n"
        "Example, monthly revenue with a 3-month moving average and month-on-month growth: "
        '{"operation": "trend", "purpose": "Monthly revenue trend", "table_id": "orders", "date_field": "order_date", '
        '"metric": {"alias": "revenue", "func": "sum", "field_id": "amount"}, "grain": "month", "window": 3}\n'
        "Example, revenue by customer segment when segment lives in another table: "
        '{"operation": "aggregate", "purpose": "Revenue by customer segment", "table_id": "orders", '
        '"lookups": [{"table_id": "customers", "on": "customer_id", "key": "customer_id"}], '
        '"metrics": [{"alias": "revenue", "func": "sum", "field_id": "amount"}], "group_by": ["customers.segment"]}'
    ),
    parameters_schema=RUN_QUERY_SCHEMA,
    strict=False,
)


CALCULATE_TOOL = ToolDefinition(
    name="calculate",
    description=(
        "Compute a figure from values already returned by run_query_ir, so derived numbers are traceable. "
        "operation is sum, difference (a - b), ratio (a / b) or percent_change ((a - b) / |b| * 100, a = current, "
        "b = baseline, so a loss shrinking from -100 to -50 is +50). Each value names an evidence_id, a 0-based row in that result and a column, "
        "or is a fixed number: {\"days\": {\"start\", \"end\"}} counts the calendar days from start to end inclusive (February 2026 is 28), "
        "and {\"number\", \"label\"} is any other fixed number with what it is, such as 7 days in a week. Average per day in February: "
        "ratio of February's total and its days. Returns a new evidence_id to cite. Never do arithmetic in text instead."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "operation": {"type": "string", "enum": ["sum", "difference", "ratio", "percent_change"]},
            "purpose": {"type": "string"},
            "values": {
                "type": "array",
                "minItems": 1,
                "maxItems": 50,
                "items": {
                    "type": "object",
                    "properties": {
                        "evidence_id": {"type": "string"},
                        "row": {"type": "integer", "minimum": 0},
                        "column": {"type": "string"},
                        "days": {
                            "type": "object",
                            "properties": {"start": {"type": "string"}, "end": {"type": "string"}},
                            "required": ["start", "end"],
                        },
                        "number": {"type": "number"},
                        "label": {"type": "string"},
                    },
                    "description": "A result cell (evidence_id, row, column), or a fixed number (days, or number with label).",
                },
            },
        },
        "required": ["operation", "values", "purpose"],
    },
    strict=False,
)
ASK_USER_TOOL = ToolDefinition(
    name="ask_user",
    description=(
        "Put one short question to the person and wait for the reply. Only for a question with two readings that give "
        "clearly different figures, when neither the data, the notes nor the conversation settles it."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "One question, in the person's language, that names the readings to choose from.",
            }
        },
        "required": ["question"],
    },
    strict=False,
)
REMEMBER_TOOL = ToolDefinition(
    name="remember",
    description=(
        "Keep a rule, definition or correction the person gave about this data so every later question applies it, "
        "in this conversation and in new ones: which rows to leave out, what a column or term means, which figure "
        "to use. Only for what the person says should hold from now on, never for a filter they want for one "
        "question or something you worked out. The person sees what you kept and can undo it."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "note": {
                "type": "string",
                "description": (
                    f"The rule as one sentence that stands alone, in the person's language, naming the columns and "
                    f"values it is about (at most {DATASET_NOTE_CHARS} characters)."
                ),
            }
        },
        "required": ["note"],
    },
    strict=False,
)
PROPOSE_DASHBOARD_TOOL = ToolDefinition(
    name="propose_dashboard",
    description=(
        "Lay out a dashboard the person asked for, from results of this run: run the queries for each card first, "
        "then name them here. A card is one result: a one-row result shows as a figure (name its column), a longer "
        "one as a chart or table. The person sees a preview and decides whether to create it; nothing is saved by "
        "this call. Calling it again replaces the earlier proposal."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": f"The dashboard's name, at most {DISPLAY_NAME_CHARS} characters."},
            "cards": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_PROPOSED_CARDS,
                "description": "In the order they should appear: the headline figures first.",
                "items": {
                    "type": "object",
                    "properties": {
                        "evidence_id": {"type": "string", "description": "A result of run_query_ir or calculate in this run."},
                        "title": {"type": "string", "description": f"What the card shows, at most {CARD_TITLE_CHARS} characters."},
                        "column": {"type": "string", "description": "One-row results only: the value to show as the figure."},
                    },
                    "required": ["evidence_id", "title"],
                },
            },
        },
        "required": ["name", "cards"],
    },
    strict=False,
)
_EXPLAIN_KEYS = frozenset({"table_id", "date_field", "metric", "current_start", "current_end", "previous_start", "previous_end", "filters", "period", "purpose"})
EXPLAIN_CHANGE_TOOL = ToolDefinition(
    name="explain_change",
    description=(
        "Explain why a figure changed between two periods, computed in code. For each column in dimensions the change is "
        "split across its values: a ratio or average into mix (values gaining or losing share) and rate (the figure moving "
        "inside each value); a sum or count into volume (more or fewer rows) and rate (more or less per row). Values that "
        "moved more than their size explains are ranked as drivers, each column is marked as explaining the change or "
        "ruled out, and values too small to judge are pooled. metric: sum, count, avg or metric_id. For a rate built from "
        "two columns set per to what it is divided by (metric sum of converted, per count of visits). Dates are inclusive "
        "ISO dates; filters and period as in run_query_ir. Returns an evidence_id to cite."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "purpose": {"type": "string"},
            "table_id": {"type": "string"},
            "date_field": {"type": "string"},
            "metric": {"type": "object", "description": "As in run_query_ir: alias with func and field_id, or metric_id."},
            "per": {"type": "object", "properties": {"func": {"type": "string", "enum": ["sum", "count"]}, "field_id": {"type": "string"}}},
            "dimensions": {"type": "array", "minItems": 1, "maxItems": MAX_EXPLAIN_DIMENSIONS, "items": {"type": "string"}},
            "current_start": {"type": "string"},
            "current_end": {"type": "string"},
            "previous_start": {"type": "string"},
            "previous_end": {"type": "string"},
            "filters": {"type": "array", "items": {"type": "object"}},
            "period": {"type": "object"},
            "min_share": {
                "type": "number",
                "minimum": 0,
                "maximum": MAX_MIN_SHARE,
                "description": f"Values below this share of the rows in both periods are pooled; default {DEFAULT_MIN_SHARE}.",
            },
        },
        "required": ["purpose", "table_id", "date_field", "metric", "dimensions", "current_start", "current_end", "previous_start", "previous_end"],
    },
    strict=False,
)
STATE_ASSUMPTIONS_TOOL = ToolDefinition(
    name="state_assumptions",
    description=(
        "Show the person the readings you chose where the question left room, so they can flip one and get the answer "
        "again: about is period (which dates), rows (which rows count), definition (what a measure means) or grain (level "
        "of detail). Only readings that change the figures. Call it once your results are in; a new call replaces the list."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "assumptions": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_ASSUMPTIONS,
                "items": {
                    "type": "object",
                    "properties": {
                        "about": {"type": "string", "enum": list(ASSUMPTION_TOPICS)},
                        "assumed": {"type": "string", "description": "The reading you took, a short phrase in the person's language."},
                        "alternatives": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": MAX_ASSUMPTION_CHOICES,
                            "items": {"type": "string"},
                            "description": "Other readings the person may have meant, each a short phrase to tap.",
                        },
                        "evidence_ids": {"type": "array", "minItems": 1, "items": {"type": "string"}, "description": "Results that rest on it."},
                    },
                    "required": ["about", "assumed", "alternatives", "evidence_ids"],
                },
            }
        },
        "required": ["assumptions"],
    },
    strict=False,
)
QUERY_TOOLS = (RUN_QUERY_TOOL, CALCULATE_TOOL, EXPLAIN_CHANGE_TOOL)
_PAIRWISE_OPERATIONS = ("difference", "ratio", "percent_change")
CALCULATED_PREFIX = "calculate_"
MAX_CALCULATE_REFS = 50
MAX_CONSTANT_DAYS = 3660
MAX_CONSTANT_LABEL = 80
PAIRWISE_REFS = 2


class ToolEffect(str, Enum):
    READ = "read"
    COMPUTE = "compute"
    WRITE = "write"


@dataclass(frozen=True, slots=True)
class ToolSpec:
    definition: ToolDefinition
    version: str
    effect: ToolEffect
    timeout_seconds: int
    max_inline_rows: int
    max_inline_bytes: int
    retry_class: str
    max_argument_bytes: int = 16_384


_INLINE_BYTES = DEFAULT_GLOBAL_LIMITS.max_model_tool_result_bytes
TOOL_SPECS: dict[str, ToolSpec] = {
    spec.definition.name: spec
    for spec in (
        ToolSpec(INSPECT_SCHEMA_TOOL, "1", ToolEffect.READ, 5, 0, _INLINE_BYTES, "idempotent"),
        ToolSpec(RUN_QUERY_TOOL, "1", ToolEffect.READ, DEFAULT_GLOBAL_LIMITS.query_timeout_seconds, MAX_ROWS_TO_MODEL, _INLINE_BYTES, "idempotent"),
        ToolSpec(CALCULATE_TOOL, "1", ToolEffect.COMPUTE, 5, 1, _INLINE_BYTES, "idempotent"),
        ToolSpec(
            EXPLAIN_CHANGE_TOOL, "1", ToolEffect.READ, DEFAULT_GLOBAL_LIMITS.query_timeout_seconds, MAX_ROWS_TO_MODEL, _INLINE_BYTES, "idempotent"
        ),
        ToolSpec(PROPOSE_DASHBOARD_TOOL, "1", ToolEffect.COMPUTE, 5, 0, _INLINE_BYTES, "idempotent", max_argument_bytes=8_192),
        ToolSpec(REMEMBER_TOOL, "1", ToolEffect.WRITE, 5, 0, _INLINE_BYTES, "deduplicated", max_argument_bytes=2_048),
        ToolSpec(READ_DASHBOARD_TOOL, "1", ToolEffect.READ, 5, 0, _INLINE_BYTES, "idempotent", max_argument_bytes=512),
        ToolSpec(EDIT_DASHBOARD_TOOL, "1", ToolEffect.WRITE, 5, 0, _INLINE_BYTES, "versioned", max_argument_bytes=16_384),
        ToolSpec(STATE_ASSUMPTIONS_TOOL, "1", ToolEffect.COMPUTE, 5, 0, _INLINE_BYTES, "idempotent", max_argument_bytes=4_096),
    )
}


def _metric_spec_objects(ir: Any) -> list[Any]:
    specs = list(getattr(ir, "metrics", ()) or ())
    single = getattr(ir, "metric", None)
    if single is not None:
        specs.append(single)
    return specs


def matched_metric_ids(ir: Any, semantics: dict[str, Any] | None) -> list[str]:
    definitions = (semantics or {}).get("metrics") or []
    query_filters = set(getattr(ir, "filters", ()) or ())
    found: list[str] = [spec.metric_id for spec in _metric_spec_objects(ir) if spec.metric_id]
    for spec in _metric_spec_objects(ir):
        if spec.metric_id:
            continue
        table = str(getattr(ir, "table_id", "") or "")
        matches: list[tuple[str, frozenset[Any]]] = []
        for definition in definitions:
            if definition.get("grain") != table:
                continue
            try:
                d_func, d_field = metric_parts(definition)
                d_filters = frozenset(definition_filters(definition))
            except MetricDefinitionError:
                continue
            if (d_func, d_field) == (spec.func, spec.field_id) and d_filters <= query_filters:
                matches.append((str(definition.get("metric_id") or definition.get("display_name") or ""), d_filters))
        found.extend(mid for mid, f in matches if not any(f < other for _, other in matches))
    return list(dict.fromkeys(m for m in found if m))


def args_fingerprint(name: str, arguments: dict[str, Any]) -> str:
    return hashlib.sha256((name + json.dumps(arguments, sort_keys=True, default=str)).encode("utf-8")).hexdigest()[:32]


def cell_number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


_JS_SAFE_INTEGER = 2**53 - 1


def json_number(value: Any) -> Any:
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > _JS_SAFE_INTEGER:
        return str(value)
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() and Decimal(repr(float(value))) == value else str(value)
    return value


def _plain(number: Decimal) -> str:
    try:
        number = number.quantize(Decimal(1).scaleb(min(-10, number.adjusted() - 9)))
    except InvalidOperation:
        pass
    text = format(number.normalize(), "f")
    return "0" if text in ("-0", "") else text


def arithmetic(operation: str, numbers: list[Decimal]) -> Decimal:
    if operation == "sum":
        return sum(numbers, Decimal(0))
    current, baseline = numbers
    if operation == "difference":
        return current - baseline
    if baseline == 0:
        raise DivisionByZero
    return current / baseline if operation == "ratio" else (current - baseline) / abs(baseline) * 100


def _is_requested_cut(ir: QueryIR, result: QueryResult, limit_requested: bool) -> bool:
    return result.truncated and limit_requested and not isinstance(ir, SERIES_IRS) and result.row_count == getattr(ir, "limit", None)


def _shown_rows(ir: QueryIR, result: QueryResult, max_rows: int) -> tuple[tuple[Any, ...], ...]:
    return result.rows[-max_rows:] if isinstance(ir, SERIES_IRS) else result.rows[:max_rows]


def query_evidence(
    requested: QueryIR,
    ir: QueryIR,
    result: QueryResult,
    sql: str,
    *,
    snapshot: dict[str, Any],
    semantics: dict[str, Any] | None,
    business_timezone: str,
    max_rows: int,
    limit_requested: bool,
) -> dict[str, Any]:
    query = query_ir_to_dict(requested)
    if not limit_requested:
        query.pop("limit")
    return {
        "evidence_id": "ev_" + hashlib.sha256(f"{result.query_ir_hash}:{result.result_hash}".encode("utf-8")).hexdigest()[:12],
        "operation": ir.operation,
        "purpose": ir.purpose,
        "currencies": _metric_currencies(ir, snapshot),
        "additive_columns": _additive_columns(ir),
        "query_ir": query,
        "query_ir_hash": result.query_ir_hash,
        "compiler_version": result.compiler_version,
        "result_hash": result.result_hash,
        "sql": sql,
        "row_count": result.row_count,
        "truncated": result.truncated and not _is_requested_cut(ir, result, limit_requested),
        "snapshot_id": result.snapshot_id,
        "execution_ms": result.execution_ms,
        "semantic_version_id": result.semantic_version_id or None,
        "metric_ids": matched_metric_ids(ir, semantics),
        "business_timezone": business_timezone,
        "cache_hit": result.cache_hit,
        "columns": list(result.columns),
        "rows": json.loads(json.dumps([[json_number(v) for v in r] for r in _shown_rows(ir, result, max_rows)], default=str)),
    }


def calculated_evidence(
    operation: str, operands: list[dict[str, Any]], *, purpose: str, snapshot_id: Any, sealed: bool = False
) -> dict[str, Any]:
    result_text = _plain(arithmetic(operation, [Decimal(item["value"]) for item in operands]))
    formula = f"{operation}(" + ", ".join(_operand_text(item) for item in operands) + ")"
    inputs = [item for item in operands if "evidence_id" in item]
    constants = [{"position": at, "value": item["value"], "label": item["label"]} for at, item in enumerate(operands) if "evidence_id" not in item]
    return {
        "evidence_id": "ev_" + hashlib.sha256(f"{formula}:{result_text}".encode("utf-8")).hexdigest()[:12],
        "operation": f"{CALCULATED_PREFIX}{operation}",
        "purpose": purpose,
        "query_ir_hash": hashlib.sha256(json.dumps(operands, sort_keys=True).encode("utf-8")).hexdigest(),
        "result_hash": hashlib.sha256(result_text.encode("utf-8")).hexdigest(),
        "sql": formula,
        "row_count": 1,
        "truncated": False,
        "snapshot_id": snapshot_id,
        "execution_ms": 0,
        "columns": ["result"],
        "rows": [[result_text]],
        "rows_withheld": sealed,
        "inputs": inputs,
        **({"constants": constants} if constants else {}),
        "additive_columns": ["result"] if operation in _ADDING_OPERATIONS else [],
    }


def _operand_text(item: dict[str, Any]) -> str:
    return f"{item['evidence_id']}[{item['row']}].{item['column']}" if "evidence_id" in item else f"{item['value']} ({item['label']})"


def constant_operand(ref: dict[str, Any]) -> dict[str, str]:
    if "days" in ref:
        span = ref["days"] if isinstance(ref["days"], dict) else {}
        try:
            start, end = date.fromisoformat(str(span.get("start"))), date.fromisoformat(str(span.get("end")))
        except ValueError as exc:
            raise ValueError("days needs start and end as dates such as 2026-02-01.") from exc
        if not start <= end or (end - start).days >= MAX_CONSTANT_DAYS:
            raise ValueError(f"days needs a start on or before its end, at most {MAX_CONSTANT_DAYS} days apart.")
        return {"value": str((end - start).days + 1), "label": f"days from {start.isoformat()} to {end.isoformat()}"}
    number, label = ref.get("number"), ref.get("label")
    if isinstance(number, bool) or not isinstance(number, (int, float, str)) or not isinstance(label, str) or not label.strip():
        raise ValueError("A fixed number needs number and a label that says what it is.")
    try:
        value = Decimal(str(number))
    except InvalidOperation as exc:
        raise ValueError(f"{number!r} is not a number.") from exc
    if not value.is_finite():
        raise ValueError(f"{number!r} is not a finite number.")
    return {"value": _plain(value), "label": label.strip()[:MAX_CONSTANT_LABEL]}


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


CHANGE_READING = {
    "ratio": (
        "Rows are the values of each column. previous and current are the figure in that value; previous_weight and "
        "current_weight its share of what the figure is divided by. shift_effect is the mix effect, rate_effect the rate "
        "effect; they add up to effect, and the effects of a column add up to its (all) row. beyond_size is how much more "
        "the value moved the figure than its share explains: the drivers are the largest of these."
    ),
    "total": (
        "Rows are the values of each column. previous and current are the figure in that value; previous_weight and "
        "current_weight its rows. shift_effect is the volume effect (more or fewer rows), rate_effect the change per row; "
        "they add up to effect, and the effects of a column add up to its (all) row. beyond_size is how much more the value "
        "changed than an even change across all values would give it: the drivers are the largest of these."
    ),
}
_CHANGE_COLUMNS = ["dimension", "segment", "previous", "current", "previous_weight", "current_weight", "shift_effect", "rate_effect", "effect", "beyond_size", "finding"]


def _number_or_none(value: Decimal | None) -> str | None:
    return None if value is None else _plain(value)


def change_evidence(
    kind: Kind, arguments: dict[str, Any], base: ComparePeriodsQueryIR, verdicts: list[DimensionVerdict], sqls: list[str], *, snapshot_id: Any
) -> dict[str, Any]:
    rows: list[list[Any]] = []
    for v in verdicts:
        rows.append([v.dimension, ALL_SEGMENTS, _plain(v.previous), _plain(v.current), None, None, _plain(v.shift_effect), _plain(v.rate_effect), _plain(v.change), None, v.finding])
    for dimension, e in drivers(verdicts):
        rows.append(
            [
                dimension,
                e.label,
                _number_or_none(e.previous),
                _number_or_none(e.current),
                _plain(e.previous_weight),
                _plain(e.current_weight),
                _plain(e.shift_effect),
                _plain(e.rate_effect),
                _plain(e.effect),
                _plain(e.beyond_size),
                "driver",
            ]
        )
    query = {key: value for key, value in arguments.items() if key in _EXPLAIN_KEYS | {"per", "dimensions", "min_share"}}
    body = json.dumps({"query": query, "rows": rows}, sort_keys=True, default=str)
    return {
        "evidence_id": "ev_" + hashlib.sha256(body.encode("utf-8")).hexdigest()[:12],
        "operation": EXPLAIN_CHANGE_TOOL.name,
        "purpose": base.purpose,
        "change_kind": kind,
        "query_ir": query,
        "query_ir_hash": hashlib.sha256(json.dumps(query, sort_keys=True, default=str).encode("utf-8")).hexdigest(),
        "result_hash": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "sql": ";\n".join(sqls),
        "row_count": len(rows),
        "truncated": False,
        "snapshot_id": snapshot_id,
        "execution_ms": 0,
        "columns": list(_CHANGE_COLUMNS),
        "rows": rows,
    }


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
        if operation not in ("sum", *_PAIRWISE_OPERATIONS) or not isinstance(refs, list) or not 1 <= len(refs) <= MAX_CALCULATE_REFS:
            return self._invalid(
                CALCULATE_TOOL.name,
                "Give an operation (sum, difference, ratio, percent_change) and 1-50 values.",
                failed_fields=("operation", "values"),
            )
        if operation in _PAIRWISE_OPERATIONS and len(refs) != PAIRWISE_REFS:
            return self._invalid(
                CALCULATE_TOOL.name,
                f"{operation} takes exactly two values: current first, then baseline.",
                failed_fields=("values",),
            )
        inputs: list[dict[str, Any]] = []
        sealed = False
        for ref in refs:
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
        try:
            evidence = calculated_evidence(
                operation,
                inputs,
                purpose=str(arguments.get("purpose") or "")[:PUBLIC_ERROR_CHARS],
                snapshot_id=self.snapshot.get("snapshot_id"),
                sealed=sealed,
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
                    {"dimension": v.dimension, "finding": v.finding, "shift_share": _plain(v.shift_share), "concentration": _plain(v.concentration)}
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
        payload = {key: value for key, value in arguments.items() if key in _EXPLAIN_KEYS}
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
        return _column_details(self.snapshot or {}, table_id).get(column, {}).get("type") or ""

    def _copied_rows(self, ir: QueryIR) -> dict[str, Any]:
        table_id = str(getattr(ir, "table_id", ""))
        if not table_id or not self.snapshot or getattr(ir, "distinct_rows", False) or not _counts_every_row(ir):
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
        groups = [*(getattr(ir, "group_by", ()) or ()), *([ir.dimension_field] if getattr(ir, "dimension_field", "") else [])]
        for column in groups:
            if self._names_one(table_id, column, lookups):
                return f"grouping by {column!r} gives about one row per value, so each group is an individual record."
        measured = {m.field_id for m in metrics} | ({ir.field_id} if isinstance(ir, (DistributionQueryIR, PercentilesQueryIR, OutliersQueryIR)) else set())
        named = [f.field_id for f in ir.filters if f.op in _PICKS and self._names_one(table_id, f.field_id, lookups)]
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
        requested_cut = _is_requested_cut(ir, result, limit_requested)
        shown = _shown_rows(ir, result, cap)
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
        notes: list[str] = []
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
                f"These are the most recent {len(shown)} periods. For earlier ones use a coarser grain or a date filter."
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
