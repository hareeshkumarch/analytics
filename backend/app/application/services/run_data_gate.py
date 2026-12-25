from collections.abc import Callable
from threading import Event
from typing import Any, TypeVar

from app.application.ports.query import QueryResult, RecordCounts, SnapshotQueryPort
from app.application.services.metric_plan import MetricAccess, MetricScope, authorize_metric
from app.application.services.run_access import run_is_read_only
from app.application.services.run_datasets import RunDatasets
from app.domain.errors import DomainError, SecurityPolicyError
from app.domain.limits import DEFAULT_GLOBAL_LIMITS
from app.domain.query_hashes import query_hash, rows_hash
from app.domain.query_ir import QueryIR
from app.domain.query_parts import Lookup
from app.domain.roles import Role
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE

T = TypeVar("T")


class RunAccessDenied(SecurityPolicyError):
    pass


class RunDataGate:
    def __init__(
        self,
        engine: SnapshotQueryPort,
        *,
        workspace_id: str,
        state: dict[str, Any],
        snapshot: dict[str, Any] | None,
        semantics: dict[str, Any] | None,
        datasets: RunDatasets,
        current_role: Callable[[str, str], Role | None],
        scope: MetricScope,
        read_only: bool,
        business_timezone: str,
    ) -> None:
        self._engine = engine
        self._workspace_id = workspace_id
        self._state = state
        self._snapshot = snapshot
        self._semantics = semantics
        self._datasets = datasets
        self._current_role = current_role
        self._scope = scope
        self._read_only = read_only
        self._timezone = business_timezone
        self._denied = Event()
        self._snapshot_id = str((snapshot or {}).get("snapshot_id") or "")
        self._version_id = str((semantics or {}).get("semantic_version_id") or "")
        self.metric_plan = authorize_metric(state, snapshot, semantics, scope) if "metric" in state else None
        self._check_scope()

    def _reject(self) -> None:
        self._denied.set()
        raise RunAccessDenied("Access or data changed during this run. Start a new run.")

    def _check_scope(self) -> None:
        if self._snapshot is None:
            return
        if self.metric_plan:
            if self._scope(self.metric_plan.access) != self.metric_plan.restrictions:
                self._reject()
            return
        for table in self._snapshot.get("table_details") or ():
            access = MetricAccess(
                self._workspace_id, self._state.get("actor_id"), self._snapshot["source_id"], table["name"]
            )
            if self._scope(access):
                self._reject()

    def check_access(self) -> None:
        if self._denied.is_set():
            self._reject()
        try:
            read_only = run_is_read_only(self._state, self._workspace_id, self._current_role)
            if read_only and not self._read_only:
                self._reject()
            if self._snapshot is None:
                return
            current, definitions = self._datasets.load(
                self._workspace_id, self._snapshot_id, self._version_id, include_notes=False
            )
            bound = {k: v for k, v in self._snapshot.items() if k != "dataset_notes"}
            if current != bound or definitions != self._semantics:
                self._reject()
            self._check_scope()
        except DomainError as exc:
            self._denied.set()
            raise RunAccessDenied("The saved dataset or run permissions are no longer available.") from exc

    def _metadata(self, snapshot: dict[str, Any], read: Callable[[], T]) -> T:
        if snapshot is not self._snapshot or "metric" in self._state:
            self._reject()
        self.check_access()
        result = read()
        self.check_access()
        return result

    def column_facts(self, snapshot: dict[str, Any], table_name: str) -> dict[str, str]:
        return self._metadata(snapshot, lambda: self._engine.column_facts(snapshot, table_name))

    def copied_rows(self, snapshot: dict[str, Any], table_name: str) -> int:
        return self._metadata(snapshot, lambda: self._engine.copied_rows(snapshot, table_name))

    def record_counts(
        self, snapshot: dict[str, Any], table_name: str, columns: tuple[str, ...], lookups: tuple[Lookup, ...] = ()
    ) -> RecordCounts:
        return self._metadata(snapshot, lambda: self._engine.record_counts(snapshot, table_name, columns, lookups))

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
        if snapshot is not self._snapshot or semantic_version_id != self._version_id or business_timezone != self._timezone:
            self._reject()
        self.check_access()
        if plan := self.metric_plan:
            if ir != plan.resolved:
                self._reject()
            snapshot = {**snapshot, "metric_fingerprint": plan.fingerprint}
        result, sql = self._engine.run(
            snapshot, ir, semantic_version_id, max_rows,
            timeout_seconds=timeout_seconds, business_timezone=business_timezone,
        )
        self.check_access()
        if (
            result.snapshot_id != self._snapshot_id
            or result.semantic_version_id != self._version_id
            or result.query_ir_hash != query_hash(ir)
            or result.row_count != len(result.rows)
            or any(len(row) != len(result.columns) for row in result.rows)
            or result.result_hash != rows_hash(result.columns, result.rows)
        ):
            self._reject()
        return result, sql
