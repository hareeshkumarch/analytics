import unittest

import pyarrow as pa

from app.adapters.query.duckdb_executor import DuckDbQueryExecutor
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.domain.models import ColumnSchema, TableSchema
from app.domain.query_ir import parse_query_ir

EVENTS = pa.table(
    {
        "happened_at": [
            "2026-03-06T23:30:00-05:00",
            "2026-03-07T01:00:00+05:30",
            "2026-03-07T20:00:00+00:00",
            "2026-03-06T17:00:00+00:00",
            "2026-03-07",
        ],
        "amount": [1.0, 2.0, 4.0, 8.0, 16.0],
    }
)
SCHEMAS = {"events": TableSchema("events", (ColumnSchema("happened_at", "string", True), ColumnSchema("amount", "double", True)), 5, 0)}


def _total(filters: list[dict], timezone: str) -> float:
    ir = parse_query_ir({"operation": "aggregate", "table_id": "events", "metrics": [{"alias": "t", "func": "sum", "field_id": "amount"}], "filters": filters})
    compiled = SqlGlotQueryCompiler().compile(ir, SCHEMAS)
    result = DuckDbQueryExecutor().execute_tables(compiled, {"events": EVENTS}, snapshot_id="s", semantic_version_id="", business_timezone=timezone)
    return result.rows[0][0] or 0.0


class TestZonedTextDates(unittest.TestCase):
    def test_a_day_filter_on_offset_timestamps_uses_the_business_day(self) -> None:
        on_the_7th = [{"field_id": "happened_at", "op": "eq", "value": "2026-03-07"}]
        self.assertEqual(_total(on_the_7th, "Asia/Kolkata"), 1.0 + 2.0 + 16.0)
        self.assertEqual(_total(on_the_7th, "UTC"), 1.0 + 4.0 + 16.0)

    def test_ranges_compare_instants_not_text(self) -> None:
        since = [{"field_id": "happened_at", "op": "gte", "value": "2026-03-07T00:00:00"}]
        self.assertEqual(_total(since, "UTC"), 1.0 + 4.0 + 16.0)
        self.assertEqual(_total([{"field_id": "amount", "op": "gt", "value": 3}], "UTC"), 28.0)


if __name__ == "__main__":
    unittest.main()
