"""Live Postgres queries: compiler dialect, executor, engine routing, API.

The executor and API tests use fakes for the database connection, so they
run with no Postgres server. A real-server check is the manual verification
step for this feature (see the completion report): the same compiled SQL
runs verbatim against a local Postgres.
"""

import json
import os
import tempfile
import unittest
from typing import Self
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.adapters.persistence.crypto import CredentialCipher
from app.adapters.persistence.database import create_db_engine, create_session_factory
from app.adapters.persistence.pg_repositories import PgLiveSourceRepository
from app.adapters.query.live_engine import LivePostgresQueryEngine
from app.adapters.query.postgres_executor import PostgresLiveQueryExecutor
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler, validate_sql_ast
from app.api.main import create_app
from app.application.ports.connectors import ProbeResult
from app.bootstrap.container import build_container
from app.domain.errors import ConnectorError, DomainError, QueryValidationError, SecurityPolicyError
from app.domain.models import ColumnSchema, ConnectorFamily, ExtractionCapabilities, TableSchema
from app.domain.query_ir import (
    AggregateFunction,
    AggregateMetricSpec,
    AggregateQueryIR,
    ComparePeriodsQueryIR,
    DetailQueryIR,
    DistributionQueryIR,
    OutliersQueryIR,
    PercentilesQueryIR,
    ReconciliationLookupQueryIR,
    TrendQueryIR,
)


def _pg_schemas() -> dict[str, TableSchema]:
    def ts(name: str, cols: list[tuple[str, str]]) -> TableSchema:
        return TableSchema(
            table_name=name,
            columns=tuple(ColumnSchema(name=n, arrow_type=t) for n, t in cols),
            row_count=0,
            normalized_bytes=0,
        )

    return {
        "public.orders": ts(
            "public.orders",
            [
                ("id", "integer"),
                ("amount", "numeric"),
                ("region", "character varying"),
                ("created_at", "timestamp without time zone"),
                ("note", "text"),
            ],
        ),
        "public.refunds": ts(
            "public.refunds",
            [("order_id", "integer"), ("amount", "numeric")],
        ),
    }


def _all_irs() -> list:
    return [
        AggregateQueryIR(
            table_id="public.orders",
            metrics=(AggregateMetricSpec("total", AggregateFunction.SUM, "amount"),),
            group_by=("region",),
        ),
        DetailQueryIR(table_id="public.orders", select_fields=("id", "amount")),
        ComparePeriodsQueryIR(
            table_id="public.orders",
            date_field="created_at",
            metric=AggregateMetricSpec("total", AggregateFunction.SUM, "amount"),
            current_start="2026-01-01",
            current_end="2026-01-31",
            previous_start="2025-12-01",
            previous_end="2025-12-31",
        ),
        DistributionQueryIR(table_id="public.orders", field_id="amount"),
        PercentilesQueryIR(table_id="public.orders", field_id="amount"),
        OutliersQueryIR(table_id="public.orders", field_id="amount"),
        TrendQueryIR(
            table_id="public.orders",
            date_field="created_at",
            metric=AggregateMetricSpec("total", AggregateFunction.SUM, "amount"),
        ),
        ReconciliationLookupQueryIR(
            left_table_id="public.orders",
            right_table_id="public.refunds",
            left_key="id",
            right_key="order_id",
            left_amount_field="amount",
            right_amount_field="amount",
        ),
    ]


