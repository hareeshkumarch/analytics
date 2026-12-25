import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import replace
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.ipc as pa_ipc

from app.application.ports.query import QueryCompiler, QueryResult, RecordCounts
from app.application.ports.storage import ArtifactStore
from app.application.services.profiling import column_facts, copied_rows
from app.domain.errors import NotFoundError, QueryValidationError
from app.domain.models import ColumnSchema, TableSchema
from app.domain.limits import DEFAULT_GLOBAL_LIMITS
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE
from app.domain.query_ir import QueryIR, ReconciliationLookupQueryIR
from app.domain.query_parts import Lookup

from app.adapters.query.duckdb_executor import EXECUTOR_VERSION, DuckDbQueryExecutor
from app.adapters.query.result_cache import SingleFlightCache
from app.adapters.query.series_shape import shape_key, shaped

SHARED_RESULT_CACHE: SingleFlightCache[QueryResult] = SingleFlightCache()
SHARED_FACTS_CACHE: SingleFlightCache[dict[str, str]] = SingleFlightCache()
SHARED_COUNTS_CACHE: SingleFlightCache[RecordCounts] = SingleFlightCache()
SHARED_COPIES_CACHE: SingleFlightCache[int] = SingleFlightCache()


def record_counts(table: pa.Table, columns: tuple[str, ...]) -> RecordCounts:
    picked = table.select(list(columns))
    per_combination = picked.group_by(list(columns), use_threads=False).aggregate([([], "count_all")])["count_all"]
    return RecordCounts(
        rows=picked.num_rows,
        combinations=len(per_combination),
        alone=int(pc.sum(pc.equal(per_combination, 1)).as_py() or 0),
        distinct={c: int(pc.count_distinct(picked[c], mode="only_valid").as_py()) for c in columns},
        filled={c: picked.num_rows - picked[c].null_count for c in columns},
    )


def table_schemas(snapshot: dict[str, Any]) -> dict[str, TableSchema]:
    schemas: dict[str, TableSchema] = {}
    for detail in snapshot.get("table_details") or []:
        columns = tuple(
            ColumnSchema(
                name=str(c["name"]),
                arrow_type=str(c.get("type", "")),
                nullable=bool(c.get("nullable", True)),
                is_leading_zero_id=bool(c.get("leading_zero_id", False)),
                currency_code=c.get("currency"),
            )
            for c in detail.get("columns", [])
        )
        schemas[str(detail["name"])] = TableSchema(
            table_name=str(detail["name"]),
            columns=columns,
            row_count=int(detail.get("row_count", 0)),
            normalized_bytes=0,
        )
    return schemas


def read_tables(ir: QueryIR) -> tuple[str, ...]:
    if isinstance(ir, ReconciliationLookupQueryIR):
        return tuple(dict.fromkeys((ir.left_table_id, ir.right_table_id)))
    return tuple(dict.fromkeys((ir.table_id, *(lookup.table_id for lookup in getattr(ir, "lookups", ())))))


def looked_up(load: Callable[[str], pa.Table], table_name: str, columns: tuple[str, ...], lookups: tuple[Lookup, ...]) -> pa.Table:
    table = load(table_name)
    for lookup in lookups:
        wanted = [c.partition(".")[2] for c in columns if c.startswith(f"{lookup.table_id}.")]
        if not wanted:
            continue
        on = f"{lookup.table_id}.{lookup.key}"
        whole = load(lookup.table_id)
        dim = whole.group_by(whole.column_names, use_threads=False).aggregate([])
        dim = dim.select([lookup.key, *(c for c in dict.fromkeys(wanted) if c != lookup.key)])
        dim = dim.rename_columns([on, *(f"{lookup.table_id}.{c}" for c in dim.column_names[1:])])
        dim = dim.set_column(0, on, pc.cast(dim[on], table.schema.field(lookup.on).type))
        table = table.join(dim, keys=lookup.on, right_keys=on, join_type="left outer", coalesce_keys=False, use_threads=False)
    return table


