import hashlib
import json
from collections.abc import Iterable
from datetime import date
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any

from app.application.ports.query import QueryResult
from app.application.services.profiling import detect_currency
from app.application.services.semantic_metrics import (
    MetricDefinitionError,
    definition_filters,
    metric_parts,
)
from app.application.services.tool_definitions import (
    CALCULATED_PREFIX,
    EXPLAIN_CHANGE_TOOL,
    EXPLAIN_KEYS,
    MAX_CONSTANT_DAYS,
    MAX_CONSTANT_LABEL,
)
from app.application.services.why_changed import ALL_SEGMENTS, DimensionVerdict, Kind, drivers
from app.domain.query_ir import (
    SERIES_IRS,
    ComparePeriodsQueryIR,
    DistributionQueryIR,
    ForecastQueryIR,
    OutliersQueryIR,
    PercentilesQueryIR,
    QueryIR,
    query_ir_to_dict,
)
from app.domain.skills import SKILLS, named, percent_columns
from app.domain.query_parts import AggregateFunction, AggregateMetricSpec

_COUNTING = frozenset({AggregateFunction.COUNT, AggregateFunction.COUNT_DISTINCT})
_ADDING = frozenset({AggregateFunction.SUM, AggregateFunction.COUNT})
_ADDING_OPERATIONS = frozenset({"sum", "difference"})
_COPY_SENSITIVE = frozenset({AggregateFunction.SUM, AggregateFunction.COUNT, AggregateFunction.AVG})


def column_details(snapshot: dict[str, Any], table_id: str) -> dict[str, dict[str, Any]]:
    details: dict[str, dict[str, Any]] = {}
    for table in snapshot.get("table_details") or []:
        own = table.get("name") == table_id
        for column in table.get("columns") or []:
            details[
                str(column.get("name")) if own else f"{table.get('name')}.{column.get('name')}"
            ] = column
    return details


_VALUE_COLUMNS = {
    "distribution": ("bucket_min", "bucket_max", "min_val", "max_val", "avg_val"),
    "percentiles": (),
    "outliers": ("q1", "q3", "lower_bound", "upper_bound", "min_value", "max_value"),
}


def _metric_currencies(ir: QueryIR, snapshot: dict[str, Any]) -> dict[str, str]:
    currency_of = {
        name: column.get("currency")
        for name, column in column_details(snapshot, getattr(ir, "table_id", "")).items()
    }
    metric = getattr(ir, "metric", None)
    specs = [
        *getattr(ir, "metrics", ()),
        *([metric] if isinstance(metric, AggregateMetricSpec) else []),
    ]
    found = {
        m.alias: detect_currency(m.field_id, currency_of[m.field_id])
        for m in specs
        if m.func not in _COUNTING and m.field_id in currency_of
    }
    if ir.operation in SKILLS:
        base = next(iter(found.values()), None)
        alias = metric.alias if isinstance(metric, AggregateMetricSpec) else ""
        found = {column: base for column in named(SKILLS[ir.operation].money, alias)}
    elif isinstance(ir, ComparePeriodsQueryIR):
        found = {
            column: found.get(ir.metric.alias) for column in ("current_value", "previous_value")
        }
    elif isinstance(ir, SERIES_IRS):
        found |= {
            column: found.get(ir.metric.alias)
            for column in (
                "moving_average",
                "change",
                "running_total",
                "forecast",
                "lower",
                "upper",
                "expected",
                "year_ago",
                "change_on_year",
            )
        }
    elif (
        isinstance(ir, (DistributionQueryIR, PercentilesQueryIR, OutliersQueryIR))
        and ir.field_id in currency_of
    ):
        currency = detect_currency(ir.field_id, currency_of[ir.field_id])
        found = {column: currency for column in _VALUE_COLUMNS[ir.operation]} | (
            {f"p{format(p * 100, 'g').replace('.', '_')}": currency for p in ir.percentiles}
            if isinstance(ir, PercentilesQueryIR)
            else {}
        )
    return {column: currency for column, currency in found.items() if currency}


def counts_every_row(ir: QueryIR) -> bool:
    metric = getattr(ir, "metric", None)
    specs = [
        *getattr(ir, "metrics", ()),
        *([metric] if isinstance(metric, AggregateMetricSpec) else []),
    ]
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


