import io
import json
import socket
import sqlite3
import ssl
import struct
import sys
import tempfile
import tracemalloc
import zipfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import openpyxl
import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
import pymysql
from psycopg.conninfo import conninfo_to_dict
from pymysql.constants import CLIENT

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.adapters.connectors.destination_policy import DestinationPolicy, validate_http_url, validate_ip_address
from app.adapters.connectors.mysql_connector import MySqlConnector
from app.adapters.connectors.postgres_connector import PostgresConnector
from app.adapters.connectors.sqlite_connector import UploadedSqliteConnector
from app.adapters.parsers.csv_parser import CsvFileParser
from app.adapters.parsers.json_parser import JsonFileParser
from app.adapters.parsers.parquet_parser import ParquetFileParser
from app.adapters.parsers.xlsx_parser import MAX_MERGED_RANGES, XlsxFileParser
from app.adapters.storage.local_fs import LocalArtifactStore
from app.application.ports.clock import SystemClock
from app.application.ports.connectors import ExtractionRequest
from app.domain.errors import LimitExceededError, SecurityPolicyError, ValidationError
from app.domain.limits import DEFAULT_DATA_LIMITS


class _RebindingResolver:
    def __init__(self, first: tuple[str, ...], later: tuple[str, ...]) -> None:
        self._answers = (first, later)
        self.lookups: list[str] = []

    def __call__(self, host: str, port: Any, *args: Any, **kwargs: Any) -> list[tuple[Any, ...]]:
        answer = self._answers[min(len(self.lookups), 1)]
        self.lookups.append(host)
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", (ip, port, 0, 0))
            if ":" in ip
            else (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
            for ip in answer
        ]


def _mysql_greeting_offering_tls() -> bytes:
    capabilities = CLIENT.PROTOCOL_41 | CLIENT.SECURE_CONNECTION | CLIENT.SSL
    payload = (
        b"\x0a8.0.36\x00"
        + struct.pack("<I", 1)
        + b"salt-one\x00"
        + struct.pack("<HBHHB", capabilities, 45, 2, 0, 21)
        + bytes(10)
        + b"salt-two-xyz\x00"
    )
    return len(payload).to_bytes(3, "little") + b"\x00" + payload