class SnapshotQueryEngine:
    def __init__(
        self,
        artifacts: ArtifactStore,
        compiler: QueryCompiler,
        executor: DuckDbQueryExecutor | None = None,
        max_cached_snapshots: int = 4,
        result_cache: SingleFlightCache[QueryResult] | None = None,
    ) -> None:
        self._artifacts = artifacts
        self._compiler = compiler
        self._executor = executor or DuckDbQueryExecutor()
        self._results = SHARED_RESULT_CACHE if result_cache is None else result_cache
        self._cache: OrderedDict[str, dict[str, pa.Table]] = OrderedDict()
        self._max_cached = max_cached_snapshots
        self._lock = threading.Lock()

    def _load_tables(
        self, snapshot: dict[str, Any], requested_tables: tuple[str, ...] | None = None
    ) -> dict[str, pa.Table]:
        snapshot_id = str(snapshot["snapshot_id"])
        table_artifacts: dict[str, str] = snapshot.get("table_artifacts") or {}
        if not table_artifacts:
            raise NotFoundError(
                "This snapshot has no queryable tables",
                remediation="Re-extract the dataset so its tables are published for querying.",
            )
        names = tuple(table_artifacts) if requested_tables is None else requested_tables
        unknown = [name for name in names if name not in table_artifacts]
        if unknown:
            raise QueryValidationError(f"Unknown table(s): {unknown!r}")

        with self._lock:
            tables = self._cache.setdefault(snapshot_id, {})
            missing = [name for name in names if name not in tables]
            self._cache.move_to_end(snapshot_id)

        loaded: dict[str, pa.Table] = {}
        for name in missing:
            raw = self._artifacts.read_bytes(table_artifacts[name])
            loaded[name] = pa_ipc.open_stream(pa.BufferReader(raw)).read_all()

        with self._lock:
            tables = self._cache.setdefault(snapshot_id, {})
            tables.update(loaded)
            while len(self._cache) > self._max_cached:
                self._cache.popitem(last=False)
            return {name: tables[name] for name in names}

    def load_table(self, snapshot: dict[str, Any], table_name: str) -> pa.Table:
        schemas = table_schemas(snapshot)
        if table_name not in schemas:
            raise QueryValidationError(f"Unknown table: {table_name!r}")
        return self._load_tables(snapshot, (table_name,))[table_name]

    def sample(self, snapshot: dict[str, Any], table_name: str) -> tuple[pa.Table, bool]:
        return self.load_table(snapshot, table_name), bool(snapshot.get("is_sampled", False))

    def column_facts(self, snapshot: dict[str, Any], table_name: str) -> dict[str, str]:
        key = (str(snapshot["snapshot_id"]), table_name)
        return SHARED_FACTS_CACHE.get_or_compute(key, lambda: column_facts(self.load_table(snapshot, table_name)))[0]

    def copied_rows(self, snapshot: dict[str, Any], table_name: str) -> int:
        key = (str(snapshot["snapshot_id"]), "copied_rows", table_name)
        return SHARED_COPIES_CACHE.get_or_compute(key, lambda: copied_rows(self.load_table(snapshot, table_name)))[0]

    def record_counts(
        self, snapshot: dict[str, Any], table_name: str, columns: tuple[str, ...], lookups: tuple[Lookup, ...] = ()
    ) -> RecordCounts:
        schemas = table_schemas(snapshot)
        known = {c.name for c in schemas.get(table_name, TableSchema(table_name, (), 0, 0)).columns}
        known |= {f"{lookup.table_id}.{c.name}" for lookup in lookups for c in schemas.get(lookup.table_id, TableSchema("", (), 0, 0)).columns}
        unknown = [c for c in columns if c not in known]
        if not columns or unknown:
            raise QueryValidationError(f"Unknown column(s) on table {table_name!r}: {unknown!r}")
        key = (str(snapshot["snapshot_id"]), "record_counts", table_name, tuple(sorted(set(columns))), lookups)
        return SHARED_COUNTS_CACHE.get_or_compute(key, lambda: record_counts(looked_up(lambda name: self.load_table(snapshot, name), table_name, key[3], lookups), key[3]))[0]

    def preview(self, snapshot: dict[str, Any], table_name: str, limit: int) -> dict[str, Any]:
        schemas = table_schemas(snapshot)
        if table_name not in schemas:
            raise QueryValidationError(f"Unknown table: {table_name!r}")
        table_artifact = (snapshot.get("table_artifacts") or {}).get(table_name)
        if table_artifact is None:
            raise NotFoundError(
                "This snapshot has no queryable tables",
                remediation="Re-extract the dataset so its tables are published for querying.",
            )

        snapshot_id = str(snapshot["snapshot_id"])
        with self._lock:
            cached = self._cache.get(snapshot_id, {}).get(table_name)
            if snapshot_id in self._cache:
                self._cache.move_to_end(snapshot_id)

        if cached is not None:
            preview = cached.slice(0, limit)
            return {"columns": cached.column_names, "rows": preview.to_pylist(), "row_count": preview.num_rows}

        rows: list[dict[str, Any]] = []
        with self._artifacts.open_read_stream(table_artifact) as artifact_stream:
            reader = pa_ipc.open_stream(artifact_stream)
            columns = reader.schema.names
            for batch in reader:
                remaining = limit - len(rows)
                if remaining <= 0:
                    break
                rows.extend(batch.slice(0, remaining).to_pylist())
                if len(rows) >= limit:
                    break
        return {"columns": columns, "rows": rows, "row_count": len(rows)}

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
            raise QueryValidationError("This snapshot has no table schema to query")
        compiled = self._compiler.compile(ir, schemas, max_rows)
        snapshot_id = str(snapshot["snapshot_id"])
        key = (
            snapshot_id,
            semantic_version_id,
            snapshot.get("workspace_id"),
            snapshot.get("source_id"),
            snapshot.get("metric_fingerprint"),
            business_timezone,
            compiled.compiler_version,
            EXECUTOR_VERSION,
            compiled.sql,
            tuple(repr(p) for p in compiled.parameters),
            shape_key(ir),
        )

        def execute() -> QueryResult:
            return shaped(
                self._executor.execute_tables(
                    compiled,
                    self._load_tables(snapshot, read_tables(ir)),
                    snapshot_id=snapshot_id,
                    semantic_version_id=semantic_version_id,
                    timeout_seconds=timeout_seconds,
                    business_timezone=business_timezone,
                ),
                ir,
            )

        result, hit = self._results.get_or_compute(key, execute)
        if hit:
            result = replace(result, query_ir_hash=compiled.query_ir_hash, execution_ms=0, cache_hit=True)
        return result, compiled.sql

    def forget_snapshot(self, snapshot_id: str) -> int:
        with self._lock:
            self._cache.pop(snapshot_id, None)

        def belongs(key: Hashable) -> bool:
            return isinstance(key, tuple) and key[0] == snapshot_id

        SHARED_FACTS_CACHE.invalidate(belongs)
        SHARED_COUNTS_CACHE.invalidate(belongs)
        SHARED_COPIES_CACHE.invalidate(belongs)
        return self._results.invalidate(belongs)
