import json
import tempfile
import uuid
import unittest
from typing import Any

import pyarrow as pa
import pyarrow.ipc as pa_ipc

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.providers import ToolCallResult
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.bootstrap.container import build_container
from app.domain.query_ir import parse_query_ir, query_ir_to_dict
from app.domain.query_parts import Lookup, QueryIRParseError

SEGMENTS = ("retail", "corporate", "public")
CUSTOMERS = pa.table(
    {
        "customer_id": [f"C{n:02d}" for n in range(12)],
        "name": [f"Customer {n}" for n in range(12)],
        "segment": [SEGMENTS[n % 3] for n in range(12)],
    }
)
ORDERS = pa.table(
    {
        "order_id": list(range(60)),
        "customer_id": [f"C{n % 13:02d}" for n in range(60)],
        "amount": [float(10 + n) for n in range(60)],
    }
)
SHIPMENTS = pa.table({"order_id": list(range(60)), "tracking": [f"TRK{n:04d}" for n in range(60)]})
BY_SEGMENT = {
    "operation": "aggregate",
    "purpose": "Revenue by segment",
    "table_id": "orders",
    "lookups": [{"table_id": "customers", "on": "customer_id", "key": "customer_id"}],
    "metrics": [{"alias": "revenue", "func": "sum", "field_id": "amount"}],
    "group_by": ["customers.segment"],
}


def _arrow_type(field: pa.Field) -> str:
    return "string" if pa.types.is_string(field.type) else str(field.type)


def _publish(container: Any, tables: dict[str, pa.Table]) -> dict[str, Any]:
    artifacts = {}
    for name, table in tables.items():
        sink = pa.BufferOutputStream()
        with pa_ipc.new_stream(sink, table.schema) as writer:
            writer.write_table(table)
        staged = container.artifacts.stage_bytes("job1", f"{name}.arrow", sink.getvalue().to_pybytes(), "application/octet-stream")
        container.artifacts.publish_staged("job1", staged, f"art1__{name}")
        artifacts[name] = f"art1__{name}"
    details = [
        {"name": name, "row_count": table.num_rows, "columns": [{"name": f.name, "type": _arrow_type(f), "nullable": True} for f in table.schema]}
        for name, table in tables.items()
    ]
    return {"snapshot_id": f"snap_{uuid.uuid4().hex}", "table_artifacts": artifacts, "table_details": details}


def lookup_box(td: str, customers: pa.Table = CUSTOMERS) -> AnalyticsToolbox:
    container = build_container(artifact_root=td)
    snapshot = _publish(container, {"orders": ORDERS, "customers": customers, "shipments": SHIPMENTS})
    return AnalyticsToolbox(
        engine=SnapshotQueryEngine(container.artifacts, SqlGlotQueryCompiler()),
        snapshot=snapshot,
        semantics=None,
        budget=ToolBudget(12, 10),
    )


class TestLookups(unittest.TestCase):
    def _run(self, box: AnalyticsToolbox, query: dict[str, Any]) -> Any:
        return box.execute(ToolCallResult("c", "run_query_ir", query))

    def test_slices_from_another_table_add_up_to_the_whole(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = lookup_box(td)
            sliced = self._run(box, BY_SEGMENT)
            self.assertFalse(sliced.is_error, sliced.content)
            self.assertFalse(sliced.evidence["rows_withheld"])
            whole = self._run(box, {**BY_SEGMENT, "purpose": "All revenue", "lookups": [], "group_by": []})
            total = whole.evidence["rows"][0][0]
            self.assertEqual(sum(row[1] for row in sliced.evidence["rows"]), total)
            self.assertIn(None, [row[0] for row in sliced.evidence["rows"]])
            self.assertEqual(sliced.evidence["query_ir"]["lookups"], BY_SEGMENT["lookups"])

    def test_rows_copied_twice_count_once(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copied = self._run(lookup_box(td, pa.concat_tables([CUSTOMERS, CUSTOMERS.slice(0, 4)])), BY_SEGMENT)
            plain = self._run(lookup_box(td), BY_SEGMENT)
            self.assertFalse(copied.is_error, copied.content)
            self.assertEqual(copied.evidence["rows"], plain.evidence["rows"])

    def test_a_key_whose_rows_differ_is_refused_before_it_can_double_count(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            moved = CUSTOMERS.slice(0, 1).set_column(2, "segment", pa.array(["public"]))
            box = lookup_box(td, pa.concat_tables([CUSTOMERS, moved]))
            out = self._run(box, BY_SEGMENT)
            self.assertTrue(out.is_error)
            envelope = json.loads(out.content)
            self.assertEqual(envelope["code"], "JOIN_FANOUT")
            self.assertIn("customers.customer_id has values whose rows differ", envelope["safe_message"])
            self.assertEqual(envelope["failed_fields"], ["lookups"])

    def test_keys_of_different_kinds_and_unknown_tables_are_named(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = lookup_box(td)
            mismatched = self._run(box, {**BY_SEGMENT, "lookups": [{"table_id": "customers", "on": "order_id", "key": "customer_id"}]})
            self.assertIn("holds number values but customers.customer_id holds text", json.loads(mismatched.content)["safe_message"])
            unknown = self._run(box, {**BY_SEGMENT, "lookups": [{"table_id": "stores", "on": "customer_id", "key": "id"}]})
            self.assertEqual(json.loads(unknown.content)["code"], "INVALID_ARGUMENT")

    def test_a_looked_up_column_that_names_single_records_is_withheld(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = lookup_box(td)
            named = self._run(
                box,
                {
                    **BY_SEGMENT,
                    "purpose": "Revenue by parcel",
                    "lookups": [{"table_id": "shipments", "on": "order_id", "key": "order_id"}],
                    "group_by": ["shipments.tracking"],
                },
            )
            self.assertFalse(named.is_error, named.content)
            self.assertTrue(named.evidence["rows_withheld"])

    def test_lookups_are_typed_and_round_trip(self) -> None:
        ir = parse_query_ir(BY_SEGMENT)
        self.assertEqual(ir.lookups, (Lookup("customers", "customer_id", "customer_id"),))
        self.assertEqual(query_ir_to_dict(ir)["lookups"], BY_SEGMENT["lookups"])
        with self.assertRaises(QueryIRParseError):
            parse_query_ir({**BY_SEGMENT, "lookups": [BY_SEGMENT["lookups"][0], BY_SEGMENT["lookups"][0]]})
        with self.assertRaises(QueryIRParseError):
            parse_query_ir(
                {
                    "operation": "reconciliation_lookup",
                    "left_table_id": "a",
                    "right_table_id": "b",
                    "left_key": "k",
                    "right_key": "k",
                    "left_amount_field": "x",
                    "right_amount_field": "y",
                    "lookups": BY_SEGMENT["lookups"],
                }
            )


if __name__ == "__main__":
    unittest.main()