def method_notes(evidence: Iterable[dict[str, Any]], cited: Iterable[str]) -> list[str]:
    wanted = set(cited)
    used = [item for item in evidence if item.get("evidence_id") in wanted]
    return list(dict.fromkeys(note for item in used for note in (*(item.get("cautions") or ()), item.get("method")) if note))


def _additive_columns(ir: QueryIR) -> list[str]:
    metric = getattr(ir, "metric", None)
    specs = [
        *getattr(ir, "metrics", ()),
        *([metric] if isinstance(metric, AggregateMetricSpec) else []),
    ]
    additive = [m.alias for m in specs if m.func in _ADDING]
    if ir.operation in SKILLS:
        return named(SKILLS[ir.operation].additive, additive[0]) if additive else []
    if isinstance(ir, ForecastQueryIR):
        return [*additive, "forecast"] if additive else []
    if isinstance(ir, ComparePeriodsQueryIR):
        return ["current_value", "previous_value"] if additive else []
    return additive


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
                matches.append(
                    (
                        str(definition.get("metric_id") or definition.get("display_name") or ""),
                        d_filters,
                    )
                )
        found.extend(mid for mid, f in matches if not any(f < other for _, other in matches))
    return list(dict.fromkeys(m for m in found if m))


def args_fingerprint(name: str, arguments: dict[str, Any]) -> str:
    return hashlib.sha256(
        (name + json.dumps(arguments, sort_keys=True, default=str)).encode("utf-8")
    ).hexdigest()[:32]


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
        return (
            float(value)
            if value.is_finite() and Decimal(repr(float(value))) == value
            else str(value)
        )
    return value


def plain_number(number: Decimal) -> str:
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
    return (
        current / baseline if operation in ("ratio", "convert") else (current - baseline) / abs(baseline) * 100
    )


def is_requested_cut(ir: QueryIR, result: QueryResult, limit_requested: bool) -> bool:
    return (
        result.truncated
        and (limit_requested or ir.operation in SKILLS and SKILLS[ir.operation].ranked)
        and not isinstance(ir, SERIES_IRS)
        and result.row_count == getattr(ir, "limit", None)
    )


def shown_rows(ir: QueryIR, result: QueryResult, max_rows: int) -> tuple[tuple[Any, ...], ...]:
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
        "evidence_id": "ev_"
        + hashlib.sha256(
            f"{result.query_ir_hash}:{result.result_hash}".encode("utf-8")
        ).hexdigest()[:12],
        "operation": ir.operation,
        "purpose": ir.purpose,
        "currencies": _metric_currencies(ir, snapshot),
        "percent_columns": [column for column in percent_columns(ir) if column in result.columns],
        "method": SKILLS[ir.operation].assumes if ir.operation in SKILLS else "",
        "cautions": list(result.notes),
        "additive_columns": _additive_columns(ir),
        "query_ir": query,
        "query_ir_hash": result.query_ir_hash,
        "compiler_version": result.compiler_version,
        "result_hash": result.result_hash,
        "sql": sql,
        "row_count": result.row_count,
        "truncated": result.truncated and not is_requested_cut(ir, result, limit_requested),
        "snapshot_id": result.snapshot_id,
        "execution_ms": result.execution_ms,
        "semantic_version_id": result.semantic_version_id or None,
        "metric_ids": matched_metric_ids(ir, semantics),
        "business_timezone": business_timezone,
        "cache_hit": result.cache_hit,
        **({"read_at": result.read_at, "live_reads": list(result.live_reads)} if result.read_at else {}),
        "columns": list(result.columns),
        "rows": json.loads(
            json.dumps(
                [[json_number(v) for v in r] for r in shown_rows(ir, result, max_rows)], default=str
            )
        ),
    }


def calculated_evidence(
    operation: str,
    operands: list[dict[str, Any]],
    *,
    purpose: str,
    snapshot_id: Any,
    sealed: bool = False,
    adds_up: bool = False,
) -> dict[str, Any]:
    result_text = plain_number(arithmetic(operation, [Decimal(item["value"]) for item in operands]))
    formula = f"{operation}(" + ", ".join(_operand_text(item) for item in operands) + ")"
    inputs = [item for item in operands if "evidence_id" in item]
    constants = [
        {"position": at, "value": item["value"], "label": item["label"]}
        for at, item in enumerate(operands)
        if "evidence_id" not in item
    ]
    return {
        "evidence_id": "ev_"
        + hashlib.sha256(f"{formula}:{result_text}".encode("utf-8")).hexdigest()[:12],
        "operation": f"{CALCULATED_PREFIX}{operation}",
        "purpose": purpose,
        "query_ir_hash": hashlib.sha256(
            json.dumps(operands, sort_keys=True).encode("utf-8")
        ).hexdigest(),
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
        "additive_columns": ["result"] if operation in _ADDING_OPERATIONS or (operation == "convert" and adds_up) else [],
    }


