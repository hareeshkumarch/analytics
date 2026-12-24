import logging
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import psycopg
import pyarrow as pa
import pyarrow.csv as pa_csv
from psycopg import errors, sql

from app.adapters.live.columns import arrow_type
from app.domain.errors import DomainError, LiveSchemaChangedError, LiveSourceError, QueryTimeoutError, QueryValidationError
from app.domain.limits import DataLimits
from app.domain.live import LiveTable
from app.domain.timezone import normalize_timezone

logger = logging.getLogger(__name__)

READ_BLOCK_BYTES = 16 * 1024 * 1024
RECONNECT_WAIT_SECONDS = 0.5
CHECK_TABLES = "Open the dataset on the Data page and choose Check tables, then ask again."
RECONNECT = "Check that the database is running and that its login still works, then connect it again on the Data page if it moved."

COLUMNS_SQL = sql.SQL(
    """
    SELECT a.attname, NOT a.attnotnull, format_type(COALESCE(NULLIF(t.typbasetype, 0), a.atttypid), CASE WHEN t.typbasetype <> 0 THEN t.typtypmod ELSE a.atttypmod END)
    FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_type t ON t.oid = a.atttypid
    WHERE a.attrelid = pg_catalog.to_regclass({}) AND a.attnum > 0 AND NOT a.attisdropped
    ORDER BY a.attnum
    """
)


class TooManyRowsError(QueryValidationError):
    code = "live_read_too_large"


class NumberTooLargeError(Exception):
    pass


def too_many_rows(table: str, limits: DataLimits) -> TooManyRowsError:
    return TooManyRowsError(
        f"This analysis has to read the rows of {table} one by one, and there are more than the {limits.live_max_rows:,} rows or "
        f"{limits.live_max_bytes // 1024 // 1024} MB it may read at once. Filter to a shorter period or fewer groups, or use totals by group or period, which the database works out itself.",
        failed_fields=("filters",),
    )


def _domain_error(exc: psycopg.Error, seconds: int) -> Exception:
    if isinstance(exc, errors.QueryCanceled):
        return QueryTimeoutError(
            f"The live database didn't finish within {seconds} seconds.",
            remediation="Ask about a shorter period, or import a copy of this data.",
        )
    if isinstance(exc, errors.LockNotAvailable):
        return LiveSourceError("Another process has locked a table this question needs.", remediation="Try again in a moment.")
    if isinstance(exc, (errors.UndefinedTable, errors.UndefinedColumn, errors.UndefinedFunction)):
        return LiveSchemaChangedError("A table this question needs changed in the live database.", remediation=CHECK_TABLES)
    if isinstance(exc, errors.InsufficientPrivilege):
        return DomainError(
            "The database login may no longer read a table this question needs.",
            code="live_permission_denied",
            remediation="Give the login SELECT on the table again, or connect with another login.",
        )
    if isinstance(exc, errors.NumericValueOutOfRange):
        return NumberTooLargeError()
    if isinstance(exc, psycopg.OperationalError):
        return LiveSourceError("The live database can't be reached right now.", remediation=RECONNECT)
    return LiveSourceError("The live database refused this read; the details are in the server log.", retryable=False)


def _as_table(rows: list[bytes], schema: pa.Schema) -> pa.Table:
    if not rows:
        return schema.empty_table()
    zoned = {f.name for f in schema if pa.types.is_timestamp(f.type) and f.type.tz}
    arriving = {f.name: pa.timestamp("us") if f.name in zoned else f.type for f in schema}
    table = pa_csv.read_csv(
        pa.BufferReader(b"".join(rows)),
        read_options=pa_csv.ReadOptions(column_names=schema.names, block_size=max(READ_BLOCK_BYTES, 2 * max(map(len, rows)))),
        parse_options=pa_csv.ParseOptions(newlines_in_values=True, ignore_empty_lines=False),
        convert_options=pa_csv.ConvertOptions(
            column_types=arriving,
            null_values=[""],
            strings_can_be_null=True,
            quoted_strings_can_be_null=False,
            true_values=["t"],
            false_values=["f"],
        ),
    )
    columns = [table[f.name].cast(pa.timestamp("us", tz="UTC")) if f.name in zoned else table[f.name] for f in schema]
    return pa.table(columns, schema=schema)


