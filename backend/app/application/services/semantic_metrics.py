import uuid
from dataclasses import replace
from typing import Any, Sequence

from app.domain.query_ir import (
    SERIES_IRS,
    AggregateQueryIR,
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    QueryIR,
)
from app.domain.query_parts import (
    AggregateFunction,
    AggregateMetricSpec,
    FilterOperator,
    FilterPredicate,
    QueryIRParseError,
)
from app.domain.skill_ir import (
    AdjustedEffectsQueryIR,
    CompareGroupsQueryIR,
    ConcentrationQueryIR,
    CorrelationQueryIR,
    LifetimeValueQueryIR,
    RfmSegmentsQueryIR,
    SeasonPatternQueryIR,
    WhatIfQueryIR,
)

ROW_COUNT_FIELD = "*"
AGGREGATE_NAMES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
DISTINCT_WORD = "DISTINCT"
_ONE_METRIC = (
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    *SERIES_IRS,
    CompareGroupsQueryIR,
    AdjustedEffectsQueryIR,
    ConcentrationQueryIR,
    RfmSegmentsQueryIR,
    LifetimeValueQueryIR,
    SeasonPatternQueryIR,
    WhatIfQueryIR,
)


def _aggregate_parts(expression: str) -> tuple[str, str] | None:
    name = next((n for n in AGGREGATE_NAMES if expression[: len(n)].upper() == n), "")
    opening = len(name)
    while opening < len(expression) and expression[opening].isspace():
        opening += 1
    if not name or expression[opening : opening + 1] != "(" or not expression.endswith(")") or len(expression) < opening + 2:
        return None
    return name, expression[opening + 1 : -1]


def _after_distinct(inner: str) -> int:
    word = len(DISTINCT_WORD)
    if inner[:word].upper() != DISTINCT_WORD or not inner[word : word + 1].isspace():
        return 0
    while word < len(inner) and inner[word].isspace():
        word += 1
    return word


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
    ...


def _balanced(text: str) -> bool:
    depth = 0
    for ch in text:
        depth += 1 if ch == "(" else -1 if ch == ")" else 0
        if depth < 0:
            return False
    return depth == 0


def metric_parts(definition: dict[str, Any]) -> tuple[AggregateFunction, str]:
    func, field = definition.get("func"), definition.get("field_id")
    if isinstance(func, str) and func and isinstance(field, str) and field:
        try:
            return AggregateFunction(func), field
        except ValueError as exc:
            raise MetricDefinitionError(f"unknown aggregate {func!r}") from exc
    expression = str(definition.get("expression") or "").strip()
    parts = _aggregate_parts(expression)
    if parts is None:
        raise MetricDefinitionError(f"expression {expression!r} is not SUM/AVG/MIN/MAX/COUNT of one column")
    name, inner = parts[0], parts[1].strip()
    skip = _after_distinct(inner)
    distinct = skip > 0
    column = inner[skip:].strip().strip('"')
    if not column:
        raise MetricDefinitionError(f"expression {expression!r} is not SUM/AVG/MIN/MAX/COUNT of one column")
    if not _balanced(column):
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


def _allowed(predicate: FilterPredicate) -> frozenset[Any] | None:
    if predicate.op == FilterOperator.EQ:
        return frozenset({predicate.value})
    if predicate.op == FilterOperator.IN and isinstance(predicate.value, (tuple, list)):
        return frozenset(predicate.value)
    return None


def _allowed_text(predicate: FilterPredicate) -> str:
    values = sorted(str(v) for v in _allowed(predicate) or ())
    return f"= {values[0]!r}" if len(values) == 1 else f"in {values!r}"


def _clashing_filter(
    asked: tuple[FilterPredicate, ...], built_in: tuple[FilterPredicate, ...]
) -> tuple[FilterPredicate, FilterPredicate] | None:
    for own in built_in:
        own_values = _allowed(own)
        if own_values is None:
            continue
        for other in asked:
            other_values = _allowed(other)
            if other.field_id == own.field_id and other_values is not None and not own_values & other_values:
                return other, own
    return None


def new_metric_id() -> str:
    return f"custom_{uuid.uuid4().hex[:10]}"


def metric_specs(ir: QueryIR) -> list[AggregateMetricSpec]:
    specs = list(getattr(ir, "metrics", ()) or ())
    single = getattr(ir, "metric", None)
    if single is not None:
        specs.append(single)
    return specs


def resolve_metric_refs(ir: QueryIR, semantics: dict[str, Any] | None) -> tuple[QueryIR, list[str]]:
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
    clash = _clashing_filter(tuple(ir.filters), extra)
    if clash is not None:
        asked, built_in = clash
        raise QueryIRParseError(
            f"The approved metric already keeps only {built_in.field_id} {_allowed_text(built_in)}, so the filter "
            f"{asked.field_id} {_allowed_text(asked)} leaves no rows. Drop that filter, or use func and field_id for a "
            "different definition.",
            failed_fields=("filters", "metric_id"),
        )
    filters = tuple(ir.filters) + tuple(f for f in extra if f not in ir.filters)
    ids = list(dict.fromkeys(used))
    if isinstance(ir, (AggregateQueryIR, CorrelationQueryIR)):
        return replace(ir, metrics=tuple(resolved), filters=filters), ids
    if isinstance(ir, _ONE_METRIC):
        return replace(ir, metric=resolved[0], filters=filters), ids
    return ir, ids


def carry_over_definitions(
    proposed: list[dict[str, Any]],
    previous_metrics: list[dict[str, Any]] | None,
    previous_tables: list[dict[str, Any]] | None,
    new_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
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