def _operand_text(item: dict[str, Any]) -> str:
    return (
        f"{item['evidence_id']}[{item['row']}].{item['column']}"
        if "evidence_id" in item
        else f"{item['value']} ({item['label']})"
    )


def constant_operand(ref: dict[str, Any]) -> dict[str, str]:
    if "days" in ref:
        span = ref["days"] if isinstance(ref["days"], dict) else {}
        try:
            start, end = (
                date.fromisoformat(str(span.get("start"))),
                date.fromisoformat(str(span.get("end"))),
            )
        except ValueError as exc:
            raise ValueError("days needs start and end as dates such as 2026-02-01.") from exc
        if not start <= end or (end - start).days >= MAX_CONSTANT_DAYS:
            raise ValueError(
                f"days needs a start on or before its end, at most {MAX_CONSTANT_DAYS} days apart."
            )
        return {
            "value": str((end - start).days + 1),
            "label": f"days from {start.isoformat()} to {end.isoformat()}",
        }
    number, label = ref.get("number"), ref.get("label")
    if (
        isinstance(number, bool)
        or not isinstance(number, (int, float, str))
        or not isinstance(label, str)
        or not label.strip()
    ):
        raise ValueError("A fixed number needs number and a label that says what it is.")
    try:
        value = Decimal(str(number))
    except InvalidOperation as exc:
        raise ValueError(f"{number!r} is not a number.") from exc
    if not value.is_finite():
        raise ValueError(f"{number!r} is not a finite number.")
    return {"value": plain_number(value), "label": label.strip()[:MAX_CONSTANT_LABEL]}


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
_CHANGE_COLUMNS = [
    "dimension",
    "segment",
    "previous",
    "current",
    "previous_weight",
    "current_weight",
    "shift_effect",
    "rate_effect",
    "effect",
    "beyond_size",
    "finding",
]


def _number_or_none(value: Decimal | None) -> str | None:
    return None if value is None else plain_number(value)


def change_evidence(
    kind: Kind,
    arguments: dict[str, Any],
    base: ComparePeriodsQueryIR,
    verdicts: list[DimensionVerdict],
    sqls: list[str],
    *,
    snapshot_id: Any,
) -> dict[str, Any]:
    rows: list[list[Any]] = []
    for v in verdicts:
        rows.append(
            [
                v.dimension,
                ALL_SEGMENTS,
                plain_number(v.previous),
                plain_number(v.current),
                None,
                None,
                plain_number(v.shift_effect),
                plain_number(v.rate_effect),
                plain_number(v.change),
                None,
                v.finding,
            ]
        )
    for dimension, e in drivers(verdicts):
        rows.append(
            [
                dimension,
                e.label,
                _number_or_none(e.previous),
                _number_or_none(e.current),
                plain_number(e.previous_weight),
                plain_number(e.current_weight),
                plain_number(e.shift_effect),
                plain_number(e.rate_effect),
                plain_number(e.effect),
                plain_number(e.beyond_size),
                "driver",
            ]
        )
    query = {
        key: value
        for key, value in arguments.items()
        if key in EXPLAIN_KEYS | {"per", "dimensions", "min_share"}
    }
    body = json.dumps({"query": query, "rows": rows}, sort_keys=True, default=str)
    return {
        "evidence_id": "ev_" + hashlib.sha256(body.encode("utf-8")).hexdigest()[:12],
        "operation": EXPLAIN_CHANGE_TOOL.name,
        "purpose": base.purpose,
        "change_kind": kind,
        "query_ir": query,
        "query_ir_hash": hashlib.sha256(
            json.dumps(query, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest(),
        "result_hash": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "sql": ";\n".join(sqls),
        "row_count": len(rows),
        "truncated": False,
        "snapshot_id": snapshot_id,
        "execution_ms": 0,
        "columns": list(_CHANGE_COLUMNS),
        "rows": rows,
    }