@dataclass(frozen=True, slots=True)
class FoundColumn:
    name: str
    declared: str
    nullable: bool


@dataclass
class LiveSession:
    connection: Any
    limits: DataLimits
    stop_at: float
    statements: list[str] = field(default_factory=list)

    @property
    def server_version(self) -> int:
        return int(self.connection.info.server_version)

    def rows(self, statement: sql.Composable) -> list[tuple[Any, ...]]:
        with self.connection.cursor() as cur:
            cur.execute(statement)
            return list(cur.fetchall())

    def allow_seconds(self, seconds: int) -> None:
        self.connection.execute(sql.SQL("SET LOCAL statement_timeout = {}").format(sql.Literal(seconds * 1000)))

    def columns(self, schema: str, relation: str) -> tuple[FoundColumn, ...]:
        named = sql.Literal(sql.Identifier(schema, relation).as_string(self.connection))
        return tuple(FoundColumn(name, declared, nullable) for name, nullable, declared in self.rows(COLUMNS_SQL.format(named)))

    def check(self, table: LiveTable, used: Sequence[str]) -> None:
        now = {column.name: column.declared for column in self.columns(table.schema, table.relation)}
        if not now:
            raise LiveSchemaChangedError(f"Table {table.name} is no longer in the live database, or its login can't see it.", remediation=CHECK_TABLES)
        for name in dict.fromkeys(used):
            column = table.column(name)
            declared = now.get(column.source_name)
            if declared is None:
                raise LiveSchemaChangedError(f"Column {column.name} is no longer in {table.name}.", remediation=CHECK_TABLES)
            kind = arrow_type(declared)
            if kind is None or str(kind) != column.arrow_type:
                raise LiveSchemaChangedError(f"Column {column.name} in {table.name} now holds {declared} values; it held {column.source_type}.", remediation=CHECK_TABLES)

    def table(self, statement: sql.Composable, schema: pa.Schema, named: str) -> pa.Table:
        self.statements.append(statement.as_string(self.connection))
        capped = sql.SQL("COPY (SELECT * FROM ({}) AS live_read LIMIT {}) TO STDOUT (FORMAT csv)").format(statement, sql.Literal(self.limits.live_max_rows + 1))
        parts: list[bytes] = []
        size = 0
        with self.connection.cursor() as cur, cur.copy(capped) as copied:
            for part in copied:
                size += len(part)
                if size > self.limits.live_max_bytes:
                    self.connection.close()
                    raise too_many_rows(named, self.limits)
                if time.monotonic() > self.stop_at:
                    self.connection.close()
                    raise errors.QueryCanceled()
                parts.append(bytes(part))
        table = _as_table(parts, schema)
        if table.num_rows > self.limits.live_max_rows:
            raise too_many_rows(named, self.limits)
        return table


@contextmanager
def live_session(connect: Callable[[], Any], timezone: str, limits: DataLimits) -> Iterator[LiveSession]:
    seconds = limits.live_read_timeout_seconds
    try:
        connection = connect()
    except psycopg.Error as exc:
        logger.warning("Could not open a live connection: %s", exc.__class__.__name__, exc_info=True)
        raise _domain_error(exc, seconds) from exc
    try:
        connection.execute("SELECT set_config('TimeZone', %s, true)", (normalize_timezone(timezone),))
        yield LiveSession(connection, limits, time.monotonic() + seconds)
    except psycopg.Error as exc:
        logger.warning("A live read failed: %s", exc.__class__.__name__, exc_info=True)
        raise _domain_error(exc, seconds) from exc
    finally:
        connection.close()
