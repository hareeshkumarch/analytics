import tempfile
import unittest

import pyarrow as pa

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.services.mix_effect import mix_caution
from app.bootstrap.container import build_container
from app.domain.query_ir import parse_query_ir
from tests.support import publish_tables

CELLS = (("chat", "low", 120, 110), ("chat", "high", 480, 264), ("email", "low", 480, 408), ("email", "high", 120, 54))


def _tickets(reversed_inside: bool) -> pa.Table:
    rows = [
        (channel, severity, int(number < (resolved if reversed_inside else total * 0.7)))
        for channel, severity, total, resolved in CELLS
        for number in range(total)
    ]
    return pa.table({"channel": [r[0] for r in rows], "severity": [r[1] for r in rows], "resolved": [r[2] for r in rows]})


def _caution(table: pa.Table, group: str) -> str:
    with tempfile.TemporaryDirectory() as td:
        container = build_container(artifact_root=td)
        snapshot = publish_tables(container, {"tickets": table})
        engine = SnapshotQueryEngine(container.artifacts, SqlGlotQueryCompiler())
        ir = parse_query_ir(
            {"operation": "aggregate", "purpose": "Rate", "table_id": "tickets", "metrics": [{"alias": "rate", "func": "avg", "field_id": "resolved"}], "group_by": [group]}
        )
        result, _ = engine.run(snapshot, ir, "", 100, timeout_seconds=10, business_timezone="UTC")
        return mix_caution(engine, snapshot, ir, result, "", 10, "UTC")


class TestMixEffect(unittest.TestCase):
    def test_a_rate_that_flips_inside_every_group_gets_a_caution(self) -> None:
        caution = _caution(_tickets(True), "channel")
        self.assertIn("email has the higher rate overall, but chat is higher within every severity value", caution)
        self.assertIn("high: chat 0.55 against email 0.45", caution)

    def test_no_caution_when_the_order_holds_inside_the_groups(self) -> None:
        self.assertEqual(_caution(_tickets(False), "channel"), "")
        self.assertEqual(_caution(_tickets(True), "severity"), "")
