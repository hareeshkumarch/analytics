import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.ipc as pa_ipc
import pyarrow.parquet as pq

from app.adapters.connectors.duckdb_file_connector import UploadedDuckDbConnector
from app.adapters.connectors.row_values import rows_to_table
from app.adapters.connectors.sqlite_connector import UploadedSqliteConnector
from app.adapters.parsers.arrow_parser import ArrowIpcFileParser
from app.adapters.parsers.csv_parser import CsvFileParser
from app.adapters.parsers.inference import MAX_COLUMN_NAME_CHARS, clean_column_names
from app.adapters.parsers.json_parser import JsonFileParser
from app.adapters.parsers.parquet_parser import ParquetFileParser
from app.application.ports.clock import SystemClock
from app.application.ports.connectors import ExtractionRequest
from app.domain.limits import DEFAULT_DATA_LIMITS

HOSTILE = "Revenue‮​\u0007  INR " + "x" * 300
CLEANED = clean_column_names([HOSTILE])[0]


def _request(table: str) -> ExtractionRequest:
    return ExtractionRequest("ws1", "src1", "job1", (table,), {}, DEFAULT_DATA_LIMITS, 1)


class TestEveryFormatCleansColumnNames(unittest.TestCase):
    def test_the_cleaned_name_has_no_hidden_characters_and_a_capped_length(self) -> None:
        self.assertTrue(CLEANED.startswith("Revenue INR x"))
        self.assertEqual(len(CLEANED), MAX_COLUMN_NAME_CHARS)

    def test_uploaded_files(self) -> None:
        table = pa.table({HOSTILE: [1.5, 2.5], "Amount": [10, 20], "amount": [30, 40]})
        parquet, arrow = io.BytesIO(), pa.BufferOutputStream()
        pq.write_table(table, parquet)
        with pa_ipc.new_file(arrow, table.schema) as writer:
            writer.write_table(table)
        records = json.dumps([{HOSTILE: 1.5, "Amount": 10, "amount": 30}, {HOSTILE: 2.5, "Amount": 20, "amount": 40}]).encode()
        csv = f'"{HOSTILE}",Amount,amount\n1.5,10,30\n2.5,20,40\n'.encode()
        for name, parser, raw in (
            ("json", JsonFileParser(), records),
            ("parquet", ParquetFileParser(), parquet.getvalue()),
            ("arrow", ArrowIpcFileParser(), arrow.getvalue().to_pybytes()),
            ("csv", CsvFileParser(), csv),
        ):
            with self.subTest(format=name):
                parsed = parser.parse(raw, "sales", DEFAULT_DATA_LIMITS)[0]
                self.assertEqual([c.name for c in parsed.columns], [CLEANED, "Amount", "amount_2"])
                self.assertEqual(parsed.arrow_table.column_names, [CLEANED, "Amount", "amount_2"])
                sales = parsed.arrow_table
                self.assertEqual(duckdb.sql('SELECT SUM("amount_2") FROM sales').fetchone(), (70,))
                self.assertEqual(duckdb.sql('SELECT SUM("amount") FROM sales').fetchone(), (30,))
                del sales

    def test_database_rows_keep_both_columns_that_differ_only_by_case(self) -> None:
        table, columns = rows_to_table([HOSTILE, "Amount", "amount"], [(1, 10, 30), (2, 20, 40)])
        self.assertEqual([c.name for c in columns], [CLEANED, "Amount", "amount_2"])
        self.assertEqual(table.column("amount_2").to_pylist(), [30, 40])

    def test_database_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lite = Path(td) / "shop.sqlite"
            con = sqlite3.connect(lite)
            con.execute(f'CREATE TABLE orders ("{HOSTILE}" REAL, amount INTEGER)')
            con.execute("INSERT INTO orders VALUES (1.5, 10)")
            con.commit()
            con.close()
            duck = Path(td) / "shop.duckdb"
            dcon = duckdb.connect(str(duck))
            dcon.execute(f'CREATE TABLE orders ("{HOSTILE}" DOUBLE, amount INTEGER)')
            dcon.execute("INSERT INTO orders VALUES (1.5, 10)")
            dcon.close()
            for name, connector, path in (("sqlite", UploadedSqliteConnector(SystemClock()), lite), ("duckdb", UploadedDuckDbConnector(SystemClock()), duck)):
                with self.subTest(source=name):
                    _, manifest = connector.extract({"file_path": str(path)}, {}, _request("orders"), lambda: False)
                    self.assertEqual([c.name for c in manifest.tables[0].columns], [CLEANED, "amount"])


if __name__ == "__main__":
    unittest.main()