class TestPostgresCompiler(unittest.TestCase):
    def test_all_operations_compile_for_postgres(self) -> None:
        compiler = SqlGlotQueryCompiler()
        for ir in _all_irs():
            q = compiler.compile(ir, _pg_schemas(), 100, dialect="postgres")
            self.assertEqual(q.dialect, "postgres")
            self.assertIn('"public"."orders"', q.sql)
            self.assertNotIn("TRY_CAST", q.sql)
            self.assertNotIn("QUANTILE_CONT", q.sql)
            self.assertNotIn("ANY_VALUE", q.sql)
            self.assertNotIn("?", q.sql)
            # The postgres AST validator must accept every generated query.
            validate_sql_ast(q.sql, dialect="postgres")

    def test_postgres_uses_percentile_cont_and_double_precision(self) -> None:
        compiler = SqlGlotQueryCompiler()
        q = compiler.compile(PercentilesQueryIR(table_id="public.orders", field_id="amount"), _pg_schemas(), 100, dialect="postgres")
        self.assertIn("PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY CAST(\"amount\" AS DOUBLE PRECISION))", q.sql)
        q = compiler.compile(DistributionQueryIR(table_id="public.orders", field_id="amount"), _pg_schemas(), 100, dialect="postgres")
        self.assertIn("CAST(\"amount\" AS DOUBLE PRECISION)", q.sql)

    def test_postgres_uses_positional_placeholders_for_filters_and_periods(self) -> None:
        compiler = SqlGlotQueryCompiler()
        from app.domain.query_ir import FilterOperator, FilterPredicate

        ir = DetailQueryIR(
            table_id="public.orders",
            select_fields=("id",),
            filters=(FilterPredicate(field_id="region", op=FilterOperator.EQ, value="IN"),),
        )
        q = compiler.compile(ir, _pg_schemas(), 100, dialect="postgres")
        self.assertIn('"region" = %s', q.sql)
        self.assertEqual(q.parameters, ("IN",))

    def test_duckdb_output_is_unchanged(self) -> None:
        compiler = SqlGlotQueryCompiler()
        ir = AggregateQueryIR(
            table_id="public.orders",
            metrics=(AggregateMetricSpec("total", AggregateFunction.SUM, "amount"),),
            group_by=("region",),
        )
        q = compiler.compile(ir, _pg_schemas(), 100)
        self.assertEqual(q.dialect, "duckdb")
        self.assertIn('"public.orders"', q.sql)
        self.assertNotIn("%s", q.sql)

    def test_postgres_types_count_as_numeric_and_temporal(self) -> None:
        compiler = SqlGlotQueryCompiler()
        # SUM over a Postgres "numeric" column and a trend over a Postgres
        # "timestamp without time zone" column must both be accepted.
        q = compiler.compile(
            TrendQueryIR(
                table_id="public.orders",
                date_field="created_at",
                metric=AggregateMetricSpec("total", AggregateFunction.SUM, "amount"),
            ),
            _pg_schemas(),
            100,
            dialect="postgres",
        )
        self.assertIn("DATE_TRUNC('month'", q.sql)
        with self.assertRaises(QueryValidationError):
            compiler.compile(
                AggregateQueryIR(
                    table_id="public.orders",
                    metrics=(AggregateMetricSpec("total", AggregateFunction.SUM, "region"),),
                ),
                _pg_schemas(),
                100,
                dialect="postgres",
            )

    def test_unknown_dialect_rejected(self) -> None:
        with self.assertRaises(QueryValidationError):
            SqlGlotQueryCompiler().compile(_all_irs()[0], _pg_schemas(), 100, dialect="mysql")

    def test_forbidden_sql_rejected_in_postgres_ast(self) -> None:
        with self.assertRaises(SecurityPolicyError):
            validate_sql_ast("SELECT * FROM public.orders; DROP TABLE public.orders", dialect="postgres")
        with self.assertRaises(SecurityPolicyError):
            validate_sql_ast("DELETE FROM public.orders WHERE id = $1", dialect="postgres")


class _FakeCursor:
    def __init__(self, rows: list[tuple], columns: list[str], log: list[str]) -> None:
        self._rows = rows
        self._columns = columns
        self._log = log
        self.description = [(c,) for c in columns]
        self.executed: list[tuple[str, list]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: list | None = None) -> None:
        self.executed.append((sql, list(params or [])))
        self._log.append(sql)

    def fetchmany(self, n: int) -> list[tuple]:
        return list(self._rows[:n])


