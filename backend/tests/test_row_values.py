import ipaddress
import os
import sqlite3
import tempfile
import unittest
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pyarrow as pa

from app.adapters.connectors.bigquery_connector import BigQueryConnector
from app.adapters.connectors.row_values import (
    MIXED_TYPES_NOTE,
    NOT_FINITE_NOTE,
    ZERO_DATE_NOTE,
    rows_to_table,
)
from app.adapters.connectors.sqlite_connector import UploadedSqliteConnector
from app.application.ports.clock import SystemClock
from app.application.ports.connectors import ExtractionRequest
from app.domain.limits import DEFAULT_DATA_LIMITS

PG_URL = os.environ.get("TEST_POSTGRES_URL", "")


def _read(batch) -> pa.Table:
    return pa.ipc.open_stream(batch.arrow_ipc_bytes).read_all()


class TestDatabaseValues(unittest.TestCase):
    def test_driver_types_pyarrow_cannot_infer_become_text_or_empty_with_a_note(self) -> None:
        key = uuid.UUID("12345678-1234-5678-1234-567812345678")
        rows = [
            (key, ipaddress.ip_address("10.0.0.1"), {"a": 1}, Decimal("1.50"), date(2026, 1, 2), 1),
            (None, ipaddress.ip_network("10.0.0.0/8"), [1, 2], Decimal("NaN"), "0000-00-00", "N/A"),
        ]
        table, schemas = rows_to_table(["id", "ip", "doc", "amount", "on", "mixed"], rows)
        notes = {s.name: s.note for s in schemas}
        self.assertEqual(table["id"].to_pylist(), [str(key), None])
        self.assertEqual(table["ip"].to_pylist(), ["10.0.0.1", "10.0.0.0/8"])
        self.assertEqual(table["doc"].to_pylist(), ['{"a":1}', "[1,2]"])
        self.assertEqual(table["amount"].to_pylist(), [Decimal("1.50"), None])
        self.assertEqual(notes["amount"], NOT_FINITE_NOTE)
        self.assertEqual(table["on"].to_pylist(), [date(2026, 1, 2), None])
        self.assertEqual(notes["on"], ZERO_DATE_NOTE)
        self.assertEqual(table["mixed"].to_pylist(), ["1", "N/A"])
        self.assertEqual(notes["mixed"], MIXED_TYPES_NOTE)
        self.assertEqual(notes["id"], None)

    def test_a_sqlite_column_with_text_in_an_integer_column_imports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "mixed.sqlite"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE orders (id INTEGER, amount INTEGER)")
            conn.executemany("INSERT INTO orders VALUES (?, ?)", [(1, 100), (2, "N/A"), (3, 250)])
            conn.commit()
            conn.close()
            request = ExtractionRequest("ws1", "src1", "job1", ("orders",), {}, DEFAULT_DATA_LIMITS, 1)
            batches, manifest = UploadedSqliteConnector(SystemClock()).extract({"file_path": str(db_path)}, {}, request, lambda: False)
            table = _read(next(iter(batches)))
            self.assertEqual(table["id"].to_pylist(), [1, 2, 3])
            self.assertEqual(table["amount"].to_pylist(), ["100", "N/A", "250"])
            columns = {c.name: c for c in manifest.tables[0].columns}
            self.assertEqual(columns["amount"].note, MIXED_TYPES_NOTE)

    def test_bigquery_json_values_are_stored_as_json_text(self) -> None:
        def field(name: str, kind: str, mode: str = "NULLABLE", fields: tuple = ()) -> SimpleNamespace:
            return SimpleNamespace(name=name, field_type=kind, mode=mode, fields=fields)

        schema = [
            field("id", "INTEGER"),
            field("doc", "JSON"),
            field("tags", "JSON", mode="REPEATED"),
            field("meta", "RECORD", fields=(field("extra", "JSON"),)),
        ]
        rows = [
            {"id": 1, "doc": {"a": [1, 2]}, "tags": [{"k": 1}, "x"], "meta": {"extra": 5}},
            {"id": 2, "doc": "plain", "tags": [], "meta": {"extra": None}},
        ]

        class Client:
            def get_table(self, name: str) -> SimpleNamespace:
                return SimpleNamespace(name=name, schema=schema)

            def list_rows(self, table: SimpleNamespace, **_: object) -> SimpleNamespace:
                return SimpleNamespace(pages=[rows])

        request = ExtractionRequest("ws1", "src1", "job1", ("d.t",), {}, DEFAULT_DATA_LIMITS, 1)
        with patch.object(BigQueryConnector, "_client", return_value=Client()):
            batches, _ = BigQueryConnector(SystemClock()).extract({"project_id": "p", "dataset_id": "d"}, {}, request, lambda: False)
        table = _read(next(iter(batches)))
        self.assertEqual(table["doc"].to_pylist(), ['{"a":[1,2]}', "plain"])
        self.assertEqual(table["tags"].to_pylist(), [['{"k":1}', "x"], []])
        self.assertEqual(table["meta"].to_pylist(), [{"extra": "5"}, {"extra": None}])

    @unittest.skipUnless(PG_URL, "set TEST_POSTGRES_URL to run against a real PostgreSQL")
    def test_values_psycopg_returns_for_postgres_types_build_a_table(self) -> None:
        import psycopg

        sql = """
            SELECT '12345678-1234-5678-1234-567812345678'::uuid, '10.0.0.1'::inet, '10.0.0.0/8'::cidr, j, n
            FROM (VALUES ('{"a": 1}'::jsonb, 'NaN'::numeric), ('[1, 2]'::jsonb, 1.5), ('3'::jsonb, 2), ('"x"'::jsonb, NULL)) t(j, n)
        """
        with psycopg.connect(PG_URL.replace("postgresql+psycopg://", "postgresql://")) as conn:
            rows = conn.execute(sql).fetchall()
        table, schemas = rows_to_table(["id", "ip", "net", "doc", "n"], rows)
        self.assertEqual(table["id"].to_pylist()[0], "12345678-1234-5678-1234-567812345678")
        self.assertEqual((table["ip"].to_pylist()[0], table["net"].to_pylist()[0]), ("10.0.0.1", "10.0.0.0/8"))
        self.assertEqual(table["doc"].to_pylist(), ['{"a":1}', "[1,2]", "3", "x"])
        self.assertEqual(table["n"].to_pylist(), [None, Decimal("1.5"), Decimal("2"), None])
        self.assertEqual({s.name: s.note for s in schemas}["n"], NOT_FINITE_NOTE)


if __name__ == "__main__":
    unittest.main()
