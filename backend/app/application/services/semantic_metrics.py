"""Approved metric definitions as the source of queries (see docs/semantic-layer.md).

A definition stores its aggregate as `func` + `field_id` (older ones only as an `expression` such as
`SUM(amount)`, `COUNT(DISTINCT id)` or `COUNT(*)`) plus optional built-in `filters`. A query can name a definition by
`metric_id`; `resolve_metric_refs` swaps in the stored aggregate and filters before the query is compiled, so the
compiler and its SQL checks stay the only way a query reaches the data.
"""

import re
import uuid
from dataclasses import replace
from typing import Any, Sequence

from app.domain.polarity import Polarity, names_something_unwanted, read_polarity
from app.domain.query_ir import (
    AggregateFunction,
    AggregateMetricSpec,
    AggregateQueryIR,
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    FilterOperator,
    FilterPredicate,
    QueryIR,
    QueryIRParseError,
    TrendQueryIR,
)

ROW_COUNT_FIELD = "*"
MAX_METRIC_FILTERS = 5
# One greedy group, anchored at both ends: linear time. The lazy "\s*(.+?)\s*\)" this replaces was cubic on a
# long run of spaces with no closing bracket (2000 spaces took ~10s), and column names reach it from uploads.
_EXPRESSION = re.compile(r"(SUM|AVG|MIN|MAX|COUNT)\s*\((.*)\)", re.IGNORECASE | re.DOTALL)
_DISTINCT = re.compile(r"DISTINCT\s+", re.IGNORECASE)
_OP_TEXT = {
    FilterOperator.EQ: "=",
    FilterOperator.NEQ: "!=",
    FilterOperator.GT: ">",
    FilterOperator.GTE: ">=",
    FilterOperator.LT: "<",
    FilterOperator.LTE: "<=",
    FilterOperator.IN: "IN",
    FilterOperator.IS_NULL: "IS NULL",
    FilterOperator.IS_NOT_NULL: "IS NOT NULL",
}


class MetricDefinitionError(ValueError):
    """A stored definition this version can't compute."""


def _balanced(text: str) -> bool:
    """Column names may hold parentheses ("Amount (INR)"), but only matched ones."""
    depth = 0
    for ch in text:
        depth += 1 if ch == "(" else -1 if ch == ")" else 0
        if depth < 0:
            return False
    return depth == 0


def metric_parts(definition: dict[str, Any]) -> tuple[AggregateFunction, str]:
    """The aggregate a definition computes: (func, column), with column "*" for a row count."""
    func, field = definition.get("func"), definition.get("field_id")
    if isinstance(func, str) and func and isinstance(field, str) and field:
        try:
            return AggregateFunction(func), field
        except ValueError as exc:
            raise MetricDefinitionError(f"unknown aggregate {func!r}") from exc
    expression = str(definition.get("expression") or "").strip()
    match = _EXPRESSION.fullmatch(expression)
    if match is None:
        raise MetricDefinitionError(f"expression {expression!r} is not SUM/AVG/MIN/MAX/COUNT of one column")
    name, inner = match.group(1).upper(), match.group(2).strip()
    distinct_prefix = _DISTINCT.match(inner)
    distinct = distinct_prefix is not None
    column = (inner[distinct_prefix.end():] if distinct_prefix else inner).strip().strip('"')
    if not column:
        raise MetricDefinitionError(f"expression {expression!r} is not SUM/AVG/MIN/MAX/COUNT of one column")
    if not _balanced(column):
        # "SUM(a) / SUM(b)" would otherwise read as SUM of a column called "a) / SUM(b".
        raise MetricDefinitionError(f"expression {expression!r} is not SUM/AVG/MIN/MAX/COUNT of one column")
    if column == ROW_COUNT_FIELD:
        if name != "COUNT" or distinct:
            raise MetricDefinitionError(f"expression {expression!r}: only COUNT(*) can use *")
        return AggregateFunction.COUNT, ROW_COUNT_FIELD
    if distinct:
        if name != "COUNT":
            raise MetricDefinitionError(f"expression {expression!r}: DISTINCT is only supported with COUNT")
        return AggregateFunction.COUNT_DISTINCT, column
    return AggregateFunction(name.lower()), column


