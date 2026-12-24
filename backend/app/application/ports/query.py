from dataclasses import dataclass, field
from typing import Any, Protocol

from app.domain.models import TableSchema
from app.domain.query_ir import QueryIR
from app.domain.query_parts import Lookup


@dataclass(frozen=True, slots=True)
class CompiledQuery:
    sql: str
    parameters: tuple[Any, ...]
    query_ir_hash: str
    compiler_version: str
    operation: str
    template_name: str
    row_limit: int


@dataclass(frozen=True, slots=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    row_count: int
    truncated: bool
    query_ir_hash: str
    result_hash: str
    execution_ms: int
    snapshot_id: str
    semantic_version_id: str
    artifact_id: str | None = None
    units: dict[str, str] = field(default_factory=dict)
    cache_hit: bool = False
    compiler_version: str = ""
    notes: tuple[str, ...] = ()
    read_at: str = ""
    live_reads: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RecordCounts:
    rows: int
    combinations: int
    alone: int
    distinct: dict[str, int]
    filled: dict[str, int]


class QueryCompiler(Protocol):
    def compile(
        self,
        ir: QueryIR,
        schemas: dict[str, TableSchema],
        max_rows: int,
    ) -> CompiledQuery: ...


class SnapshotQueryPort(Protocol):
    def run(
        self,
        snapshot: dict[str, Any],
        ir: QueryIR,
        semantic_version_id: str,
        max_rows: int,
        *,
        timeout_seconds: int = 15,
        business_timezone: str = "UTC",
    ) -> tuple[QueryResult, str]: ...

    def column_facts(self, snapshot: dict[str, Any], table_name: str) -> dict[str, str]: ...

    def copied_rows(self, snapshot: dict[str, Any], table_name: str) -> int: ...

    def record_counts(
        self, snapshot: dict[str, Any], table_name: str, columns: tuple[str, ...], lookups: tuple[Lookup, ...] = ()
    ) -> RecordCounts: ...
