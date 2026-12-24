import hashlib
import json
from dataclasses import asdict, replace
from datetime import date, datetime, time
from typing import Any

from app.adapters.query.skill_scope import SkillScope
from app.adapters.query.skill_sql import compile_skill
from app.adapters.query.sql_text import (
    GRAIN_STEP,
    as_timestamp,
    checked_select,
    day_after,
    one_row_per_period,
    parse_bound,
    quote_ident,
    sql_text,
)
from app.application.ports.query import CompiledQuery
from app.domain.column_types import column_kind, plain_type
from app.domain.errors import QueryValidationError, SecurityPolicyError
from app.domain.models import TableSchema
from app.domain.query_ir import (
    MAX_BUCKETS,
    AggregateQueryIR,
    AnomaliesQueryIR,
    CohortRetentionQueryIR,
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    DetailQueryIR,
    DistributionQueryIR,
    ForecastQueryIR,
    FunnelQueryIR,
    OutliersQueryIR,
    PercentilesQueryIR,
    QueryIR,
    ReconciliationLookupQueryIR,
    TrendQueryIR,
    series_trend,
)
from app.domain.query_parts import (
    MAX_QUERY_ROWS,
    AggregateFunction,
    AggregateMetricSpec,
    FilterOperator,
    FilterPredicate,
    Lookup,
    SortSpec,
)
from app.domain.skill_ir import SkillQueryIR, TableQuery

COMPILER_VERSION = "1.7.0"

_FORBIDDEN_FUNCTIONS = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_text",
    "read_blob",
    "glob",
    "sqlite_scan",
    "sqlite_attach",
    "postgres_scan",
    "mysql_scan",
    "parquet_scan",
    "duckdb_tables",
    "duckdb_columns",
    "duckdb_databases",
    "duckdb_settings",
    "duckdb_extensions",
    "current_setting",
    "getenv",
}

_FORBIDDEN_TABLES = {
    "information_schema",
    "pg_catalog",
    "sqlite_master",
    "sqlite_schema",
    "duckdb_tables",
    "duckdb_columns",
    "duckdb_settings",
}