def definition_filters(definition: dict[str, Any]) -> tuple[FilterPredicate, ...]:
    raw = definition.get("filters") or []
    if not isinstance(raw, list):
        raise MetricDefinitionError("filters must be a list")
    out: list[FilterPredicate] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("field_id"), str):
            raise MetricDefinitionError("each filter needs field_id, op and value")
        try:
            op = FilterOperator(item.get("op"))
        except ValueError as exc:
            raise MetricDefinitionError(f"unknown filter operator {item.get('op')!r}") from exc
        value = item.get("value")
        values = value if isinstance(value, list) else [value]
        if not all(v is None or isinstance(v, (str, int, float, bool)) for v in values):
            raise MetricDefinitionError(f"filter on {item['field_id']!r} has a value that is not text, a number or a list")
        out.append(FilterPredicate(field_id=item["field_id"], op=op, value=value))
    return tuple(out)


def _quote(value: Any) -> str:
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value)


def readable_expression(func: AggregateFunction, field_id: str, filters: Sequence[FilterPredicate] = ()) -> str:
    """'SUM(amount) WHERE status = 'paid'': how a definition is shown on the Data page."""
    if field_id == ROW_COUNT_FIELD:
        text = "COUNT(*)"
    elif func == AggregateFunction.COUNT_DISTINCT:
        text = f"COUNT(DISTINCT {field_id})"
    else:
        text = f"{func.value.upper()}({field_id})"
    conditions = []
    for f in filters:
        op = _OP_TEXT[f.op]
        if f.op in (FilterOperator.IS_NULL, FilterOperator.IS_NOT_NULL):
            conditions.append(f"{f.field_id} {op}")
        elif f.op == FilterOperator.IN and isinstance(f.value, tuple):
            conditions.append(f"{f.field_id} IN ({', '.join(_quote(v) for v in f.value)})")
        else:
            conditions.append(f"{f.field_id} {op} {_quote(f.value)}")
    return f"{text} WHERE {' AND '.join(conditions)}" if conditions else text


def _kept_values(filters: Sequence[FilterPredicate]) -> str:
    kept: list[Any] = [f.value for f in filters if f.op in (FilterOperator.EQ, FilterOperator.IN)]
    return " ".join(str(item) for value in kept for item in (value if isinstance(value, tuple) else (value,)) if isinstance(item, str))


def metric_polarity(name: str, table: str, filters: Sequence[FilterPredicate], stated: Polarity | None = None) -> Polarity:
    """What people set for the metric, else what its name says. Keeping only refunded orders turns "orders" around."""
    polarity = stated or read_polarity(name, table)
    if polarity == "higher_is_better" and names_something_unwanted(_kept_values(filters)):
        return "lower_is_better"
    return polarity


def definition_polarity(definition: dict[str, Any]) -> Polarity:
    stated: Polarity | None = definition.get("polarity")
    try:
        filters = definition_filters(definition)
    except MetricDefinitionError:
        filters = ()
    return stated or metric_polarity(str(definition.get("display_name") or ""), str(definition.get("grain") or ""), filters)


def with_polarity(semantics: dict[str, Any]) -> dict[str, Any]:
    return {
        **semantics,
        "metrics": [{**metric, "polarity": definition_polarity(metric)} for metric in semantics.get("metrics") or []],
    }


def new_metric_id() -> str:
    return f"custom_{uuid.uuid4().hex[:10]}"


def metric_specs(ir: QueryIR) -> list[AggregateMetricSpec]:
    specs = list(getattr(ir, "metrics", ()) or ())
    single = getattr(ir, "metric", None)
    if single is not None:
        specs.append(single)
    return specs


