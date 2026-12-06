"""Read-only execution of compiled queries against a live PostgreSQL database.

This is the live-query counterpart to ``DuckDbQueryExecutor``: the same
``QueryIR`` is compiled with ``dialect="postgres"`` and run against the
source database instead of an imported snapshot. The guarantees are the
same shape, deliberately:

- Only one compiled ``SELECT`` runs, with ``%s`` parameters bound by the
  driver. The model never supplies SQL text (see ``SqlGlotQueryCompiler``).
- The connection is read-only (``conn.read_only = True``) and the query
  runs inside a read-only transaction with a statement timeout, so a
  runaway query is killed by the server instead of hanging the worker.
- Rows are capped (``row_limit + 1`` fetched, ``truncated`` set when the
  extra row exists), exactly like the snapshot executor.
- Live results are never cached: the data can change between runs, so a
  cached answer would be a wrong answer. ``LivePostgresQueryEngine``
  does not use the shared result cache at all.

The connector's ``connect()`` pins the connection to the addresses the
destination policy validated, and TLS follows the same rules as snapshot
extraction (``tls_mode_for`` / ``ca_pem_from`` in ``PostgresConnector``).
"""

import hashlib
import json
import time
from collections.abc import Callable
from typing import Any

from app.adapters.connectors.postgres_connector import PostgresConnector
from app.application.ports.clock import SystemClock
from app.application.ports.query import CompiledQuery, QueryResult
from app.domain.errors import QueryTimeoutError, QueryValidationError
from app.domain.limits import DEFAULT_DATA_LIMITS
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE

EXECUTOR_VERSION = "postgres-live-1"
DEFAULT_TIMEOUT_SECONDS = 15


class PostgresLiveQueryExecutor:
    def __init__(
        self,
        connect: Callable[[dict[str, Any], dict[str, str]], Any] | None = None,
        max_rows: int | None = None,
    ) -> None:
        self._connect = connect or PostgresConnector(SystemClock()).connect
        self._max_rows = max_rows or DEFAULT_DATA_LIMITS.max_preview_rows

    def execute(
        self,
        compiled: CompiledQuery,
        config: dict[str, Any],
        credentials: dict[str, str],
        snapshot_id: str,
        semantic_version_id: str,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        business_timezone: str = DEFAULT_BUSINESS_TIMEZONE,
    ) -> QueryResult:
        if compiled.dialect != "postgres":
            raise QueryValidationError(
                f"Live Postgres execution needs a postgres-dialect query, got {compiled.dialect!r}",
                failed_fields=("dialect",),
            )
        if timeout_seconds < 1:
            raise QueryValidationError("Live query timeout must be at least 1 second", failed_fields=("timeout",))
        # The timezone only affects how DuckDB renders timestamps; Postgres
        # returns typed values, so it is accepted for interface parity and
        # otherwise unused here.
        _ = business_timezone
        start = time.monotonic()
        conn = self._connect(config, credentials)
        try:
            conn.read_only = True
            with conn.cursor() as cur:
                # SET LOCAL applies to the transaction this cursor opens, so
                # the timeout cannot leak into a later use of the connection
                # (and this connection is closed below in any case).
                cur.execute(f"SET LOCAL statement_timeout = {int(timeout_seconds * 1000)}")
                cur.execute("SET LOCAL lock_timeout = '5s'")
                cur.execute(compiled.sql, list(compiled.parameters))
                columns = tuple(desc[0] for desc in (cur.description or []))
                row_cap = min(self._max_rows, compiled.row_limit)
                fetched = cur.fetchmany(row_cap + 1)
            try:
                conn.commit()
            except Exception:  # noqa: BLE001
                # A read-only transaction has nothing to commit; a failed
                # commit after a successful read must not lose the rows.
                conn.rollback()
        finally:
            conn.close()

        elapsed_ms = int((time.monotonic() - start) * 1000)
        if elapsed_ms > timeout_seconds * 1000:
            raise QueryTimeoutError("Live query exceeded execution deadline")
        truncated = len(fetched) > row_cap
        rows = tuple(tuple(r) for r in fetched[:row_cap])
        result_hash = hashlib.sha256(
            json.dumps({"columns": columns, "rows": rows}, default=str).encode("utf-8")
        ).hexdigest()
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            query_ir_hash=compiled.query_ir_hash,
            result_hash=result_hash,
            execution_ms=elapsed_ms,
            snapshot_id=snapshot_id,
            semantic_version_id=semantic_version_id,
            source="live_postgres",
        )
