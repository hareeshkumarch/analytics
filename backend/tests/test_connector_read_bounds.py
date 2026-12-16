import dataclasses
import gzip
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.adapters.connectors.destination_policy import DestinationPolicy
from app.adapters.connectors.mysql_connector import MySqlConnector
from app.adapters.connectors.postgres_connector import PostgresConnector
from app.adapters.connectors.rest_connector import RestJsonConnector
from app.application.ports.clock import SystemClock
from app.application.ports.connectors import ExtractionRequest
from app.domain.errors import LimitExceededError
from app.domain.limits import DEFAULT_DATA_LIMITS

LOCAL_POLICY = DestinationPolicy(
    allowed_hosts=("localhost",),
    allowed_ports=(8080,),
    allow_private_local_for_tests=True,
    require_https=False,
)
REST_CONFIG = {"url": "http://localhost:8080/items", "collection_path": "$", "safe_get_documented": True}


def _request(tables: tuple[str, ...], **limits: Any) -> ExtractionRequest:
    return ExtractionRequest("ws1", "src1", "job1", tables, {}, dataclasses.replace(DEFAULT_DATA_LIMITS, **limits), 1)


def _rest(handler: Any) -> RestJsonConnector:
    return RestJsonConnector(SystemClock(), policy=LOCAL_POLICY, transport=httpx.MockTransport(handler))


class TestRestReadBounds(unittest.TestCase):
    def test_an_oversized_body_is_refused_while_it_streams(self) -> None:
        served: list[int] = []

        def body():
            yield b'[{"id": 1}'
            for i in range(100):
                served.append(i)
                yield b" " * 1_000
            yield b"]"

        with self.assertRaises(LimitExceededError):
            _rest(lambda req: httpx.Response(200, content=body())).extract(
                REST_CONFIG, {}, _request(("rest_records",), rest_max_decoded_bytes_per_response=5_000), lambda: False
            )
        self.assertLess(len(served), 10)

    def test_the_cap_counts_decompressed_bytes(self) -> None:
        packed = gzip.compress(b'[{"id": 1}' + b" " * 50_000 + b"]")
        response = httpx.Response(200, content=packed, headers={"content-encoding": "gzip"})
        with self.assertRaises(LimitExceededError):
            _rest(lambda req: response).extract(
                REST_CONFIG, {}, _request(("rest_records",), rest_max_decoded_bytes_per_response=5_000), lambda: False
            )

    def test_a_slow_drip_body_stops_at_the_import_deadline(self) -> None:
        now = [0.0]

        def body():
            yield b'[{"id": 1}'
            for _ in range(50):
                now[0] += 10
                yield b" "
            yield b"]"

        with (
            patch("app.adapters.connectors.rest_connector.time.monotonic", lambda: now[0]),
            self.assertRaises(LimitExceededError),
        ):
            _rest(lambda req: httpx.Response(200, content=body())).extract(
                REST_CONFIG, {}, _request(("rest_records",), ingestion_deadline_seconds=60), lambda: False
            )
        self.assertLess(now[0], 100)


class _RecordingCursor:
    def __init__(self, catalog: list[tuple[Any, ...]], rows: list[tuple[Any, ...]]) -> None:
        self.catalog = catalog
        self.rows = rows
        self.result: list[tuple[Any, ...]] = []
        self.selects: list[tuple[str, Any]] = []

    def __enter__(self) -> "_RecordingCursor":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        if "information_schema" in sql:
            self.result = self.catalog
        elif sql.lstrip().upper().startswith("SELECT"):
            self.selects.append((sql, params))
            self.result = self.rows[: params[0]] if params else self.rows
        else:
            self.result = []

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self.result)

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return list(self.result[:size])


class _RecordingConnection:
    def __init__(self, cursor: _RecordingCursor) -> None:
        self._cursor = cursor

    def __enter__(self) -> "_RecordingConnection":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def cursor(self) -> _RecordingCursor:
        return self._cursor

    def commit(self) -> None:
        return None

    def close(self) -> None:
        return None


class TestDatabaseReadBounds(unittest.TestCase):
    ROWS = [(1, "a"), (2, "b"), (3, "c"), (4, "d"), (5, "e")]

    def test_postgres_asks_the_server_for_at_most_one_row_over_the_cap(self) -> None:
        cursor = _RecordingCursor([("orders", "id"), ("orders", "name")], self.ROWS)
        with (
            patch.object(PostgresConnector, "_connect", return_value=_RecordingConnection(cursor)),
            self.assertRaises(LimitExceededError),
        ):
            PostgresConnector(SystemClock()).extract(
                {"schema": "public"}, {}, _request(("public.orders",), max_rows_per_dataset=3), lambda: False
            )
        [(sql, params)] = cursor.selects
        self.assertTrue(sql.rstrip().endswith("LIMIT %s"))
        self.assertEqual(params, (4,))

    def test_mysql_asks_the_server_for_at_most_one_row_over_the_cap(self) -> None:
        cursor = _RecordingCursor([], self.ROWS)
        catalogs = iter([[("orders", "InnoDB")], [("id",), ("name",)]])
        original_execute = cursor.execute

        def execute(sql: str, params: Any = None) -> None:
            if "information_schema" in sql:
                cursor.catalog = next(catalogs)
            original_execute(sql, params)

        cursor.execute = execute  # type: ignore[method-assign]
        with (
            patch.object(MySqlConnector, "_connect", return_value=_RecordingConnection(cursor)),
            self.assertRaises(LimitExceededError),
        ):
            MySqlConnector(SystemClock()).extract(
                {"database": "shop"}, {}, _request(("orders",), max_rows_per_dataset=3), lambda: False
            )
        [(sql, params)] = cursor.selects
        self.assertTrue(sql.rstrip().endswith("LIMIT %s"))
        self.assertEqual(params, (4,))

    def test_postgres_sessions_carry_a_statement_timeout(self) -> None:
        seen: dict[str, Any] = {}
        config = {"host": "localhost", "port": 5432, "database": "db"}
        with patch.dict(sys.modules, {"psycopg": SimpleNamespace(connect=lambda **kw: seen.update(kw))}):
            PostgresConnector(SystemClock())._connect(config, {"username": "u", "password": "p"})
        self.assertEqual(seen["options"], f"-c statement_timeout={DEFAULT_DATA_LIMITS.database_read_timeout_seconds * 1000}")


if __name__ == "__main__":
    unittest.main()
