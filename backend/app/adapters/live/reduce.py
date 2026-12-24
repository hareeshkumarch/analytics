from dataclasses import dataclass, replace

import pyarrow as pa
from psycopg import sql

from app.adapters.live.columns import ColumnSql, stored_arrow_type
from app.adapters.live.filters import PushedFilters, pushed_filters
from app.adapters.query.sqlglot_compiler import period_bounds
from app.domain.live import LiveTable
from app.domain.models import ColumnSchema, TableSchema
from app.domain.query_ir import (
    AggregateQueryIR,
    AnomaliesQueryIR,
    CohortRetentionQueryIR,
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    DetailQueryIR,
    ForecastQueryIR,
    QueryIR,
    TrendQueryIR,
    series_trend,
)
from app.domain.query_parts import AggregateFunction, AggregateMetricSpec, SortSpec

MEASURE = "__measure"
WHOLE_NUMBER = pa.int64()
_COUNTS = frozenset({AggregateFunction.COUNT, AggregateFunction.COUNT_DISTINCT})
_ADDS_UP = frozenset({AggregateFunction.SUM, AggregateFunction.COUNT})


@dataclass(frozen=True, slots=True)
class ReducedRead:
    statement: sql.Composable
    schema: pa.Schema
    ir: QueryIR
    used: tuple[str, ...]

    def table_schema(self, name: str) -> TableSchema:
        columns = tuple(ColumnSchema(name=field.name, arrow_type=str(field.type)) for field in self.schema)
        return TableSchema(table_name=name, columns=columns, row_count=0, normalized_bytes=0)


@dataclass(frozen=True, slots=True)
class _Measure:
    value: sql.Composable
    kind: pa.DataType
    finish: AggregateFunction


class _Reader:
    def __init__(self, table: LiveTable, server_version: int, filters: PushedFilters, filtered: tuple[str, ...]) -> None:
        self.table = table
        self.version = server_version
        self.filters = filters
        self.used = list(filtered)

    @property
    def relation(self) -> sql.Composable:
        return sql.Identifier(self.table.schema, self.table.relation)

    def column(self, name: str) -> ColumnSql:
        self.used.append(name)
        return ColumnSql(self.table.column(name), self.version)

    def field(self, name: str) -> pa.Field:
        return pa.field(name, stored_arrow_type(self.table.column(name).arrow_type))

    def measure(self, metric: AggregateMetricSpec) -> _Measure | None:
        if metric.field_id == "*":
            return _Measure(sql.SQL("COUNT(*)"), WHOLE_NUMBER, AggregateFunction.SUM)
        column = self.column(metric.field_id)
        kind, value = stored_arrow_type(column.column.arrow_type), column.value()
        if metric.func == AggregateFunction.COUNT:
            return _Measure(sql.SQL("COUNT({})").format(value), WHOLE_NUMBER, AggregateFunction.SUM)
        if metric.func == AggregateFunction.COUNT_DISTINCT:
            return _Measure(sql.SQL("COUNT(DISTINCT {})").format(value), WHOLE_NUMBER, AggregateFunction.MAX)
        if metric.func == AggregateFunction.AVG:
            mean = "AVG({})" if pa.types.is_floating(kind) else "(SUM({0}) / NULLIF(COUNT({0}), 0))::double precision"
            exact = value if pa.types.is_floating(kind) else sql.SQL("({})::numeric").format(value)
            return _Measure(sql.SQL(mean).format(exact), pa.float64(), AggregateFunction.MAX)
        if metric.func == AggregateFunction.SUM:
            total = sql.SQL("SUM({})").format(value)
            if pa.types.is_decimal(kind):
                total = sql.SQL("({})::numeric({}, {})").format(total, sql.Literal(kind.precision), sql.Literal(kind.scale))
            elif pa.types.is_integer(kind):
                total = sql.SQL("({})::bigint").format(total)
            return _Measure(total, kind, AggregateFunction.SUM)
        if pa.types.is_boolean(kind):
            return None
        edge = sql.SQL(f"{metric.func.value.upper()}({{}})").format(value)
        return _Measure(sql.SQL("({}) AT TIME ZONE 'UTC'").format(edge) if column.is_zoned else edge, kind, metric.func)