def resolve_metric_refs(ir: QueryIR, semantics: dict[str, Any] | None) -> tuple[QueryIR, list[str]]:
    """Expand metric_id references into the approved aggregate and filters. Returns the query and the ids used."""
    specs = metric_specs(ir)
    if not any(s.metric_id for s in specs):
        return ir, []
    sem = semantics or {}
    if not sem.get("approved"):
        raise QueryIRParseError(
            "This dataset's metric definitions are not approved, so metric_id can't be used. Use func and field_id.",
            failed_fields=("metric_id",),
        )
    definitions = {str(m.get("metric_id")): m for m in sem.get("metrics") or [] if m.get("metric_id")}
    table = str(getattr(ir, "table_id", "") or "")
    resolved: list[AggregateMetricSpec] = []
    filter_sets: set[tuple[FilterPredicate, ...]] = set()
    used: list[str] = []
    for spec in specs:
        if not spec.metric_id:
            resolved.append(spec)
            filter_sets.add(())
            continue
        definition = definitions.get(spec.metric_id)
        if definition is None:
            known = ", ".join(list(definitions)[:12]) or "none"
            raise QueryIRParseError(
                f"Unknown metric_id {spec.metric_id!r}. Approved metrics: {known}.", failed_fields=("metric_id",)
            )
        grain = str(definition.get("grain") or "")
        if grain != table:
            raise QueryIRParseError(
                f"Metric {spec.metric_id!r} is defined on table {grain!r}; set table_id to {grain!r}.",
                failed_fields=("table_id", "metric_id"),
            )
        try:
            func, field = metric_parts(definition)
            filters = definition_filters(definition)
        except MetricDefinitionError as exc:
            raise QueryIRParseError(
                f"Metric {spec.metric_id!r} can't be computed: {exc}. Use func and field_id instead.",
                failed_fields=("metric_id",),
            ) from exc
        resolved.append(replace(spec, func=func, field_id=field))
        filter_sets.add(filters)
        used.append(spec.metric_id)
    if len(filter_sets) > 1:
        raise QueryIRParseError(
            "These metrics have different built-in filters, which would apply to the whole query. "
            "Ask for each of them in its own query.",
            failed_fields=("metrics",),
        )
    extra = next(iter(filter_sets))
    filters = tuple(ir.filters) + tuple(f for f in extra if f not in ir.filters)
    ids = list(dict.fromkeys(used))
    if isinstance(ir, AggregateQueryIR):
        return replace(ir, metrics=tuple(resolved), filters=filters), ids
    if isinstance(ir, (ComparePeriodsQueryIR, ContributionBreakdownQueryIR, TrendQueryIR)):
        return replace(ir, metric=resolved[0], filters=filters), ids
    return ir, ids  # no other operation carries a metric, so there was nothing to resolve


def carry_over_definitions(
    proposed: list[dict[str, Any]],
    previous_metrics: list[dict[str, Any]] | None,
    previous_tables: list[dict[str, Any]] | None,
    new_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Definitions for a re-imported source: the previous version's metrics that still fit the new tables (keeping
    renames, user metrics and filters), plus proposals for columns that are new. A proposal for a column that
    already existed but has no metric was removed by the user, so it stays removed."""
    if previous_metrics is None:
        return proposed
    columns = {str(t.get("name")): {str(c.get("name")) for c in t.get("columns") or []} for t in new_tables}
    old_columns = {str(t.get("name")): {str(c.get("name")) for c in t.get("columns") or []} for t in previous_tables or []}

    def fits(metric: dict[str, Any]) -> bool:
        table_cols = columns.get(str(metric.get("grain") or ""))
        if table_cols is None:
            return False
        try:
            _, field = metric_parts(metric)
            filters = definition_filters(metric)
        except MetricDefinitionError:
            return False
        return (field == ROW_COUNT_FIELD or field in table_cols) and all(f.field_id in table_cols for f in filters)

    kept = [dict(m) for m in previous_metrics if fits(m)]
    kept_ids = {str(m.get("metric_id")) for m in kept}
    previous_ids = {str(m.get("metric_id")) for m in previous_metrics}

    def was_removed(metric: dict[str, Any]) -> bool:
        if str(metric.get("metric_id")) in previous_ids:
            return False
        try:
            _, field = metric_parts(metric)
        except MetricDefinitionError:
            return False
        table_cols = old_columns.get(str(metric.get("grain") or ""))
        return table_cols is not None and (field == ROW_COUNT_FIELD or field in table_cols)

    added = [m for m in proposed if str(m.get("metric_id")) not in kept_ids and not was_removed(m)]
    return kept + added
