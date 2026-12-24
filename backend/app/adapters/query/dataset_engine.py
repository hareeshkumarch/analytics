from typing import Any

import pyarrow as pa

from app.adapters.live.engine import LiveQueryEngine
from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.application.ports.query import QueryResult, RecordCounts
from app.domain.limits import DEFAULT_GLOBAL_LIMITS
from app.domain.live import is_live
from app.domain.query_ir import QueryIR
from app.domain.query_parts import Lookup
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE


class DatasetQueryEngine:
    def __init__(self, imported: SnapshotQueryEngine, live: LiveQueryEngine) -> None:
        self._imported = imported
        self._live = live

    def _engine(self, snapshot: dict[str, Any]) -> SnapshotQueryEngine | LiveQueryEngine:
        return self._live if is_live(snapshot) else self._imported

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
        return self._engine(snapshot).run(
            snapshot, ir, semantic_version_id, max_rows, timeout_seconds=timeout_seconds, business_timezone=business_timezone
        )

    def sample(self, snapshot: dict[str, Any], table_name: str) -> tuple[pa.Table, bool]:
        return self._engine(snapshot).sample(snapshot, table_name)

    def preview(self, snapshot: dict[str, Any], table_name: str, limit: int) -> dict[str, Any]:
        return self._engine(snapshot).preview(snapshot, table_name, limit)

    def column_facts(self, snapshot: dict[str, Any], table_name: str) -> dict[str, str]:
        return self._engine(snapshot).column_facts(snapshot, table_name)

    def copied_rows(self, snapshot: dict[str, Any], table_name: str) -> int:
        return self._engine(snapshot).copied_rows(snapshot, table_name)

    def record_counts(
        self, snapshot: dict[str, Any], table_name: str, columns: tuple[str, ...], lookups: tuple[Lookup, ...] = ()
    ) -> RecordCounts:
        return self._engine(snapshot).record_counts(snapshot, table_name, columns, lookups)

    def forget_snapshot(self, snapshot_id: str) -> int:
        return self._imported.forget_snapshot(snapshot_id) + self._live.forget_snapshot(snapshot_id)
