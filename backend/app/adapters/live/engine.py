import json
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Protocol, TypeVar

import pyarrow as pa
import sqlglot
from psycopg import sql
from sqlglot import exp

from app.adapters.live.columns import ColumnSql, stored_arrow_type
from app.adapters.live.filters import pushed_filters
from app.adapters.live.reduce import reduced_read
from app.adapters.live.session import RECONNECT_WAIT_SECONDS, LiveSession, NumberTooLargeError, live_session
from app.adapters.query.duckdb_executor import DuckDbQueryExecutor
from app.adapters.query.result_cache import SingleFlightCache
from app.adapters.query.series_shape import shaped
from app.adapters.query.snapshot_engine import looked_up, read_tables, record_counts, table_schemas
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.query import CompiledQuery, QueryResult, RecordCounts
from app.application.services.profiling import LISTED_VALUE_CHARS, LISTED_VALUES, column_facts, copied_rows
from app.domain.errors import LiveSourceError, QueryValidationError
from app.domain.limits import DEFAULT_DATA_LIMITS, DEFAULT_GLOBAL_LIMITS, DataLimits
from app.domain.live import LiveTable, live_table
from app.domain.query_ir import QueryIR, ReconciliationLookupQueryIR
from app.domain.query_parts import Lookup
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE

FACTS_CACHE: SingleFlightCache[Any] = SingleFlightCache()
ROW_MARK = "__row"
T = TypeVar("T")

STATISTICS_SQL = sql.SQL(
    "SELECT attname, null_frac, n_distinct, most_common_vals::text::text[] FROM pg_catalog.pg_stats WHERE schemaname = {} AND tablename = {}"
)


class LiveConnections(Protocol):
    def open(self, snapshot: dict[str, Any], timeout_seconds: int) -> Any: ...


class _Doors:
    def __init__(self, at_once: int) -> None:
        self._lock = threading.Lock()
        self._doors: dict[str, threading.BoundedSemaphore] = defaultdict(lambda: threading.BoundedSemaphore(at_once))

    def of(self, source_id: str) -> threading.BoundedSemaphore:
        with self._lock:
            return self._doors[source_id]


def _table(snapshot: dict[str, Any], name: str) -> LiveTable:
    table = live_table(snapshot, name)
    if table is None:
        raise QueryValidationError(f"Unknown table: {name!r}")
    return table


def _named_columns(compiled: CompiledQuery) -> frozenset[str]:
    parsed = sqlglot.parse_one(compiled.sql, read="duckdb")
    return frozenset(column.name for column in parsed.find_all(exp.Column))


def _wanted(ir: QueryIR, table: LiveTable, named: frozenset[str]) -> tuple[str, ...]:
    fact = isinstance(ir, ReconciliationLookupQueryIR) or table.name == ir.table_id
    if not fact or getattr(ir, "distinct_rows", False):
        return tuple(column.name for column in table.columns)
    return tuple(column.name for column in table.columns if column.name in named)


def _select(table: LiveTable, columns: tuple[str, ...], version: int, where: sql.Composable, tail: sql.Composable) -> tuple[sql.Composable, pa.Schema]:
    if not columns:
        picked: sql.Composable = sql.SQL("1::bigint AS {}").format(sql.Identifier(ROW_MARK))
        schema = pa.schema([pa.field(ROW_MARK, pa.int64())])
    else:
        picked = sql.SQL(", ").join(sql.SQL("{} AS {}").format(ColumnSql(table.column(c), version).sent(), sql.Identifier(c)) for c in columns)
        schema = pa.schema([pa.field(c, stored_arrow_type(table.column(c).arrow_type)) for c in columns])
    return sql.SQL("SELECT {} FROM {}{}{}").format(picked, sql.Identifier(table.schema, table.relation), where, tail), schema