def _hash_ir(ir: QueryIR) -> str:
    payload = json.dumps(asdict(ir), sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _arrow_type(schema: TableSchema, field_id: str) -> str:
    return next((plain_type(col.arrow_type) for col in schema.columns if col.name == field_id), "")


def _is_numeric(schema: TableSchema, field_id: str) -> bool:
    return column_kind(_arrow_type(schema, field_id)) == "number"


def _is_temporal(schema: TableSchema, field_id: str) -> bool:
    return column_kind(_arrow_type(schema, field_id)) == "date"


def _is_text(schema: TableSchema, field_id: str) -> bool:
    return column_kind(_arrow_type(schema, field_id)) == "text"


def _iso_bound(value: Any) -> date | datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return parse_bound(value, "value")
    except QueryValidationError:
        return None


def validate_sql_ast(sql: str) -> Any:
    try:
        import sqlglot
        from sqlglot import exp
    except ImportError as exc:
        raise SecurityPolicyError("SQL AST validator unavailable: sqlglot is required") from exc

    parsed = sqlglot.parse(sql, read="duckdb")
    if len(parsed) != 1 or parsed[0] is None:
        raise SecurityPolicyError("SQL must parse to exactly one statement")
    root = parsed[0]
    if not isinstance(root, exp.Select) and not isinstance(root, exp.Union):
        raise SecurityPolicyError(f"Top-level statement must be SELECT, got {type(root).__name__}")

    forbidden_node_types = (
        exp.Create,
        exp.Drop,
        exp.Alter,
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Command,
        exp.Pragma,
        exp.Set,
        exp.Attach,
        exp.Detach,
    )
    for node in root.walk():
        if isinstance(node, forbidden_node_types):
            raise SecurityPolicyError(f"Forbidden SQL AST node: {type(node).__name__}")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise SecurityPolicyError("WITH RECURSIVE is forbidden")
        if isinstance(node, (exp.Func, exp.Anonymous)):
            fname = (node.name or "").lower()
            if fname in _FORBIDDEN_FUNCTIONS or fname.startswith("duckdb_") or fname.startswith("read_"):
                raise SecurityPolicyError(f"Forbidden SQL function: {fname}")
        if isinstance(node, exp.Table):
            tname = (node.name or "").lower()
            tdb = (node.db or "").lower()
            if tname in _FORBIDDEN_TABLES or tdb in _FORBIDDEN_TABLES or tname.startswith("duckdb_"):
                raise SecurityPolicyError(f"Forbidden system catalog table: {tname}")
    return root


def _whole_day_filter(col_sql: str, op: FilterOperator, day: date, label: str, params: list[Any]) -> str:
    start = as_timestamp(day)
    if op in (FilterOperator.LT, FilterOperator.GTE):
        params.append(start)
        return f"{col_sql} {'<' if op == FilterOperator.LT else '>='} ?"
    end = as_timestamp(day_after(day, label))
    if op == FilterOperator.LTE:
        params.append(end)
        return f"{col_sql} < ?"
    if op == FilterOperator.GT:
        params.append(end)
        return f"{col_sql} >= ?"
    params.extend([start, end])
    if op == FilterOperator.EQ:
        return f"({col_sql} >= ? AND {col_sql} < ?)"
    return f"({col_sql} < ? OR {col_sql} >= ?)"


_EMPTY_PERIOD_IS_ZERO = (AggregateFunction.SUM, AggregateFunction.COUNT, AggregateFunction.COUNT_DISTINCT)

JOIN_FANOUT_START = "Join fan-out: "
JOINED_SOURCE = "__joined"
DISTINCT_SOURCE = "__once"
def _order_by(requested: list[str], order_by: tuple[SortSpec, ...], tie_breakers: tuple[str, ...]) -> str:
    named = {o.field_id for o in order_by}
    items = [*requested, *(quote_ident(column) for column in dict.fromkeys(tie_breakers) if column not in named)]
    return f" ORDER BY {', '.join(items)}" if items else ""


def _check_in_values(field_id: str, values: tuple[Any, ...]) -> None:
    failed = ("filters", field_id)
    if any(v is None for v in values):
        raise QueryValidationError(
            f"Filter on {field_id!r} with 'in' can't match missing values; "
            "remove null from the list, or use is_null to find missing values",
            failed_fields=failed,
        )
    kinds: set[str] = set()
    for v in values:
        if isinstance(v, bool):
            kinds.add("boolean")
        elif isinstance(v, (int, float)):
            kinds.add("number")
        elif isinstance(v, str):
            kinds.add("text")
        else:
            raise QueryValidationError(
                f"Filter on {field_id!r} with 'in' takes a list of text, numbers or booleans",
                failed_fields=failed,
            )
    if len(kinds) > 1:
        raise QueryValidationError(
            f"Filter on {field_id!r} with 'in' needs values of one kind, got {' and '.join(sorted(kinds))}",
            failed_fields=failed,
        )


def _check_value_kind(schema: TableSchema, field_id: str, value: Any) -> None:
    kind = column_kind(_arrow_type(schema, field_id))
    given = "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "text"
    fits = given == kind or (kind == "date" and given == "text") or (kind == "number" and given == "text" and _reads_as_number(value))
    if not fits:
        example = {"number": "a number such as 42", "text": 'text such as "9007"', "boolean": "true or false", "date": 'a date such as "2026-01-31"'}
        raise QueryValidationError(
            f"Filter on {field_id!r}: the column holds {kind} values, so give {example[kind]} (got {given})",
            failed_fields=("filters", field_id),
        )


def _reads_as_number(value: str) -> bool:
    try:
        float(value)
    except ValueError:
        return False
    return True


def period_bounds(start: str, end: str, period: str) -> tuple[datetime, str, datetime]:
    start_value = parse_bound(start, f"{period}_start")
    end_value = parse_bound(end, f"{period}_end")
    start_dt = start_value if isinstance(start_value, datetime) else datetime.combine(start_value, time.min)
    end_bound: date | datetime
    if isinstance(end_value, datetime):
        end_op, end_bound, valid = "<=", end_value, start_dt <= end_value
    else:
        end_op, end_bound = "<", day_after(end_value, f"{period}_end")
        valid = start_dt < datetime.combine(end_bound, time.min)
    if not valid:
        raise QueryValidationError(
            f"{period}_start must not be after {period}_end",
            failed_fields=(f"{period}_start", f"{period}_end"),
        )
    return as_timestamp(start_value), end_op, as_timestamp(end_bound)


def _with_cte(sql: str, cte: str) -> str:
    return f"WITH {cte}, {sql[len('WITH '):]}" if sql.startswith("WITH ") else f"WITH {cte} {sql}"


class SqlGlotQueryCompiler:
    def _source(self, ir: QueryIR, schemas: dict[str, TableSchema]) -> tuple[str, dict[str, TableSchema], str]:
        table_id = str(getattr(ir, "table_id", "") or "")
        lookups: tuple[Lookup, ...] = getattr(ir, "lookups", ())
        once = bool(getattr(ir, "distinct_rows", False))
        if once and table_id not in schemas:
            raise QueryValidationError(f"Unknown table_id: {table_id!r}", failed_fields=("table_id",))
        fact_cte = f"{DISTINCT_SOURCE} AS (SELECT DISTINCT * FROM {quote_ident(table_id)})" if once else ""
        fact_sql = DISTINCT_SOURCE if once else quote_ident(table_id)
        if not lookups:
            return fact_sql, schemas, fact_cte
        if table_id not in schemas:
            raise QueryValidationError(f"Unknown table_id: {table_id!r}", failed_fields=("table_id",))
        fact = schemas[table_id]
        columns = list(fact.columns)
        picks: list[str] = []
        joins: list[str] = []
        guards: list[str] = []
        distinct: list[str] = []
        for number, lookup in enumerate(lookups, 1):
            if lookup.table_id == table_id or lookup.table_id not in schemas:
                raise QueryValidationError(f"Unknown lookup table {lookup.table_id!r}: name another table of this dataset", failed_fields=("lookups",))
            dim = schemas[lookup.table_id]
            on_sql = self._validate_field(table_id, lookup.on, schemas)
            key_sql = self._validate_field(lookup.table_id, lookup.key, schemas)
            kinds = column_kind(_arrow_type(fact, lookup.on)), column_kind(_arrow_type(dim, lookup.key))
            if kinds[0] != kinds[1]:
                raise QueryValidationError(
                    f"{table_id}.{lookup.on} holds {kinds[0]} values but {lookup.table_id}.{lookup.key} holds {kinds[1]} values, so they can't match",
                    failed_fields=("lookups",),
                )
            alias = f"__d{number}"
            distinct.append(f"{alias} AS (SELECT DISTINCT * FROM {quote_ident(lookup.table_id)})")
            joins.append(f" LEFT JOIN {alias} ON __f.{on_sql} = {alias}.{key_sql}")
            message = (
                f"{JOIN_FANOUT_START}{lookup.table_id}.{lookup.key} has values whose rows differ, so joining on it would count {table_id} "
                f"rows more than once. Look up a column whose values are unique, or summarise {lookup.table_id} in its own query."
            )
            guards.append(f"WHEN (SELECT COUNT({key_sql}) - COUNT(DISTINCT {key_sql}) FROM {alias}) > 0 THEN error({sql_text(message)})")
            for column in dim.columns:
                name = f"{lookup.table_id}.{column.name}"
                if any(c.name == name for c in columns):
                    raise QueryValidationError(f"{table_id} already has a column named {name!r}", failed_fields=("lookups",))
                picks.append(f"{alias}.{quote_ident(column.name)} AS {quote_ident(name)}")
                columns.append(replace(column, name=name))
        cte = ", ".join([*([fact_cte] if fact_cte else []), *distinct]) + ", " + (
            f"{JOINED_SOURCE} AS (SELECT __f.*, {', '.join(picks)} FROM {fact_sql} AS __f{''.join(joins)} "
            f"WHERE CASE {' '.join(guards)} ELSE TRUE END)"
        )
        return JOINED_SOURCE, {**schemas, table_id: replace(fact, columns=tuple(columns))}, cte

    def _validate_field(
        self, table_id: str, field_id: str, schemas: dict[str, TableSchema], *, table_arg: str = "table_id"
    ) -> str:
        if table_id not in schemas:
            raise QueryValidationError(f"Unknown table_id: {table_id!r}", failed_fields=(table_arg,))
        valid_cols = {c.name for c in schemas[table_id].columns}
        if field_id not in valid_cols:
            raise QueryValidationError(
                f"Unknown field_id {field_id!r} on table {table_id!r}",
                failed_fields=(field_id,),
            )
        return quote_ident(field_id)

    def _compile_filters(
        self,
        table_id: str,
        filters: tuple[FilterPredicate, ...],
        schemas: dict[str, TableSchema],
        params: list[Any],
    ) -> str:
        if not filters:
            return ""
        clauses: list[str] = []
        for f in filters:
            col_sql = self._validate_field(table_id, f.field_id, schemas)
            if f.op == FilterOperator.IS_NULL:
                clauses.append(f"{col_sql} IS NULL")
            elif f.op == FilterOperator.IS_NOT_NULL:
                clauses.append(f"{col_sql} IS NOT NULL")
            elif f.op == FilterOperator.IN:
                if not isinstance(f.value, tuple) or not f.value:
                    raise QueryValidationError(
                        f"Filter on {f.field_id!r} with 'in' needs a non-empty list value",
                        failed_fields=("filters", f.field_id),
                    )
                _check_in_values(f.field_id, f.value)
                for value in f.value:
                    _check_value_kind(schemas[table_id], f.field_id, value)
                placeholders = ", ".join("?" for _ in f.value)
                params.extend(f.value)
                clauses.append(f"{col_sql} IN ({placeholders})")
            else:
                op_map = {
                    FilterOperator.EQ: "=",
                    FilterOperator.NEQ: "!=",
                    FilterOperator.GT: ">",
                    FilterOperator.GTE: ">=",
                    FilterOperator.LT: "<",
                    FilterOperator.LTE: "<=",
                }
                if f.value is None or isinstance(f.value, (tuple, dict)):
                    raise QueryValidationError(
                        f"Filter on {f.field_id!r} with {f.op.value!r} needs a single value; "
                        "use is_null or is_not_null to test for missing values",
                        failed_fields=("filters", f.field_id),
                    )
                _check_value_kind(schemas[table_id], f.field_id, f.value)
                sql_op = op_map[f.op]
                dated_text = _is_text(schemas[table_id], f.field_id) and _iso_bound(f.value) is not None
                if dated_text:
                    col_sql = f"TRY_CAST({col_sql} AS TIMESTAMPTZ)"
                if (dated_text or _is_temporal(schemas[table_id], f.field_id)) and isinstance(f.value, str):
                    bound = parse_bound(f.value, f.field_id)
                    if not isinstance(bound, datetime):
                        clauses.append(_whole_day_filter(col_sql, f.op, bound, f.field_id, params))
                        continue
                    params.append(bound)
                else:
                    params.append(f.value)
                clauses.append(f"{col_sql} {sql_op} ?")
        return " WHERE " + " AND ".join(clauses)

    @staticmethod
    def _require_numeric(schema: TableSchema, func: AggregateFunction, field_id: str, key: str) -> None:
        if func in (AggregateFunction.SUM, AggregateFunction.AVG) and not _is_numeric(schema, field_id):
            raise QueryValidationError(
                f"{func.value} needs a numeric column, but {field_id!r} is {_arrow_type(schema, field_id) or 'not numeric'}. "
                "Use count or count_distinct for text columns.",
                failed_fields=(key,),
            )

    def _metric_sql(self, table_id: str, spec: AggregateMetricSpec, schemas: dict[str, TableSchema], key: str) -> str:
        if spec.metric_id and not spec.field_id:
            raise QueryValidationError(
                f"Metric {spec.metric_id!r} was not resolved to an approved definition", failed_fields=(key,)
            )
        if table_id not in schemas:
            raise QueryValidationError(f"Unknown table_id: {table_id!r}", failed_fields=("table_id",))
        if spec.field_id == "*":
            if spec.func != AggregateFunction.COUNT:
                raise QueryValidationError(
                    "'*' can only be counted: use func count with field_id '*' to count rows", failed_fields=(key,)
                )
            return "1"
        col_sql = self._validate_field(table_id, spec.field_id, schemas)
        self._require_numeric(schemas[table_id], spec.func, spec.field_id, key)
        return col_sql

    def _date_column(
        self,
        table_id: str,
        source: str,
        field_id: str,
        schemas: dict[str, TableSchema],
        filters: tuple[FilterPredicate, ...],
        params: list[Any],
    ) -> tuple[str, list[str]]:
        col_sql = self._validate_field(table_id, field_id, schemas)
        if _is_temporal(schemas[table_id], field_id):
            return col_sql, []
        parsed = f"TRY_CAST({col_sql} AS TIMESTAMPTZ)"
        where_sql = self._compile_filters(table_id, filters, schemas, params)
        return parsed, [
            f"__dates AS (SELECT COUNT({col_sql}) AS present, COUNT({parsed}) AS readable FROM {source}{where_sql})"
        ]

    def _year_before(
        self, ir: TrendQueryIR, source: str, date_sql: str, agg: str, empty: str, schemas: dict[str, TableSchema], params: list[Any]
    ) -> list[str]:
        if any(f.field_id == ir.date_field and f.op in (FilterOperator.GT, FilterOperator.GTE, FilterOperator.EQ, FilterOperator.IN) for f in ir.filters):
            raise QueryValidationError(
                f"compare_year needs the rows of the year before, but a filter on {ir.date_field!r} hides them. "
                "Drop its lower bound and set starting_from to the first period to show.",
                failed_fields=("filters", ir.date_field),
            )
        back = "364 DAY" if ir.grain in ("day", "week") else "1 YEAR"
        period = f"CAST(DATE_TRUNC('{ir.grain}', {date_sql}) AS DATE)"

        def dated() -> str:
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            return f"{where_sql} AND {date_sql} IS NOT NULL" if where_sql else f" WHERE {date_sql} IS NOT NULL"

        return [
            f"__through AS (SELECT MAX(CAST({date_sql} AS DATE)) AS day, MIN({period}) AS first_period, MAX({period}) AS last_period, "
            f"{one_row_per_period(f'CAST({date_sql} AS DATE)', ir.grain)} AS whole FROM {source}{dated()})",
            f"__before AS (SELECT {period} AS period, {agg} AS v FROM {source}{dated()} AND ({period} <> "
            f"(SELECT CAST(last_period - INTERVAL {back} AS DATE) FROM __through) OR CAST({date_sql} AS DATE) <= (SELECT CAST(day - INTERVAL {back} AS DATE) FROM __through)) "
            "GROUP BY 1)",
            f"__year AS (SELECT p.period, CASE WHEN CAST(p.period - INTERVAL {back} AS DATE) < t.first_period THEN NULL WHEN b.period IS NULL THEN {empty} ELSE b.v END AS year_ago, "
            f"t.whole OR CAST(p.period + INTERVAL {GRAIN_STEP[ir.grain]} - INTERVAL 1 DAY AS DATE) <= t.day AS complete "
            f"FROM __periods p CROSS JOIN __through t LEFT JOIN __before b ON b.period = CAST(p.period - INTERVAL {back} AS DATE))",
        ]

    def _skill_scope(self, ir: SkillQueryIR, source: str, schemas: dict[str, TableSchema], params: list[Any], max_rows: int) -> SkillScope:
        table = ir.table_id
        if table not in schemas:
            raise QueryValidationError(f"Unknown table_id: {table!r}", failed_fields=("table_id",))
        return SkillScope(
            source=source,
            params=params,
            field=lambda field: self._validate_field(table, field, schemas),
            arrow_type=lambda field: _arrow_type(schemas[table], field),
            where=lambda filters: self._compile_filters(table, filters, schemas, params),
            date=lambda field: self._date_column(table, source, field, schemas, ir.filters, params),
            measure=lambda metric, key: self._metric_sql(table, metric, schemas, key),
            max_rows=max_rows,
        )

    @staticmethod
    def _cohort_bounds(ir: CohortRetentionQueryIR, params: list[Any]) -> str:
        days: dict[str, date] = {}
        for value, label in ((ir.cohorts_from, "cohorts_from"), (ir.cohorts_to, "cohorts_to")):
            if value:
                bound = parse_bound(value, label)
                days[label] = bound.date() if isinstance(bound, datetime) else bound
        if len(days) == 2 and days["cohorts_from"] > days["cohorts_to"]:
            raise QueryValidationError("cohorts_from must not be after cohorts_to", failed_fields=("cohorts_from", "cohorts_to"))
        tests = {"cohorts_from": ">=", "cohorts_to": "<="}
        params.extend(days.values())
        bounds = [f"cohort {tests[label]} CAST(DATE_TRUNC('{ir.grain}', CAST(? AS DATE)) AS DATE)" for label in days]
        return " WHERE " + " AND ".join(bounds) if bounds else ""

    def _compile_agg_expr(
        self, func: AggregateFunction, col_sql: str, alias: str
    ) -> str:
        safe_alias = quote_ident(alias)
        if func == AggregateFunction.COUNT_DISTINCT:
            return f"COUNT(DISTINCT {col_sql}) AS {safe_alias}"
        return f"{func.value.upper()}({col_sql}) AS {safe_alias}"

    def reads_only_filtered_rows(self, ir: QueryIR, schemas: dict[str, TableSchema], sql: str) -> bool:
        filters = getattr(ir, "filters", ())
        if not filters or isinstance(ir, ReconciliationLookupQueryIR):
            return False
        source, known, _ = self._source(ir, schemas)
        where = self._compile_filters(ir.table_id, filters, known, [])
        reads = sql.split(source)
        return all(
            before.endswith(" FROM ") and after.startswith(where) and not after.startswith(f"{where} OR ")
            for before, after in zip(reads, reads[1:])
            if not after.startswith(" AS (")
        )

    def compile(
        self,
        ir: QueryIR,
        schemas: dict[str, TableSchema],
        max_rows: int = MAX_QUERY_ROWS,
    ) -> CompiledQuery:
        if isinstance(ir, (ForecastQueryIR, AnomaliesQueryIR)):
            base = self.compile(series_trend(ir), schemas, max_rows)
            return replace(base, query_ir_hash=_hash_ir(ir), operation=ir.operation, template_name=f"{ir.operation}_v1")
        params: list[Any] = []
        source, schemas, joined = self._source(ir, schemas)
        row_limit = min(max(1, getattr(ir, "limit", max_rows)), max_rows)
        limit = row_limit + 1
        ir_hash = _hash_ir(ir)

        if isinstance(ir, TableQuery):
            skill = compile_skill(ir, self._skill_scope(ir, source, schemas, params, max_rows))
            sql, template_name, row_limit = skill.sql, skill.template_name, skill.row_limit

        elif isinstance(ir, AggregateQueryIR):
            if not ir.metrics:
                raise QueryValidationError("AggregateQueryIR requires at least one metric", failed_fields=("metrics",))
            tbl_sql = source
            select_parts = [self._validate_field(ir.table_id, g, schemas) for g in ir.group_by]
            for m in ir.metrics:
                col_sql = self._metric_sql(ir.table_id, m, schemas, "metrics")
                select_parts.append(self._compile_agg_expr(m.func, col_sql, m.alias))
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            group_sql = (
                " GROUP BY " + ", ".join(self._validate_field(ir.table_id, g, schemas) for g in ir.group_by)
                if ir.group_by
                else ""
            )
            valid_aliases = {m.alias for m in ir.metrics} | set(ir.group_by)
            order_items = []
            for o in ir.order_by:
                if o.field_id not in valid_aliases:
                    raise QueryValidationError(
                        f"Unknown order_by field {o.field_id!r}",
                        failed_fields=("order_by", o.field_id),
                    )
                order_items.append(f"{quote_ident(o.field_id)} {o.direction.upper()}")
            order_sql = _order_by(order_items, ir.order_by, ir.group_by)
            sql = f"SELECT {', '.join(select_parts)} FROM {tbl_sql}{where_sql}{group_sql}{order_sql} LIMIT {limit}"
            template_name = "aggregate_v2"

        elif isinstance(ir, DetailQueryIR):
            if not ir.select_fields:
                raise QueryValidationError("DetailQueryIR requires select_fields", failed_fields=("select_fields",))
            tbl_sql = source
            cols_sql = ", ".join(self._validate_field(ir.table_id, c, schemas) for c in ir.select_fields)
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            order_items = [
                f"{self._validate_field(ir.table_id, o.field_id, schemas)} {o.direction.upper()}"
                for o in ir.order_by
            ]
            order_sql = _order_by(order_items, ir.order_by, ir.select_fields) if order_items else ""
            sql = f"SELECT {cols_sql} FROM {tbl_sql}{where_sql}{order_sql} LIMIT {limit}"
            template_name = "detail_v2"

        elif isinstance(ir, ComparePeriodsQueryIR):
            tbl_sql = source
            date_sql, ctes = self._date_column(ir.table_id, source, ir.date_field, schemas, ir.filters, params)
            check_dates = bool(ctes)
            metric_col = self._metric_sql(ir.table_id, ir.metric, schemas, "metric")
            agg_fn = "COUNT(DISTINCT" if ir.metric.func == AggregateFunction.COUNT_DISTINCT else f"{ir.metric.func.value.upper()}("
            current_start, current_op, current_end = period_bounds(ir.current_start, ir.current_end, "current")
            previous_start, previous_op, previous_end = period_bounds(ir.previous_start, ir.previous_end, "previous")
            in_current = f"{date_sql} >= ? AND {date_sql} {current_op} ?"
            in_previous = f"{date_sql} >= ? AND {date_sql} {previous_op} ?"
            bounds = [current_start, current_end, previous_start, previous_end]
            params.extend(bounds)
            group_cols = [self._validate_field(ir.table_id, g, schemas) for g in ir.group_by]
            group_prefix = (", ".join(group_cols) + ", ") if group_cols else ""
            group_clause = (" GROUP BY " + ", ".join(group_cols)) if group_cols else ""
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            params.extend(bounds)
            in_either = f"(({in_current}) OR ({in_previous}))"
            where_sql = f"{where_sql} AND {in_either}" if where_sql else f" WHERE {in_either}"
            empty_is_zero = ir.metric.func in _EMPTY_PERIOD_IS_ZERO
            current = f"{agg_fn} CASE WHEN {in_current} THEN {metric_col} ELSE NULL END)"
            previous = f"{agg_fn} CASE WHEN {in_previous} THEN {metric_col} ELSE NULL END)"
            ctes.append(
                f"__compare AS (SELECT {group_prefix}"
                f"{f'COALESCE({current}, 0)' if empty_is_zero else current} AS current_value, "
                f"{f'COALESCE({previous}, 0)' if empty_is_zero else previous} AS previous_value, "
                f"TRUE AS kept FROM {tbl_sql}{where_sql}{group_clause})"
            )
            ordering = ", ".join(["c.current_value DESC NULLS LAST", *(f"c.{g}" for g in group_cols)])
            sql = checked_select(
                ctes,
                [*(f"c.{g}" for g in group_cols), "c.current_value", "c.previous_value"],
                "__compare c",
                "c.kept",
                f" ORDER BY {ordering} LIMIT {limit}",
                check_dates,
            )
            template_name = "compare_periods_v3"

        elif isinstance(ir, ContributionBreakdownQueryIR):
            tbl_sql = source
            dim_sql = self._validate_field(ir.table_id, ir.dimension_field, schemas)
            metric_col = self._metric_sql(ir.table_id, ir.metric, schemas, "metric")
            agg_sql = self._compile_agg_expr(ir.metric.func, metric_col, ir.metric.alias)
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            alias = quote_ident(ir.metric.alias)
            adds_up = ir.metric.func in (AggregateFunction.SUM, AggregateFunction.COUNT)
            share = f", {alias} / NULLIF(SUM({alias}) OVER (), 0) AS share" if adds_up else ""
            sql = (
                f"SELECT {dim_sql}, {agg_sql}{share} FROM {tbl_sql}{where_sql} "
                f"GROUP BY {dim_sql} ORDER BY {quote_ident(ir.metric.alias)} DESC, {dim_sql} LIMIT {limit}"
            )
            template_name = "contribution_breakdown_v3"

        elif isinstance(ir, DistributionQueryIR):
            tbl_sql = source
            col_sql = self._validate_field(ir.table_id, ir.field_id, schemas)
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            if _is_numeric(schemas[ir.table_id], ir.field_id):
                k = max(1, min(int(ir.buckets), MAX_BUCKETS))
                base_where = f"{where_sql} AND {col_sql} IS NOT NULL" if where_sql else f" WHERE {col_sql} IS NOT NULL"
                sql = (
                    f"WITH __dist_base AS (SELECT CAST({col_sql} AS DOUBLE) AS v FROM {tbl_sql}{base_where}), "
                    f"__dist_stats AS (SELECT MIN(v) AS mn, MAX(v) AS mx, AVG(v) AS av, COUNT(v) AS n FROM __dist_base) "
                    f"SELECT LEAST({k}, COALESCE(CAST(FLOOR((b.v - s.mn) / NULLIF(s.mx - s.mn, 0) * {k}) AS INTEGER), 0) + 1) AS bucket, "
                    f"MIN(b.v) AS bucket_min, MAX(b.v) AS bucket_max, COUNT(*) AS row_count, "
                    f"ANY_VALUE(s.mn) AS min_val, ANY_VALUE(s.mx) AS max_val, ANY_VALUE(s.av) AS avg_val, "
                    f"ANY_VALUE(s.n) AS non_null_count "
                    f"FROM __dist_base AS b CROSS JOIN __dist_stats AS s GROUP BY 1 ORDER BY 1 LIMIT {limit}"
                )
                template_name = "distribution_histogram_v2"
            else:
                sql = (
                    f"SELECT MIN({col_sql}) AS min_val, MAX({col_sql}) AS max_val, "
                    f"COUNT({col_sql}) AS non_null_count, COUNT(DISTINCT {col_sql}) AS distinct_count "
                    f"FROM {tbl_sql}{where_sql} LIMIT {limit}"
                )
                template_name = "distribution_summary_v2"

        elif isinstance(ir, ReconciliationLookupQueryIR):
            missing_tables = tuple(
                arg
                for arg, tid in (("left_table_id", ir.left_table_id), ("right_table_id", ir.right_table_id))
                if tid not in schemas
            )
            if missing_tables:
                raise QueryValidationError(
                    "Unknown table in reconciliation_lookup",
                    failed_fields=missing_tables,
                )
            l_tbl = quote_ident(ir.left_table_id)
            r_tbl = quote_ident(ir.right_table_id)
            l_key = self._validate_field(ir.left_table_id, ir.left_key, schemas, table_arg="left_table_id")
            r_key = self._validate_field(ir.right_table_id, ir.right_key, schemas, table_arg="right_table_id")
            l_amt = self._validate_field(ir.left_table_id, ir.left_amount_field, schemas, table_arg="left_table_id")
            r_amt = self._validate_field(ir.right_table_id, ir.right_amount_field, schemas, table_arg="right_table_id")
            for arg, table_id, field_id in (
                ("left_amount_field", ir.left_table_id, ir.left_amount_field),
                ("right_amount_field", ir.right_table_id, ir.right_amount_field),
            ):
                if not _is_numeric(schemas[table_id], field_id):
                    raise QueryValidationError(
                        f"{arg} {field_id!r} is {_arrow_type(schemas[table_id], field_id)}, not a number; "
                        "reconcile on a numeric amount column.",
                        failed_fields=(arg,),
                    )
            left_key_type = _arrow_type(schemas[ir.left_table_id], ir.left_key)
            right_key_type = _arrow_type(schemas[ir.right_table_id], ir.right_key)
            both_numeric = _is_numeric(schemas[ir.left_table_id], ir.left_key) and _is_numeric(schemas[ir.right_table_id], ir.right_key)
            if left_key_type != right_key_type and not both_numeric:
                l_key_expr, r_key_expr = f"CAST({l_key} AS VARCHAR)", f"CAST({r_key} AS VARCHAR)"
            else:
                l_key_expr, r_key_expr = l_key, r_key
            left_cols = {c.name for c in schemas[ir.left_table_id].columns}
            right_cols = {c.name for c in schemas[ir.right_table_id].columns}
            unknown = [f.field_id for f in ir.filters if f.field_id not in left_cols | right_cols]
            if unknown:
                raise QueryValidationError(
                    f"Filter fields not found in either table: {unknown}",
                    failed_fields=("filters", *unknown),
                )
            l_where = self._compile_filters(
                ir.left_table_id, tuple(f for f in ir.filters if f.field_id in left_cols), schemas, params
            )
            r_where = self._compile_filters(
                ir.right_table_id, tuple(f for f in ir.filters if f.field_id in right_cols), schemas, params
            )
            sql = (
                f"WITH __rec AS (SELECT COALESCE(l.__key, r.__key) AS match_key, "
                f"COALESCE(l.left_total, 0) AS left_total, "
                f"COALESCE(r.right_total, 0) AS right_total, "
                f"(COALESCE(l.left_total, 0) - COALESCE(r.right_total, 0)) AS variance "
                f"FROM (SELECT {l_key_expr} AS __key, SUM({l_amt}) AS left_total FROM {l_tbl}{l_where} GROUP BY 1) l "
                f"FULL OUTER JOIN (SELECT {r_key_expr} AS __key, SUM({r_amt}) AS right_total FROM {r_tbl}{r_where} GROUP BY 1) r "
                f"ON l.__key = r.__key) "
                f"SELECT match_key, left_total, right_total, variance, "
                f"SUM(CASE WHEN variance <> 0 THEN 1 ELSE 0 END) OVER () AS mismatched_keys, "
                f"COUNT(*) OVER () AS keys_compared "
                f"FROM __rec ORDER BY ABS(variance) DESC, match_key NULLS LAST LIMIT {limit}"
            )
            template_name = "reconciliation_lookup_v3"

        elif isinstance(ir, TrendQueryIR):
            tbl_sql = source
            date_sql, ctes = self._date_column(ir.table_id, source, ir.date_field, schemas, ir.filters, params)
            check_dates = bool(ctes)
            metric_col = self._metric_sql(ir.table_id, ir.metric, schemas, "metric")
            agg = (
                f"COUNT(DISTINCT {metric_col})"
                if ir.metric.func == AggregateFunction.COUNT_DISTINCT
                else f"{ir.metric.func.value.upper()}({metric_col})"
            )
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            dated = f"{where_sql} AND {date_sql} IS NOT NULL" if where_sql else f" WHERE {date_sql} IS NOT NULL"
            empty = "0" if ir.metric.func in _EMPTY_PERIOD_IS_ZERO else "NULL"
            previous = "LAG(v) OVER (ORDER BY period)"
            adds_up = ir.metric.func in (AggregateFunction.SUM, AggregateFunction.COUNT)
            running = ", SUM(v) OVER (ORDER BY period ROWS UNBOUNDED PRECEDING) AS running_total" if adds_up else ""
            ctes += [
                f"__trend AS (SELECT CAST(DATE_TRUNC('{ir.grain}', {date_sql}) AS DATE) AS period, {agg} AS v "
                f"FROM {tbl_sql}{dated} GROUP BY 1)",
                f"__periods AS (SELECT CAST(UNNEST(generate_series(MIN(period), MAX(period), INTERVAL {GRAIN_STEP[ir.grain]})) AS DATE) "
                f"AS period FROM __trend)",
                f"__series AS (SELECT p.period, CASE WHEN t.period IS NULL THEN {empty} ELSE t.v END AS v "
                f"FROM __periods p LEFT JOIN __trend t ON t.period = p.period)",
                f"__calc AS (SELECT period, v, "
                f"AVG(v) OVER (ORDER BY period ROWS BETWEEN {int(ir.window) - 1} PRECEDING AND CURRENT ROW) AS moving_average, "
                f"v - {previous} AS change, (v - {previous}) / NULLIF(ABS({previous}), 0) AS growth, "
                f"ROW_NUMBER() OVER (ORDER BY period DESC) AS recency{running} FROM __series)",
            ]
            shown, joined_calc, kept = "", "__calc c", "TRUE" if ir.starting_from else f"c.recency <= {limit}"
            year_columns: list[str] = []
            if ir.compare_year:
                ctes += self._year_before(ir, tbl_sql, date_sql, agg, empty, schemas, params)
                year_columns = ["y.year_ago", "c.v - y.year_ago AS change_on_year", "(c.v - y.year_ago) / NULLIF(ABS(y.year_ago), 0) AS growth_on_year", "y.complete"]
                joined_calc = "__calc c JOIN __year y ON y.period = c.period"
            for bound, comparison in ((ir.starting_from, ">="), (ir.starting_to, "<=")):
                if bound:
                    moment = parse_bound(bound, "starting_from" if comparison == ">=" else "starting_to")
                    params.append(moment.date() if isinstance(moment, datetime) else moment)
                    shown += f" AND c.period {comparison} CAST(DATE_TRUNC('{ir.grain}', CAST(? AS DATE)) AS DATE)"
            sql = checked_select(
                ctes,
                [
                    "c.period",
                    f"c.v AS {quote_ident(ir.metric.alias)}",
                    "c.moving_average",
                    "c.change",
                    "c.growth",
                    *(["c.running_total"] if adds_up and not ir.starting_from else []),
                    *year_columns,
                ],
                joined_calc,
                kept + shown,
                f" ORDER BY c.period LIMIT {limit}" if ir.starting_from else f" ORDER BY c.recency > {row_limit}, c.period LIMIT {limit}",
                check_dates,
            )
            template_name = "trend_v4" if ir.compare_year else "trend_v3"

        elif isinstance(ir, CohortRetentionQueryIR):
            entity_sql = self._validate_field(ir.table_id, ir.entity_field, schemas)
            date_sql, ctes = self._date_column(ir.table_id, source, ir.date_field, schemas, ir.filters, params)
            check_dates = bool(ctes)
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            present = f"{date_sql} IS NOT NULL AND {entity_sql} IS NOT NULL"
            kept = f"{where_sql} AND {present}" if where_sql else f" WHERE {present}"
            ctes += [
                f"__acts AS (SELECT {entity_sql} AS entity, CAST(DATE_TRUNC('{ir.grain}', {date_sql}) AS DATE) AS period "
                f"FROM {source}{kept} GROUP BY 1, 2)",
                "__first AS (SELECT entity, MIN(period) AS cohort FROM __acts GROUP BY entity)",
                f"__sizes AS (SELECT cohort, COUNT(*) AS cohort_size FROM __first{self._cohort_bounds(ir, params)} GROUP BY cohort)",
                f"__steps AS (SELECT UNNEST(range(0, {int(ir.periods) + 1})) AS period_number)",
                f"__cells AS (SELECT s.cohort, n.period_number, s.cohort_size FROM __sizes s CROSS JOIN __steps n "
                f"WHERE CAST(s.cohort + n.period_number * INTERVAL {GRAIN_STEP[ir.grain]} AS DATE) <= (SELECT MAX(period) FROM __acts))",
                f"__active AS (SELECT f.cohort, date_diff('{ir.grain}', f.cohort, a.period) AS period_number, COUNT(*) AS active "
                f"FROM __acts a JOIN __first f ON a.entity = f.entity GROUP BY 1, 2)",
                "__grid AS (SELECT c.cohort, c.period_number, c.cohort_size, COALESCE(a.active, 0) AS active_count, "
                "CAST(COALESCE(a.active, 0) AS DOUBLE) / c.cohort_size AS retention, "
                "ROW_NUMBER() OVER (ORDER BY c.cohort DESC, c.period_number) AS recency "
                "FROM __cells c LEFT JOIN __active a ON a.cohort = c.cohort AND a.period_number = c.period_number)",
            ]
            sql = checked_select(
                ctes,
                ["g.cohort", "g.period_number", "g.cohort_size", "g.active_count", "g.retention"],
                "__grid g",
                f"g.recency <= {limit}",
                f" ORDER BY g.recency > {row_limit}, g.cohort, g.period_number LIMIT {limit}",
                check_dates,
            )
            template_name = "cohort_retention_v1"

        elif isinstance(ir, FunnelQueryIR):
            entity_sql = self._validate_field(ir.table_id, ir.entity_field, schemas)
            step_sql = self._validate_field(ir.table_id, ir.step_field, schemas)
            date_sql, ctes = self._date_column(ir.table_id, source, ir.date_field, schemas, ir.filters, params)
            check_dates = bool(ctes)
            numbering = " ".join(f"WHEN ? THEN {number}" for number in range(1, len(ir.steps) + 1))
            params.extend(ir.steps)
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            present = f"{date_sql} IS NOT NULL AND {entity_sql} IS NOT NULL"
            kept = f"{where_sql} AND {present}" if where_sql else f" WHERE {present}"
            window = f" AND e.at <= p.started_at + INTERVAL {int(ir.within_days)} DAY" if ir.within_days else ""
            ctes += [
                f"__events AS (SELECT entity, at, step_number FROM (SELECT {entity_sql} AS entity, {date_sql} AS at, "
                f"CASE CAST({step_sql} AS VARCHAR) {numbering} END AS step_number FROM {source}{kept}) WHERE step_number IS NOT NULL)",
                "__step1 AS (SELECT entity, MIN(at) AS started_at, MIN(at) AS reached_at FROM __events WHERE step_number = 1 GROUP BY entity)",
                *(
                    f"__step{number} AS (SELECT p.entity, p.started_at, MIN(e.at) AS reached_at FROM __step{number - 1} p "
                    f"JOIN __events e ON e.entity = p.entity AND e.step_number = {number} AND e.at >= p.reached_at{window} "
                    "GROUP BY p.entity, p.started_at)"
                    for number in range(2, len(ir.steps) + 1)
                ),
                "__counts AS ("
                + " UNION ALL ".join(
                    f"SELECT {number} AS step_number, CAST(? AS VARCHAR) AS step, COUNT(*) AS entities FROM __step{number}"
                    for number in range(1, len(ir.steps) + 1)
                )
                + ")",
                "__funnel AS (SELECT step_number, step, entities, "
                "CAST(entities AS DOUBLE) / NULLIF(FIRST_VALUE(entities) OVER (ORDER BY step_number), 0) AS conversion_from_start, "
                "CAST(entities AS DOUBLE) / NULLIF(LAG(entities) OVER (ORDER BY step_number), 0) AS conversion_from_previous "
                "FROM __counts)",
            ]
            params.extend(ir.steps)
            sql = checked_select(
                ctes,
                ["f.step_number", "f.step", "f.entities", "f.conversion_from_start", "f.conversion_from_previous"],
                "__funnel f",
                "TRUE",
                f" ORDER BY f.step_number LIMIT {limit}",
                check_dates,
            )
            template_name = "funnel_v1"

        elif isinstance(ir, PercentilesQueryIR):
            schema = schemas.get(ir.table_id)
            tbl_sql = source
            col_sql = self._validate_field(ir.table_id, ir.field_id, schemas)
            assert schema is not None
            if not _is_numeric(schema, ir.field_id):
                raise QueryValidationError(
                    f"percentiles needs a numeric column, but {ir.field_id!r} is {_arrow_type(schema, ir.field_id) or 'not numeric'}",
                    failed_fields=("field_id",),
                )
            group_cols = [self._validate_field(ir.table_id, g, schemas) for g in ir.group_by]
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            cuts = ", ".join(
                f"QUANTILE_CONT(CAST({col_sql} AS DOUBLE), {p}) AS {quote_ident('p' + format(p * 100, 'g').replace('.', '_'))}"
                for p in ir.percentiles
            )
            prefix = (", ".join(group_cols) + ", ") if group_cols else ""
            grouping = (" GROUP BY " + ", ".join(group_cols) + " ORDER BY " + ", ".join(group_cols)) if group_cols else ""
            sql = f"SELECT {prefix}{cuts}, COUNT({col_sql}) AS value_count FROM {tbl_sql}{where_sql}{grouping} LIMIT {limit}"
            template_name = "percentiles_v1"

        elif isinstance(ir, OutliersQueryIR):
            schema = schemas.get(ir.table_id)
            tbl_sql = source
            col_sql = self._validate_field(ir.table_id, ir.field_id, schemas)
            assert schema is not None
            if not _is_numeric(schema, ir.field_id):
                raise QueryValidationError(
                    f"outliers needs a numeric column, but {ir.field_id!r} is {_arrow_type(schema, ir.field_id) or 'not numeric'}",
                    failed_fields=("field_id",),
                )
            if len(ir.group_by) > 1:
                raise QueryValidationError("outliers accepts at most one group_by column", failed_fields=("group_by",))
            group_sql = self._validate_field(ir.table_id, ir.group_by[0], schemas) if ir.group_by else "NULL"
            where_sql = self._compile_filters(ir.table_id, ir.filters, schemas, params)
            valued = f"{where_sql} AND {col_sql} IS NOT NULL" if where_sql else f" WHERE {col_sql} IS NOT NULL"
            lower, upper = "b.q1 - 1.5 * (b.q3 - b.q1)", "b.q3 + 1.5 * (b.q3 - b.q1)"
            group_select = "o.grp AS group_value, " if ir.group_by else ""
            sql = (
                f"WITH __vals AS (SELECT {group_sql} AS grp, CAST({col_sql} AS DOUBLE) AS v FROM {tbl_sql}{valued}), "
                f"__bounds AS (SELECT grp, QUANTILE_CONT(v, 0.25) AS q1, QUANTILE_CONT(v, 0.75) AS q3 FROM __vals GROUP BY grp) "
                f"SELECT {group_select}ANY_VALUE(b.q1) AS q1, ANY_VALUE(b.q3) AS q3, "
                f"ANY_VALUE({lower}) AS lower_bound, ANY_VALUE({upper}) AS upper_bound, "
                f"COUNT(*) FILTER (WHERE o.v < {lower} OR o.v > {upper}) AS outlier_count, COUNT(*) AS value_count, "
                f"MIN(o.v) AS min_value, MAX(o.v) AS max_value "
                f"FROM __vals o JOIN __bounds b ON o.grp IS NOT DISTINCT FROM b.grp "
                f"GROUP BY o.grp ORDER BY outlier_count DESC, o.grp LIMIT {limit}"
            )
            template_name = "outliers_v2"
        else:
            raise QueryValidationError(f"Unsupported QueryIR type: {type(ir).__name__}")

        if joined:
            sql = _with_cte(sql, joined)
        root = validate_sql_ast(sql)
        names = [name.casefold() for name in root.named_selects]
        repeated = next((name for name in names if names.count(name) > 1), None)
        if repeated is not None:
            raise QueryValidationError(
                f"The query would return two columns named {repeated!r}. Give each metric an alias that differs "
                "from the other metrics and from the group_by and dimension columns.",
                failed_fields=tuple(k for k in ("metrics", "metric", "group_by", "dimension_field") if hasattr(ir, k)),
            )
        return CompiledQuery(
            sql=sql,
            parameters=tuple(params),
            query_ir_hash=ir_hash,
            compiler_version=COMPILER_VERSION,
            operation=ir.operation,
            template_name=template_name,
            row_limit=row_limit,
        )