def _select(parts: list[tuple[sql.Composable, str]], relation: sql.Composable, where: sql.Composable, tail: sql.Composable) -> sql.Composable:
    picked = sql.SQL(", ").join(sql.SQL("{} AS {}").format(value, sql.Identifier(name)) for value, name in parts)
    return sql.SQL("SELECT {} FROM {}{}{}").format(picked, relation, where, tail)


def _grouped(count: int) -> sql.Composable:
    return sql.SQL(" GROUP BY ") + sql.SQL(", ").join(sql.SQL(str(at)) for at in range(1, count + 1)) if count else sql.SQL("")


def _aggregate(ir: AggregateQueryIR, read: _Reader) -> ReducedRead | None:
    groups = tuple(dict.fromkeys(ir.group_by))
    parts = [(read.column(name).sent(), name) for name in groups]
    fields = [read.field(name) for name in groups]
    metrics = []
    for number, metric in enumerate(ir.metrics, 1):
        measure = read.measure(metric)
        if measure is None:
            return None
        name = f"{MEASURE}{number}"
        parts.append((measure.value, name))
        fields.append(pa.field(name, measure.kind))
        metrics.append(replace(metric, func=measure.finish, field_id=name, metric_id=""))
    statement = _select(parts, read.relation, read.filters.where(), _grouped(len(groups)))
    return ReducedRead(statement, pa.schema(fields), replace(ir, metrics=tuple(metrics), filters=()), tuple(read.used))


def _contribution(ir: ContributionBreakdownQueryIR, read: _Reader) -> ReducedRead | None:
    measure = read.measure(ir.metric)
    if measure is None:
        return None
    parts = [(read.column(ir.dimension_field).sent(), ir.dimension_field), (measure.value, MEASURE)]
    statement = _select(parts, read.relation, read.filters.where(), _grouped(1))
    schema = pa.schema([read.field(ir.dimension_field), pa.field(MEASURE, measure.kind)])
    return ReducedRead(statement, schema, replace(ir, metric=replace(ir.metric, func=measure.finish, field_id=MEASURE), filters=()), tuple(read.used))


def _trend(ir: TrendQueryIR, read: _Reader) -> ReducedRead | None:
    day = read.column(ir.date_field)
    if day.kind != "date" or ir.compare_year:
        return None
    period = sql.SQL("date_trunc({}, {})::date").format(sql.Literal(ir.grain), day.moment())
    where = read.filters.where(day.in_calendar())
    dated = pa.field(ir.date_field, pa.date32())
    if ir.metric.func == AggregateFunction.COUNT_DISTINCT:
        counted = read.column(ir.metric.field_id)
        parts = [(period, ir.date_field), (counted.sent(), MEASURE)]
        kind = stored_arrow_type(counted.column.arrow_type)
        func = AggregateFunction.COUNT_DISTINCT
        tail = _grouped(2)
    else:
        measure = read.measure(ir.metric)
        if measure is None:
            return None
        parts, kind, func, tail = [(period, ir.date_field), (measure.value, MEASURE)], measure.kind, measure.finish, _grouped(1)
    statement = _select(parts, read.relation, where, tail)
    return ReducedRead(
        statement, pa.schema([dated, pa.field(MEASURE, kind)]), replace(ir, metric=replace(ir.metric, func=func, field_id=MEASURE), filters=()), tuple(read.used)
    )