class _FakeConnection:
    def __init__(self, rows: list[tuple], columns: list[str]) -> None:
        self.rows = rows
        self.columns = columns
        self.log: list[str] = []
        self.read_only: bool | None = None
        self.closed = False
        self.committed = False
        self.cursor_obj = _FakeCursor(rows, columns, self.log)

    def cursor(self) -> _FakeCursor:
        return self.cursor_obj

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class TestPostgresLiveExecutor(unittest.TestCase):
    def _executor(self, rows: list[tuple]) -> tuple[PostgresLiveQueryExecutor, _FakeConnection]:
        conn = _FakeConnection(rows, ["region", "total"])
        return PostgresLiveQueryExecutor(connect=lambda _cfg, _creds: conn, max_rows=10), conn

    def test_runs_read_only_with_timeout_and_caps_rows(self) -> None:
        executor, conn = self._executor([("IN", 100), ("US", 200), ("EU", 300)])
        compiled = SqlGlotQueryCompiler().compile(_all_irs()[0], _pg_schemas(), 2, dialect="postgres")
        result = executor.execute(compiled, {"host": "db.example.com"}, {"username": "u"}, "snap_1", "sem_1", timeout_seconds=15)
        self.assertTrue(conn.read_only)
        self.assertIn("SET LOCAL statement_timeout = 15000", conn.log[0])
        self.assertEqual(result.source, "live_postgres")
        self.assertEqual(result.row_count, 2)
        self.assertTrue(result.truncated)
        self.assertEqual(result.columns, ("region", "total"))
        self.assertTrue(conn.closed)
        query_sql = conn.cursor_obj.executed[-1][0]
        self.assertIn('"public"."orders"', query_sql)

    def test_rejects_non_postgres_compiled_queries(self) -> None:
        executor, _ = self._executor([])
        compiled = SqlGlotQueryCompiler().compile(_all_irs()[0], _pg_schemas(), 10)
        with self.assertRaises(QueryValidationError):
            executor.execute(compiled, {}, {}, "snap_1", "sem_1")


class _StubSnapshotEngine:
    def __init__(self) -> None:
        self.calls = 0

    def run(self, snapshot, ir, semantic_version_id, max_rows, **kwargs):
        self.calls += 1
        from app.application.ports.query import QueryResult

        return QueryResult(
            columns=("region",),
            rows=(("IN",),),
            row_count=1,
            truncated=False,
            query_ir_hash="x",
            result_hash="y",
            execution_ms=1,
            snapshot_id=str(snapshot.get("snapshot_id") or ""),
            semantic_version_id=semantic_version_id,
            source="snapshot",
        ), "SELECT 1"


def _live_snapshot(live: bool = True) -> dict:
    return {
        "snapshot_id": "snap_live",
        "workspace_id": "ws1",
        "source_id": "src_pg",
        "source_family": "postgresql",
        "live_query": live,
        "table_details": [
            {
                "name": "public.orders",
                "row_count": 3,
                "columns": [
                    {"name": "id", "type": "integer"},
                    {"name": "amount", "type": "numeric"},
                    {"name": "region", "type": "character varying"},
                    {"name": "created_at", "type": "timestamp without time zone"},
                ],
            },
            {
                "name": "public.refunds",
                "row_count": 0,
                "columns": [{"name": "order_id", "type": "integer"}, {"name": "amount", "type": "numeric"}],
            },
        ],
    }


class TestLiveEngineRouting(unittest.TestCase):
    def test_live_snapshot_uses_postgres_not_the_snapshot_engine(self) -> None:
        stub = _StubSnapshotEngine()
        seen: dict[str, object] = {}

        def fake_connect(config, creds):
            seen["config"] = config
            seen["creds"] = creds
            return _FakeConnection([("IN", 100)], ["region", "total"])

        engine = LivePostgresQueryEngine(
            stub,
            live_resolver=lambda snap: ({"host": "db.example.com", "database": "shop"}, {"username": "u", "password": "p"}),
            live_executor=PostgresLiveQueryExecutor(connect=fake_connect),
        )
        result, sql = engine.run(_live_snapshot(True), _all_irs()[0], "sem_1", 100)
        self.assertEqual(stub.calls, 0)
        self.assertEqual(result.source, "live_postgres")
        self.assertEqual(result.rows, (("IN", 100),))
        self.assertIn('"public"."orders"', sql)
        self.assertEqual(seen["config"], {"host": "db.example.com", "database": "shop"})

    def test_snapshot_without_live_flag_uses_snapshot_engine(self) -> None:
        stub = _StubSnapshotEngine()
        engine = LivePostgresQueryEngine(stub, live_resolver=lambda snap: ({"host": "x"}, {"username": "u"}))
        result, _ = engine.run(_live_snapshot(False), _all_irs()[0], "sem_1", 100)
        self.assertEqual(stub.calls, 1)
        self.assertEqual(result.source, "snapshot")

    def test_live_snapshot_with_no_stored_connection_fails_closed(self) -> None:
        stub = _StubSnapshotEngine()
        engine = LivePostgresQueryEngine(stub, live_resolver=lambda snap: None)
        with self.assertRaises(DomainError):
            engine.run(_live_snapshot(True), _all_irs()[0], "sem_1", 100)
        self.assertEqual(stub.calls, 0, "must not fall back to the stale snapshot")

    def test_live_snapshot_with_no_resolver_fails_closed(self) -> None:
        stub = _StubSnapshotEngine()
        engine = LivePostgresQueryEngine(stub, live_resolver=None)
        with self.assertRaises(DomainError):
            engine.run(_live_snapshot(True), _all_irs()[0], "sem_1", 100)
        self.assertEqual(stub.calls, 0)