def _statistics_facts(table: LiveTable, rows: list[tuple[Any, ...]]) -> dict[str, str]:
    known = {column.source_name: column for column in table.columns}
    found: dict[str, str] = {}
    for name, empty_share, distinct, common in rows:
        column = known.get(name)
        if column is None:
            continue
        kind = stored_arrow_type(column.arrow_type)
        facts: list[str] = []
        values = [str(value) for value in common or ()]
        listed = 0 < distinct <= LISTED_VALUES and len(values) == distinct and all(len(value) <= LISTED_VALUE_CHARS for value in values)
        if pa.types.is_string(kind) and listed:
            facts.append(f"one of {', '.join(json.dumps(value, ensure_ascii=False) for value in sorted(values))}")
        elif (pa.types.is_string(kind) or pa.types.is_integer(kind)) and distinct:
            facts.append("different in every row" if distinct == -1 else f"about {round(distinct if distinct > 0 else -distinct * table.row_count):,} different values")
        if empty_share:
            facts.append(f"empty in about {empty_share:.0%} of rows")
        if facts:
            found[column.name] = ", ".join(facts)
    return found


class LiveQueryEngine:
    def __init__(
        self,
        connections: LiveConnections,
        executor: DuckDbQueryExecutor | None = None,
        limits: DataLimits = DEFAULT_DATA_LIMITS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._connections = connections
        self._compiler = SqlGlotQueryCompiler()
        self._executor = executor or DuckDbQueryExecutor()
        self._limits = limits
        self._doors = _Doors(limits.live_connections_per_source)
        self._clock = clock

    @contextmanager
    def _session(self, snapshot: dict[str, Any], business_timezone: str) -> Iterator[LiveSession]:
        seconds = self._limits.live_read_timeout_seconds
        door = self._doors.of(str(snapshot["source_id"]))
        if not door.acquire(timeout=seconds):
            raise LiveSourceError("Too many questions are reading this live database at once.", remediation="Try again in a moment.")
        try:
            with live_session(lambda: self._connections.open(snapshot, seconds), business_timezone, self._limits) as session:
                yield session
        finally:
            door.release()

    def _read(self, snapshot: dict[str, Any], business_timezone: str, work: Callable[[LiveSession], T]) -> T:
        try:
            with self._session(snapshot, business_timezone) as session:
                return work(session)
        except LiveSourceError as exc:
            if not exc.retryable:
                raise
        time.sleep(RECONNECT_WAIT_SECONDS)
        with self._session(snapshot, business_timezone) as session:
            return work(session)

    def _cached(self, snapshot: dict[str, Any], key: tuple[Hashable, ...], compute: Callable[[], T]) -> T:
        window = int(self._clock() // self._limits.live_facts_seconds)
        found: T = FACTS_CACHE.get_or_compute((str(snapshot["snapshot_id"]), window, *key), compute)[0]
        return found

    def run(
        self,
        snapshot: dict[str, Any],
        ir: QueryIR,
        semantic_version_id: str,
        max_rows: int,
        *,
        timeout_seconds: int = DEFAULT_GLOBAL_LIMITS.query_timeout_seconds,
        business_timezone: str = DEFAULT_BUSINESS_TIMEZONE,
    ) -> tuple[QueryResult, str]:
        schemas = table_schemas(snapshot)
        if not schemas:
            raise QueryValidationError("This dataset has no tables to query")
        compiled = self._compiler.compile(ir, schemas, max_rows)
        started, read_at = time.monotonic(), datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            runnable, tables, statements = self._read(snapshot, business_timezone, lambda session: self._grouped_or_rows(session, snapshot, ir, compiled, max_rows))
        except NumberTooLargeError:
            runnable, tables, statements = self._read(snapshot, business_timezone, lambda session: self._rows(session, snapshot, ir, compiled))
        reading_ms = int((time.monotonic() - started) * 1000)
        result = self._executor.execute_tables(
            replace(runnable, query_ir_hash=compiled.query_ir_hash),
            tables,
            snapshot_id=str(snapshot["snapshot_id"]),
            semantic_version_id=semantic_version_id,
            timeout_seconds=timeout_seconds,
            business_timezone=business_timezone,
        )
        result = replace(shaped(result, ir), read_at=read_at, live_reads=tuple(statements))
        return replace(result, execution_ms=result.execution_ms + reading_ms), compiled.sql

    def _grouped_or_rows(
        self, session: LiveSession, snapshot: dict[str, Any], ir: QueryIR, compiled: CompiledQuery, max_rows: int
    ) -> tuple[CompiledQuery, dict[str, pa.Table], list[str]]:
        table = _table(snapshot, read_tables(ir)[0])
        read = reduced_read(ir, table, session.server_version, max_rows)
        if read is None:
            return self._rows(session, snapshot, ir, compiled)
        session.check(table, read.used)
        found = session.table(read.statement, read.schema, table.name)
        return self._compiler.compile(read.ir, {table.name: read.table_schema(table.name)}, max_rows), {table.name: found}, session.statements

    def _rows(
        self, session: LiveSession, snapshot: dict[str, Any], ir: QueryIR, compiled: CompiledQuery
    ) -> tuple[CompiledQuery, dict[str, pa.Table], list[str]]:
        named = _named_columns(compiled)
        filtered = self._compiler.reads_only_filtered_rows(ir, table_schemas(snapshot), compiled.sql)
        tables = {}
        for name in read_tables(ir):
            table = _table(snapshot, name)
            columns = _wanted(ir, table, named)
            session.check(table, columns)
            where: sql.Composable = sql.SQL("")
            if filtered and name == getattr(ir, "table_id", ""):
                where = self._filters(ir, table, session.server_version)
            statement, schema = _select(table, columns, session.server_version, where, sql.SQL(""))
            tables[name] = session.table(statement, schema, name)
        return compiled, tables, session.statements

    @staticmethod
    def _filters(ir: QueryIR, table: LiveTable, version: int) -> sql.Composable:
        known = {column.name for column in table.columns}
        return pushed_filters(ir.filters, lambda name: ColumnSql(table.column(name), version) if name in known else None).where()

    def _whole(self, snapshot: dict[str, Any], name: str, columns: tuple[str, ...] | None = None, limit: int | None = None) -> pa.Table:
        table = _table(snapshot, name)
        chosen = tuple(column.name for column in table.columns) if columns is None else columns
        tail = sql.SQL(" LIMIT {}").format(sql.Literal(limit)) if limit is not None else sql.SQL("")

        def work(session: LiveSession) -> pa.Table:
            session.check(table, chosen)
            statement, schema = _select(table, chosen, session.server_version, sql.SQL(""), tail)
            return session.table(statement, schema, name)

        return self._read(snapshot, DEFAULT_BUSINESS_TIMEZONE, work)

    def sample(self, snapshot: dict[str, Any], table_name: str) -> tuple[pa.Table, bool]:
        most = self._limits.live_sample_rows
        found = self._whole(snapshot, table_name, limit=most + 1)
        return found.slice(0, most), found.num_rows > most

    def preview(self, snapshot: dict[str, Any], table_name: str, limit: int) -> dict[str, Any]:
        found = self._whole(snapshot, table_name, limit=limit)
        return {"columns": found.column_names, "rows": found.to_pylist(), "row_count": found.num_rows}

    def _is_large(self, table: LiveTable) -> bool:
        return table.row_count > self._limits.live_sample_rows

    def column_facts(self, snapshot: dict[str, Any], table_name: str) -> dict[str, str]:
        return self._cached(snapshot, ("facts", table_name), lambda: self._column_facts(snapshot, _table(snapshot, table_name)))

    def _column_facts(self, snapshot: dict[str, Any], table: LiveTable) -> dict[str, str]:
        if not self._is_large(table):
            found, cut = self.sample(snapshot, table.name)
            if not cut:
                return column_facts(found)
        return self._read(snapshot, DEFAULT_BUSINESS_TIMEZONE, lambda session: self._large_facts(session, table))

    @staticmethod
    def _large_facts(session: LiveSession, table: LiveTable) -> dict[str, str]:
        facts = _statistics_facts(table, session.rows(STATISTICS_SQL.format(sql.Literal(table.schema), sql.Literal(table.relation))))
        dates = [column for column in table.columns if ColumnSql(column, session.server_version).kind == "date"]
        if dates:
            edges = [
                sql.SQL("{}({})").format(sql.SQL(edge), ColumnSql(column, session.server_version).raw) for column in dates for edge in ("MIN", "MAX")
            ]
            (row,) = session.rows(
                sql.SQL("SELECT {}").format(
                    sql.SQL(", ").join(sql.SQL("(SELECT {}::date::text FROM {})").format(edge, sql.Identifier(table.schema, table.relation)) for edge in edges)
                )
            )
            for at, column in enumerate(dates):
                first, last = row[2 * at], row[2 * at + 1]
                if first and last:
                    span = f"{first} to {last}" if first != last else f"always {first}"
                    facts[column.name] = ", ".join(part for part in (span, facts.get(column.name, "")) if part)
        return facts

    def copied_rows(self, snapshot: dict[str, Any], table_name: str) -> int:
        table = _table(snapshot, table_name)
        if table.has_key or self._is_large(table):
            return 0
        return self._cached(snapshot, ("copied_rows", table_name), lambda: self._copied_rows(snapshot, table_name))

    def _copied_rows(self, snapshot: dict[str, Any], table_name: str) -> int:
        found, cut = self.sample(snapshot, table_name)
        return 0 if cut else copied_rows(found)

    def record_counts(
        self, snapshot: dict[str, Any], table_name: str, columns: tuple[str, ...], lookups: tuple[Lookup, ...] = ()
    ) -> RecordCounts:
        table = _table(snapshot, table_name)
        own = {column.name for column in table.columns}
        beside = {f"{lookup.table_id}.{column.name}" for lookup in lookups for column in _table(snapshot, lookup.table_id).columns}
        picked = tuple(sorted(set(columns)))
        unknown = [name for name in picked if name not in own | beside]
        if not picked or unknown:
            raise QueryValidationError(f"Unknown column(s) on table {table_name!r}: {unknown!r}")
        key = ("record_counts", table_name, picked, lookups)
        if own.issuperset(picked):
            return self._cached(snapshot, key, lambda: self._read(snapshot, DEFAULT_BUSINESS_TIMEZONE, lambda session: self._counts(session, table, picked)))
        return self._cached(snapshot, key, lambda: self._counts_beside(snapshot, table_name, picked, lookups))

    @staticmethod
    def _counts(session: LiveSession, table: LiveTable, columns: tuple[str, ...]) -> RecordCounts:
        session.check(table, columns)
        values = [ColumnSql(table.column(name), session.server_version).value() for name in columns]
        relation = sql.Identifier(table.schema, table.relation)
        ((rows, combinations, alone),) = session.rows(
            sql.SQL("SELECT COALESCE(SUM(n), 0)::bigint, COUNT(*), COUNT(*) FILTER (WHERE n = 1) FROM (SELECT COUNT(*) AS n FROM {} GROUP BY {}) AS combined").format(
                relation, sql.SQL(", ").join(values)
            )
        )
        (counted,) = session.rows(
            sql.SQL("SELECT {} FROM {}").format(
                sql.SQL(", ").join(sql.SQL("COUNT(DISTINCT {0}), COUNT({0})").format(value) for value in values), relation
            )
        )
        return RecordCounts(
            rows=rows,
            combinations=combinations,
            alone=alone,
            distinct={name: counted[2 * at] for at, name in enumerate(columns)},
            filled={name: counted[2 * at + 1] for at, name in enumerate(columns)},
        )

    def _counts_beside(self, snapshot: dict[str, Any], table_name: str, columns: tuple[str, ...], lookups: tuple[Lookup, ...]) -> RecordCounts:
        own = {column.name for column in _table(snapshot, table_name).columns}
        needed = tuple(dict.fromkeys([*(name for name in columns if name in own), *(lookup.on for lookup in lookups)]))

        def load(name: str) -> pa.Table:
            return self._whole(snapshot, name, needed if name == table_name else None)

        return record_counts(looked_up(load, table_name, columns, lookups), columns)

    def forget_snapshot(self, snapshot_id: str) -> int:
        return FACTS_CACHE.invalidate(lambda key: isinstance(key, tuple) and key[0] == snapshot_id)