class TestParsersAndConnectors(unittest.TestCase):
    def test_csv_preserves_leading_zero_ids(self) -> None:
        raw = b"order_id,amount\n00101,1000.00\n00102,2000.00\n"
        parsed = CsvFileParser().parse(raw, "orders", DEFAULT_DATA_LIMITS)
        self.assertEqual(len(parsed), 1)
        tbl = parsed[0].arrow_table
        self.assertEqual(tbl["order_id"].to_pylist(), ["00101", "00102"])
        self.assertTrue(parsed[0].columns[0].is_leading_zero_id)

    def test_xlsx_missing_formula_cache_is_none_not_zero(self) -> None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["item", "calc"])
        ws.append(["A", "=1+1"])
        buf = io.BytesIO()
        wb.save(buf)
        parsed = XlsxFileParser().parse(buf.getvalue(), "sheet1", DEFAULT_DATA_LIMITS)
        self.assertEqual(parsed[0].arrow_table["calc"].to_pylist(), [None])

    def test_xlsx_merged_cells_carry_their_value_into_every_row_they_cover(self) -> None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["region", "month", "sales"])
        ws.append(["North", "Jan", 10])
        ws.append([None, "Feb", 20])
        ws.append(["South", "Jan", 30])
        ws.append([None, None, 40])
        ws.merge_cells("A2:A3")
        ws.merge_cells("A4:A5")
        ws.merge_cells("B4:B5")
        buf = io.BytesIO()
        wb.save(buf)
        table = XlsxFileParser().parse(buf.getvalue(), "sheet1", DEFAULT_DATA_LIMITS)[0].arrow_table
        self.assertEqual(table["region"].to_pylist(), ["North", "North", "South", "South"])
        self.assertEqual(table["month"].to_pylist(), ["Jan", "Feb", "Jan", "Jan"])

    def test_xlsx_huge_or_many_merged_ranges_stay_small_in_memory(self) -> None:
        def workbook(*ranges: str) -> bytes:
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(["region", "sales"])
            ws.append(["North", 10])
            ws.append([None, 20])
            plain = io.BytesIO()
            wb.save(plain)
            merges = f'<mergeCells count="{len(ranges)}">{"".join(f"<mergeCell ref={chr(34)}{r}{chr(34)}/>" for r in ranges)}</mergeCells>'
            out = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(plain.getvalue())) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
                for item in source.infolist():
                    data = source.read(item.filename)
                    if item.filename == "xl/worksheets/sheet1.xml":
                        data = data.replace(b"</sheetData>", b"</sheetData>" + merges.encode())
                    target.writestr(item, data)
            return out.getvalue()

        tracemalloc.start()
        table = XlsxFileParser().parse(workbook("A2:A1048576", "C1:XFD1048576"), "sheet1", DEFAULT_DATA_LIMITS)[0].arrow_table
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertLess(peak, 20_000_000)
        self.assertEqual(table["region"].to_pylist(), ["North", "North"])
        many = [f"A{row}:B{row}" for row in range(10, 10 + MAX_MERGED_RANGES + 1)]
        with self.assertRaises(LimitExceededError):
            XlsxFileParser().parse(workbook(*many), "sheet1", DEFAULT_DATA_LIMITS)

    def test_json_nested_array_requires_explicit_mapping(self) -> None:
        raw = json.dumps([{"id": 1, "items": [{"sku": "X"}]}]).encode("utf-8")
        with self.assertRaises(ValidationError):
            JsonFileParser().parse(raw, "orders", DEFAULT_DATA_LIMITS)
        parsed = JsonFileParser().parse(
            raw, "orders", DEFAULT_DATA_LIMITS, options={"array_mappings": {"items": "child_table"}}
        )
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[1].table_name, "orders__items")

    def test_json_files_people_actually_have_import(self) -> None:
        def parse(raw: bytes, **options):
            table = JsonFileParser().parse(raw, "t", DEFAULT_DATA_LIMITS, options or None)[0]
            return {c.name: c for c in table.columns}, table.arrow_table.to_pylist()

        columns, rows = parse(b'{\n  "data": [\n    {"id": 1, "amount": 2.5},\n    {"id": 2, "amount": 3}\n  ]\n}', collection_path="data")
        self.assertEqual(rows, [{"id": 1, "amount": 2.5}, {"id": 2, "amount": 3.0}])
        self.assertEqual((columns["id"].arrow_type, columns["amount"].arrow_type), ("int64", "double"))
        self.assertEqual(parse(b'{\n  "id": 1,\n  "ok": true\n}')[1], [{"id": 1, "ok": True}])
        self.assertEqual(parse('﻿[{"name": "Café"}]'.encode("utf-8"))[1], [{"name": "Café"}])
        self.assertEqual(parse(b'{"id": 1}\n\n{"id": 2, "on": "2026-01-31"}\n')[1][1]["on"].isoformat(), "2026-01-31")

        columns, rows = parse(b'[{"id": 1}, {"id": "A-2"}, {"id": true}]')
        self.assertEqual([r["id"] for r in rows], ["1", "A-2", "true"])
        self.assertIn("different JSON types", columns["id"].note)
        columns, rows = parse(b'[{"id": 99999999999999999999}, {"id": 7}]')
        self.assertEqual([r["id"] for r in rows], ["99999999999999999999", "7"])
        self.assertIn("too large", columns["id"].note)

    def test_unreadable_json_is_a_validation_error_that_says_where(self) -> None:
        for raw, expected in (
            (b'[{"a": "caf\xe9"}]', "UTF-8"),
            (b'[{"a": 1}, {"a": ', "line 1, column 17"),
            (b'{"a": 1}\n{"a": ', "NDJSON line 2"),
            (b"[" * 100_000, "nested too deeply"),
        ):
            with self.subTest(expected=expected), self.assertRaises(ValidationError) as ctx:
                JsonFileParser().parse(raw, "t", DEFAULT_DATA_LIMITS)
            self.assertIn(expected, str(ctx.exception))

    def test_parquet_preserves_decimal_metadata(self) -> None:
        from decimal import Decimal
        tbl = pa.table({"amount": pa.array([Decimal("123.45")], type=pa.decimal128(10, 2))})
        buf = io.BytesIO()
        pq.write_table(tbl, buf)
        parsed = ParquetFileParser().parse(buf.getvalue(), "tx", DEFAULT_DATA_LIMITS)
        self.assertEqual(parsed[0].columns[0].arrow_type, str(pa.decimal128(10, 2)))

    def test_sqlite_rejects_views_and_extracts_ordinary_tables(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "clean.sqlite"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE orders (id TEXT, amount INTEGER)")
            conn.execute("INSERT INTO orders VALUES ('001', 100)")
            conn.commit()
            conn.close()

            connector = UploadedSqliteConnector(SystemClock())
            probe = connector.probe({"file_path": str(db_path)}, {})
            self.assertTrue(probe.ok)
            req = ExtractionRequest("ws1", "src1", "job1", ("orders",), {}, DEFAULT_DATA_LIMITS, 1)
            batches, manifest = connector.extract({"file_path": str(db_path)}, {}, req, lambda: False)
            self.assertEqual(manifest.total_rows, 1)
            self.assertEqual(len(list(batches)), 1)

            conn2 = sqlite3.connect(db_path)
            conn2.execute("CREATE VIEW v_orders AS SELECT * FROM orders")
            conn2.commit()
            conn2.close()
            with self.assertRaises(SecurityPolicyError):
                connector.probe({"file_path": str(db_path)}, {})

    def test_postgres_connects_only_to_the_addresses_the_policy_validated(self) -> None:
        resolver = _RebindingResolver(first=("::ffff:93.184.216.34", "93.184.216.35"), later=("169.254.169.254",))
        attempts: list[dict[str, Any]] = []

        def stop_before_libpq(conninfo, **kwargs):
            attempts.append(conninfo_to_dict(conninfo))
            raise psycopg.OperationalError("stopped before connecting")

        config = {"host": "db.example.com", "port": 5432, "database": "shop", "sslmode": "verify-full"}
        with (
            patch("socket.getaddrinfo", side_effect=resolver),
            patch.object(psycopg.Connection, "_connect_gen", side_effect=stop_before_libpq),
            self.assertRaises(psycopg.OperationalError),
        ):
            PostgresConnector(SystemClock())._connect(config, {"username": "u", "password": "p"})
        self.assertEqual(
            [(attempt["host"], attempt["hostaddr"]) for attempt in attempts],
            [("db.example.com", "::ffff:93.184.216.34"), ("db.example.com", "93.184.216.35")],
        )
        self.assertEqual(resolver.lookups, ["db.example.com"])

    def test_mysql_connects_only_to_the_addresses_the_policy_validated(self) -> None:
        resolver = _RebindingResolver(first=("::ffff:93.184.216.34", "93.184.216.35"), later=("169.254.169.254",))
        opened: list[tuple[str, int]] = []

        def refuse_first_address(address, *args):
            opened.append(address)
            if len(opened) == 1:
                raise ConnectionRefusedError(111, "Connection refused")
            sock = MagicMock()
            sock.makefile.return_value = io.BytesIO(_mysql_greeting_offering_tls())
            return sock

        config = {"host": "db.example.com", "port": 3306, "database": "shop", "tls_mode": "verify-full"}
        with (
            patch("socket.getaddrinfo", side_effect=resolver),
            patch("socket.create_connection", side_effect=refuse_first_address),
            patch.object(ssl.SSLContext, "wrap_socket", side_effect=ssl.SSLError("stopped before the TLS handshake")) as wrap_socket,
            self.assertRaises(pymysql.err.OperationalError),
        ):
            MySqlConnector(SystemClock())._connect(config, {"username": "u", "password": "p"})
        self.assertEqual(opened, [("::ffff:93.184.216.34", 3306), ("93.184.216.35", 3306)])
        self.assertEqual(wrap_socket.call_args.kwargs["server_hostname"], "db.example.com")
        self.assertEqual(resolver.lookups, ["db.example.com"])

    def test_mysql_names_the_host_when_no_validated_address_answers(self) -> None:
        resolver = _RebindingResolver(first=("93.184.216.34",), later=("169.254.169.254",))
        config = {"host": "db.example.com", "port": 3306, "database": "shop"}
        with (
            patch("socket.getaddrinfo", side_effect=resolver),
            patch("socket.create_connection", side_effect=ConnectionRefusedError(111, "Connection refused")),
            self.assertRaises(pymysql.err.OperationalError) as refused,
        ):
            MySqlConnector(SystemClock())._connect(config, {"username": "u", "password": "p"})
        self.assertIn("Can't connect to MySQL server on 'db.example.com'", str(refused.exception))

    def test_ssrf_metadata_never_overridden_by_local_test_flag(self) -> None:
        with self.assertRaises(SecurityPolicyError):
            validate_ip_address("169.254.169.254", allow_private_local=True)
        with self.assertRaises(SecurityPolicyError):
            validate_ip_address("::ffff:169.254.169.254", allow_private_local=True)
        with self.assertRaises(SecurityPolicyError):
            validate_ip_address("fe80::1", allow_private_local=True)

        policy = DestinationPolicy(allow_private_local_for_tests=False, require_https=True)
        with self.assertRaises(SecurityPolicyError):
            validate_http_url("http://127.0.0.1:8080/api", policy)

    def test_ssrf_metadata_embedded_in_ipv6_never_overridden_by_local_test_flag(self) -> None:
        for ip in ("::a9fe:a9fe", "64:ff9b::a9fe:a9fe"):
            with self.subTest(ip=ip), self.assertRaises(SecurityPolicyError):
                validate_ip_address(ip, allow_private_local=True)

    def test_ssrf_ipv4_embedded_in_ipv6_follows_ipv4_rules(self) -> None:
        self.assertEqual(str(validate_ip_address("64:ff9b::808:808", allow_private_local=False)), "8.8.8.8")
        with self.assertRaises(SecurityPolicyError):
            validate_ip_address("64:ff9b::a00:1", allow_private_local=False)
        self.assertEqual(str(validate_ip_address("64:ff9b::a00:1", allow_private_local=True)), "10.0.0.1")
        self.assertEqual(str(validate_ip_address("::1", allow_private_local=True)), "::1")

    def test_ssrf_local_use_nat64_prefix_never_overridden_by_local_test_flag(self) -> None:
        for ip in (
            "64:ff9b:1::a9fe:a9fe",
            "64:ff9b:1:a9fe:a9:fe00::",
            "64:ff9b:1:ffff:a9:fea9:fe00:0",
            "64:ff9b:1::a00:5",
        ):
            with self.subTest(ip=ip), self.assertRaises(SecurityPolicyError):
                validate_ip_address(ip, allow_private_local=True)

    def test_ssrf_blocks_non_public_addresses_without_local_flag(self) -> None:
        for ip in ("100.64.0.1", "100.101.102.103", "::ffff:100.64.0.1", "::127.0.0.1", "64:ff9b::a9fe:a9fe"):
            with self.subTest(ip=ip), self.assertRaises(SecurityPolicyError):
                validate_ip_address(ip, allow_private_local=False)
        with self.assertRaises(SecurityPolicyError) as refused:
            validate_http_url("https://100.101.102.103/orders.csv", DestinationPolicy())
        self.assertIn("Non-public", str(refused.exception))
        self.assertEqual(str(validate_ip_address("8.8.8.8", allow_private_local=False)), "8.8.8.8")

    def test_ssrf_local_flag_allows_private_addresses_but_never_metadata(self) -> None:
        for ip in ("10.0.0.1", "100.101.102.103"):
            self.assertEqual(str(validate_ip_address(ip, allow_private_local=True)), ip)
        for ip in ("169.254.169.254", "100.100.100.200"):
            with self.subTest(ip=ip), self.assertRaises(SecurityPolicyError):
                validate_ip_address(ip, allow_private_local=True)

    def test_artifact_store_staging_publication_and_workspace_limits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = LocalArtifactStore(td)
            staged = store.stage_bytes("job1", "data.arrow", b"hello-arrow", "application/octet-stream")
            pub = store.publish_staged("job1", staged, "art_1")
            self.assertEqual(pub.byte_size, 11)
            self.assertEqual(store.read_bytes("art_1"), b"hello-arrow")
            store.cleanup_job_staging("job1")


if __name__ == "__main__":
    unittest.main()
