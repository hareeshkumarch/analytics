import io
from decimal import Decimal
from unittest.mock import MagicMock

import httpx
import openpyxl
import pyarrow.ipc as pa_ipc

from app.adapters.connectors.destination_policy import DestinationPolicy
from app.adapters.connectors.rest_connector import RestJsonConnector
from app.adapters.connectors.sheets_connector import GoogleSheetsConnector
from app.adapters.parsers.csv_parser import CsvFileParser
from app.adapters.parsers.inference import AMBIGUOUS_COMMA_NOTE
from app.adapters.parsers.xlsx_parser import XlsxFileParser
from app.application.ports.clock import SystemClock
from app.application.ports.connectors import ExtractionRequest
from app.domain.limits import DEFAULT_DATA_LIMITS

ROWS = [
    {"ratio": 1.125, "tiny": 1e-05, "active": True, "count": 3},
    {"ratio": 2.375, "tiny": 2e16, "active": False, "count": 4},
]
EXPECTED_TYPES = {
    "ratio": "decimal128(38,3)",
    "tiny": "decimal128(38,5)",
    "active": "bool",
    "count": "int64",
}


def _types(columns) -> dict[str, str]:
    return {c.name: c.arrow_type for c in columns}


def _request() -> ExtractionRequest:
    return ExtractionRequest("ws1", "src1", "job1", ("t",), {}, DEFAULT_DATA_LIMITS, 1)


def _check_values(table) -> None:
    assert table["ratio"].to_pylist() == [Decimal("1.125"), Decimal("2.375")]
    assert table["tiny"].to_pylist() == [Decimal("0.00001"), Decimal("20000000000000000")]
    assert table["active"].to_pylist() == [True, False]


def test_xlsx_numbers_and_booleans_keep_their_type() -> None:
    wb = openpyxl.Workbook()
    wb.active.append(list(ROWS[0]))
    for row in ROWS:
        wb.active.append(list(row.values()))
    raw = io.BytesIO()
    wb.save(raw)
    parsed = XlsxFileParser().parse(raw.getvalue(), "book", DEFAULT_DATA_LIMITS)[0]
    assert _types(parsed.columns) == EXPECTED_TYPES
    _check_values(parsed.arrow_table)


def test_sheets_numbers_and_booleans_keep_their_type() -> None:
    service = MagicMock()
    service.spreadsheets().get().execute.return_value = {"properties": {}}
    service.spreadsheets().values().batchGet().execute.return_value = {
        "valueRanges": [{"range": "Sheet1!A1:D3", "values": [list(ROWS[0])] + [list(r.values()) for r in ROWS]}]
    }
    connector = GoogleSheetsConnector(SystemClock(), service_factory=lambda creds: service)
    batches, manifest = connector.extract({"spreadsheet_id": "s", "ranges": ["Sheet1"]}, {}, _request(), lambda: False)
    assert _types(manifest.tables[0].columns) == EXPECTED_TYPES
    _check_values(pa_ipc.open_stream(list(batches)[0].arrow_ipc_bytes).read_all())


def test_rest_numbers_and_booleans_keep_their_type() -> None:
    policy = DestinationPolicy(
        allowed_hosts=("localhost",), allowed_ports=(8080,), allow_private_local_for_tests=True, require_https=False
    )
    connector = RestJsonConnector(
        SystemClock(), policy=policy, transport=httpx.MockTransport(lambda req: httpx.Response(200, json=ROWS))
    )
    config = {"url": "http://localhost:8080/rows", "collection_path": "$", "safe_get_documented": True}
    batches, manifest = connector.extract(config, {}, _request(), lambda: False)
    assert _types(manifest.tables[0].columns) == EXPECTED_TYPES
    _check_values(pa_ipc.open_stream(list(batches)[0].arrow_ipc_bytes).read_all())


def _csv_columns(text: str):
    return {c.name: c for c in CsvFileParser().parse(text.encode(), "t", DEFAULT_DATA_LIMITS)[0].columns}


def test_a_semicolon_file_does_not_read_a_decimal_comma_as_thousands() -> None:
    columns = _csv_columns("id;price;total;fee\n1;1,500;1,500,000;2,500.25\n2;2,250;2,000;3\n")
    assert (columns["price"].arrow_type, columns["price"].note) == ("string", AMBIGUOUS_COMMA_NOTE)
    assert columns["total"].arrow_type == "int64"
    assert columns["fee"].arrow_type == "decimal128(38,2)"


def test_a_comma_file_still_reads_grouped_thousands() -> None:
    columns = _csv_columns('id,price\n1,"1,500"\n2,"2,250"\n')
    assert (columns["price"].arrow_type, columns["price"].note) == ("int64", None)