class TestLiveApi(unittest.TestCase):
    def setUp(self) -> None:
        self.key = Fernet.generate_key().decode("utf-8")
        os.environ["APP_MASTER_KEY"] = self.key
        self.engine = create_db_engine("sqlite:///:memory:")
        self.sf = create_session_factory(self.engine)
        self._tds: list[str] = []
        self._probe_patch = patch(
            "app.adapters.connectors.postgres_connector.PostgresConnector.probe",
            return_value=ProbeResult(
                ok=True,
                family=ConnectorFamily.POSTGRESQL,
                message="Connected",
                capabilities=ExtractionCapabilities(transactional_snapshot=True, resumable_cursor=False, supports_incremental=False),
                details={"server_version": "PostgreSQL 16.0"},
            ),
        )
        self._probe_patch.start()

    def tearDown(self) -> None:
        import shutil

        self._probe_patch.stop()
        for td in self._tds:
            shutil.rmtree(td, ignore_errors=True)

    def _client_and_snapshot(self, family: str = "postgresql", snapshot_id: str = "snap_pg") -> tuple[TestClient, object, str]:
        td = tempfile.mkdtemp(prefix="stitch-live-test-")
        self._tds.append(td)
        container = build_container(artifact_root=td)
        app = create_app(container, session_factory=self.sf)
        client = TestClient(app)
        repo = app.state.repo_snapshots
        source_id = f"src_pg_{snapshot_id}"
        repo.reserve_snapshot_version("ws1", source_id, family, "public.orders", {"host": "db.example.com", "database": "shop", "schema": "public"})
        manifest = {
            "snapshot_id": snapshot_id,
            "workspace_id": "ws1",
            "source_id": source_id,
            "version": 1,
            "total_rows": 3,
            "total_normalized_bytes": 0,
            "is_sampled": False,
            "consistency_level": "repeatable_read",
            "sha256": "x" * 64,
            "created_at": "2026-12-06T00:00:00+00:00",
            "source_family": family,
            "display_name": "shop",
            "schema_fingerprint": "f" * 64,
            "artifact_id": f"art_{snapshot_id}",
            "table_artifacts": {},
            "tables": ["public.orders"],
            "table_details": [
                {
                    "name": "public.orders",
                    "row_count": 3,
                    "normalized_bytes": 0,
                    "columns": [
                        {"name": "id", "type": "integer"},
                        {"name": "amount", "type": "numeric"},
                        {"name": "region", "type": "character varying"},
                        {"name": "created_at", "type": "timestamp without time zone"},
                    ],
                }
            ],
            "reimport": {"connector_id": None, "values": {}, "selected_tables": ["public.orders"]},
            "diagnostics": {"warnings": [], "source_summary": {}},
        }
        repo.save_snapshot(
            workspace_id="ws1",
            source_id=source_id,
            snapshot_id=snapshot_id,
            version=1,
            schema_fingerprint="f" * 64,
            manifest_json=manifest,
            artifact_id=f"art_{snapshot_id}",
            sha256="x" * 64,
        )
        return client, app, snapshot_id

    def test_enable_status_disable_round_trip(self) -> None:
        client, app, snap_id = self._client_and_snapshot()
        base = f"/api/v1/workspaces/ws1/snapshots/{snap_id}/live"
        self.assertEqual(client.get(base).json(), {"snapshot_id": snap_id, "live": False})

        r = client.post(
            base,
            json={
                "config": {"host": "db.example.com", "database": "shop", "schema": "public"},
                "credentials": {"username": "reader", "password": "secret-pw"},
            },
        )
        self.assertEqual(r.status_code, 201, r.text)
        body = r.json()
        self.assertTrue(body["live"])
        self.assertEqual(body["host"], "db.example.com")
        self.assertEqual(body["database"], "shop")
        self.assertNotIn("secret-pw", r.text)
        self.assertNotIn("reader", r.text)

        stored = app.state.repo_live.get("ws1", app.state.repo_snapshots.get_snapshot(snap_id)["source_id"])
        self.assertIsNotNone(stored)
        decrypted = json.loads(CredentialCipher().decrypt(stored["encrypted_credentials"]))
        self.assertEqual(decrypted, {"username": "reader", "password": "secret-pw"})
        self.assertTrue(app.state.repo_snapshots.get_snapshot(snap_id)["live_query"])
        self.assertEqual(client.get(base).json()["live"], True)

        r = client.delete(base)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["live"])
        self.assertIsNone(app.state.repo_live.get("ws1", app.state.repo_snapshots.get_snapshot(snap_id)["source_id"]))
        self.assertFalse(app.state.repo_snapshots.get_snapshot(snap_id)["live_query"])

    def test_enable_rejects_non_postgres_snapshot(self) -> None:
        client, _app, snap_id = self._client_and_snapshot(family="uploaded_file", snapshot_id="snap_file")
        r = client.post(
            f"/api/v1/workspaces/ws1/snapshots/{snap_id}/live",
            json={"config": {"host": "db.example.com", "database": "shop"}, "credentials": {"username": "u", "password": "p"}},
        )
        self.assertEqual(r.status_code, 422, r.text)

    def test_enable_rejects_failed_probe(self) -> None:
        client, _app, snap_id = self._client_and_snapshot()
        with patch(
            "app.adapters.connectors.postgres_connector.PostgresConnector.probe",
            side_effect=ConnectorError("connection refused"),
        ):
            r = client.post(
                f"/api/v1/workspaces/ws1/snapshots/{snap_id}/live",
                json={"config": {"host": "db.example.com", "database": "shop"}, "credentials": {"username": "u", "password": "p"}},
            )
        self.assertEqual(r.status_code, 422, r.text)
        self.assertEqual(client.get(f"/api/v1/workspaces/ws1/snapshots/{snap_id}/live").json()["live"], False)

    def test_live_repo_round_trip(self) -> None:
        repo = PgLiveSourceRepository(self.sf)
        repo.enable("ws1", "src_x", "postgresql", {"host": "db.example.com", "database": "shop"}, "enc-creds", "snap_x")
        got = repo.get("ws1", "src_x")
        self.assertEqual(got["config"]["database"], "shop")
        self.assertEqual(got["encrypted_credentials"], "enc-creds")
        self.assertTrue(repo.disable("ws1", "src_x"))
        self.assertIsNone(repo.get("ws1", "src_x"))


class TestLiveEngineWithStoredSource(unittest.TestCase):
    def test_resolver_decrypts_stored_credentials(self) -> None:
        from app.adapters.query.live_engine import build_live_resolver

        key = Fernet.generate_key().decode("utf-8")
        os.environ["APP_MASTER_KEY"] = key
        engine = create_db_engine("sqlite:///:memory:")
        sf = create_session_factory(engine)
        repo = PgLiveSourceRepository(sf)
        encrypted = CredentialCipher().encrypt(json.dumps({"username": "reader", "password": "pw"}))
        repo.enable("ws1", "src_pg", "postgresql", {"host": "db.example.com", "database": "shop"}, encrypted, "snap_1")
        resolver = build_live_resolver(repo)
        self.assertEqual(
            resolver({"workspace_id": "ws1", "source_id": "src_pg"}),
            ({"host": "db.example.com", "database": "shop"}, {"username": "reader", "password": "pw"}),
        )
        self.assertIsNone(resolver({"workspace_id": "ws1", "source_id": "src_other"}))


if __name__ == "__main__":
    unittest.main()
