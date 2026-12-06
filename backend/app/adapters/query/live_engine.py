"""Live Postgres queries inside the Ask flow.

``LivePostgresQueryEngine`` is a ``SnapshotQueryPort``: the orchestrator and
``run_query_ir`` call ``run(snapshot, ir, ...)`` exactly as before, and this
engine decides where the query runs:

- Snapshot without ``live_query`` set: the imported DuckDB snapshot, via
  ``SnapshotQueryEngine`` — behaviour unchanged, including the result cache.
- Snapshot with ``live_query`` set: the same ``QueryIR`` is compiled with
  ``dialect="postgres"`` and run against the live database through
  ``PostgresLiveQueryExecutor``. Live results are never cached: the data can
  change between runs, so a cached answer would be a wrong answer.

Failing closed is the point: when a snapshot says live but no live source
(or no decryptable credentials) resolves for it, the run errors instead of
silently answering from the stale snapshot. A stale snapshot answer to a
"what are sales right now?" question is worse than an error.
"""

import json
from collections.abc import Callable
from typing import Any

from app.adapters.persistence.crypto import CredentialCipher
from app.adapters.persistence.pg_repositories import PgLiveSourceRepository
from app.adapters.query.postgres_executor import PostgresLiveQueryExecutor
from app.adapters.query.snapshot_engine import SnapshotQueryEngine, table_schemas
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.query import QueryCompiler, QueryResult
from app.domain.errors import DomainError, QueryValidationError
from app.domain.limits import DEFAULT_GLOBAL_LIMITS
from app.domain.query_ir import QueryIR
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE

LiveResolver = Callable[[dict[str, Any]], tuple[dict[str, Any], dict[str, str]] | None]


def build_live_resolver(repo_live: Any) -> LiveResolver:
    """Resolve (config, credentials) for a live snapshot from its stored live source."""

    def resolve(snapshot: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]] | None:
        live = repo_live.get(str(snapshot.get("workspace_id") or ""), str(snapshot.get("source_id") or ""))
        if live is None:
            return None
        try:
            credentials = json.loads(CredentialCipher().decrypt(str(live["encrypted_credentials"])))
        except DomainError as exc:
            raise DomainError(
                "The stored live-database credentials could not be decrypted with the current APP_MASTER_KEY. "
                "Disable live queries for this snapshot and re-enable them, or rotate the key.",
                remediation="Re-enable live queries for this snapshot with the current key.",
            ) from exc
        if not isinstance(credentials, dict):
            raise DomainError("The stored live-database credentials are not a valid credential object.")
        return dict(live.get("config") or {}), {str(k): str(v) for k, v in credentials.items()}

    return resolve


def build_query_engine(artifacts: Any, repo_live: Any = None, session_factory: Any = None) -> "LivePostgresQueryEngine":
    """The query engine the API and the Celery worker both use.

    Pass the app's ``repo_live`` (API) or a ``session_factory`` (worker);
    with neither, live snapshots fail closed instead of silently using
    the snapshot.
    """
    snapshot_engine = SnapshotQueryEngine(artifacts, SqlGlotQueryCompiler())
    resolver: LiveResolver | None = None
    if repo_live is not None:
        resolver = build_live_resolver(repo_live)
    elif session_factory is not None:
        resolver = build_live_resolver(PgLiveSourceRepository(session_factory))
    return LivePostgresQueryEngine(snapshot_engine, resolver)


class LivePostgresQueryEngine:
    def __init__(
        self,
        snapshot_engine: SnapshotQueryEngine,
        live_resolver: LiveResolver | None,
        compiler: QueryCompiler | None = None,
        live_executor: PostgresLiveQueryExecutor | None = None,
    ) -> None:
        self._snapshot = snapshot_engine
        self._resolver = live_resolver
        self._compiler = compiler or SqlGlotQueryCompiler()
        self._live_executor = live_executor or PostgresLiveQueryExecutor()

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
        if not snapshot.get("live_query"):
            return self._snapshot.run(
                snapshot,
                ir,
                semantic_version_id,
                max_rows,
                timeout_seconds=timeout_seconds,
                business_timezone=business_timezone,
            )
        if self._resolver is None:
            raise DomainError(
                "This snapshot is marked for live Postgres queries, but no live source is configured "
                "on this server. Disable live queries for the snapshot to query its imported copy.",
                remediation="Disable live queries for this snapshot, or re-enable them to re-store the connection.",
            )
        live = self._resolver(snapshot)
        if live is None:
            raise DomainError(
                "This snapshot is marked for live Postgres queries, but its stored connection "
                "is missing. Disable live queries to query the imported copy, or re-enable them.",
                remediation="Re-enable live queries for this snapshot to re-store the connection.",
            )
        config, credentials = live
        schemas = table_schemas(snapshot)
        if not schemas:
            raise QueryValidationError("This snapshot has no table schema to query")
        compiled = self._compiler.compile(ir, schemas, max_rows, dialect="postgres")
        result = self._live_executor.execute(
            compiled,
            config,
            credentials,
            snapshot_id=str(snapshot["snapshot_id"]),
            semantic_version_id=semantic_version_id,
            timeout_seconds=timeout_seconds,
            business_timezone=business_timezone,
        )
        return result, compiled.sql

    # -- SnapshotEngine surface, delegated unchanged -------------------------
    # Profile, preview, and cache invalidation always read the imported
    # snapshot copy (the schema the semantics were approved against), even
    # when Ask itself runs live. A live snapshot still has its imported
    # tables; these calls must not hit the live database.

    def load_table(self, snapshot: dict[str, Any], table_name: str) -> Any:
        return self._snapshot.load_table(snapshot, table_name)

    def preview(self, snapshot: dict[str, Any], table_name: str, limit: int) -> dict[str, Any]:
        return self._snapshot.preview(snapshot, table_name, limit)

    def forget_snapshot(self, snapshot_id: str) -> int:
        return self._snapshot.forget_snapshot(snapshot_id)