def _compare(ir: ComparePeriodsQueryIR, read: _Reader) -> ReducedRead | None:
    day = read.column(ir.date_field)
    measure = read.measure(ir.metric)
    if day.kind != "date" or measure is None:
        return None
    periods = [period_bounds(ir.current_start, ir.current_end, "current"), period_bounds(ir.previous_start, ir.previous_end, "previous")]
    (_, _, first_end), (second_start, _, _) = sorted(periods, key=lambda period: period[0])
    if second_start <= first_end and not (second_start == first_end and all(end_test == "<" for _, end_test, _ in periods)):
        return None
    groups = tuple(dict.fromkeys(ir.group_by))
    reads = []
    for start, end_test, end in periods:
        within = sql.SQL(f"{{raw}} >= {{start}} AND {{raw}} {end_test} {{end}}").format(raw=day.raw, start=sql.Literal(start), end=sql.Literal(end))
        parts = [*((read.column(name).sent(), name) for name in groups), (sql.SQL("{}::timestamp").format(sql.Literal(start)), ir.date_field), (measure.value, MEASURE)]
        tail = _grouped(len(groups)) + sql.SQL(" HAVING COUNT(*) > 0")
        reads.append(_select(parts, read.relation, read.filters.where(within, day.in_calendar()), tail))
    schema = pa.schema([*(read.field(name) for name in groups), pa.field(ir.date_field, pa.timestamp("us")), pa.field(MEASURE, measure.kind)])
    finish = AggregateFunction.SUM if ir.metric.func in _COUNTS else measure.finish
    metric = replace(ir.metric, func=finish, field_id=MEASURE)
    return ReducedRead(sql.SQL(" UNION ALL ").join(reads), schema, replace(ir, metric=metric, filters=()), tuple(read.used))


def _detail(ir: DetailQueryIR, read: _Reader, max_rows: int) -> ReducedRead | None:
    names = tuple(dict.fromkeys((*ir.select_fields, *(order.field_id for order in ir.order_by), *read.used)))
    named = {order.field_id for order in ir.order_by}
    ties = [SortSpec(name) for name in dict.fromkeys(ir.select_fields) if name not in named] if ir.order_by else []
    ordering = [
        sql.SQL(f"{{}} {order.direction.upper()} NULLS LAST").format(read.column(order.field_id).value()) for order in (*ir.order_by, *ties)
    ]
    tail = sql.SQL(" ORDER BY ") + sql.SQL(", ").join(ordering) if ordering else sql.SQL("")
    tail += sql.SQL(" LIMIT {}").format(sql.Literal(min(ir.limit, max_rows) + 1))
    parts = [(read.column(name).sent(), name) for name in names]
    return ReducedRead(_select(parts, read.relation, read.filters.where(), tail), pa.schema([read.field(name) for name in names]), ir, names)


def _cohorts(ir: CohortRetentionQueryIR, read: _Reader) -> ReducedRead | None:
    day, entity = read.column(ir.date_field), read.column(ir.entity_field)
    if day.kind != "date":
        return None
    present = sql.SQL("{} IS NOT NULL").format(entity.value())
    parts = [(entity.sent(), ir.entity_field), (sql.SQL("{}::date").format(day.moment()), ir.date_field)]
    statement = _select(parts, read.relation, read.filters.where(day.in_calendar(), present), _grouped(2))
    schema = pa.schema([read.field(ir.entity_field), pa.field(ir.date_field, pa.date32())])
    return ReducedRead(statement, schema, replace(ir, filters=()), tuple(read.used))


def reduced_read(ir: QueryIR, table: LiveTable, server_version: int, max_rows: int) -> ReducedRead | None:
    if isinstance(ir, (ForecastQueryIR, AnomaliesQueryIR)):
        return reduced_read(series_trend(ir), table, server_version, max_rows)
    if not isinstance(ir, (AggregateQueryIR, ContributionBreakdownQueryIR, TrendQueryIR, ComparePeriodsQueryIR, DetailQueryIR, CohortRetentionQueryIR)):
        return None
    if ir.lookups or ir.distinct_rows:
        return None

    def column_of(name: str) -> ColumnSql:
        return ColumnSql(table.column(name), server_version)

    filters = pushed_filters(ir.filters, column_of)
    if not filters.complete:
        return None
    read = _Reader(table, server_version, filters, tuple(wanted.field_id for wanted in ir.filters))
    if isinstance(ir, DetailQueryIR):
        return _detail(ir, read, max_rows)
    if isinstance(ir, CohortRetentionQueryIR):
        return _cohorts(ir, read)
    if isinstance(ir, AggregateQueryIR):
        return _aggregate(ir, read)
    if isinstance(ir, ContributionBreakdownQueryIR):
        return _contribution(ir, read)
    return _trend(ir, read) if isinstance(ir, TrendQueryIR) else _compare(ir, read)
