import base64
import tempfile
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest import mock

import pyarrow as pa
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.application.services import profiling
from app.application.services.profiling import _profile_values, profile_arrow_table
from app.bootstrap.container import build_container


def _table() -> pa.Table:
    return pa.table(
        {
            "ints": pa.array([3, None, 1, 3, 7], pa.int64()),
            "floats": pa.array([2.5, 2.5, None, -1.0, 10.25], pa.float64()),
            "text": pa.array(["pear", "Äpfel", None, "apple", "pear"], pa.string()),
            "days": pa.array([date(2026, 10, 3), None, date(2026, 9, 1), date(2026, 10, 3), date(2026, 12, 31)], pa.date32()),
            "times": pa.array([datetime(2026, 1, 1, 9, tzinfo=timezone.utc), None, None, datetime(2025, 6, 1, 12, tzinfo=timezone.utc), datetime(2026, 1, 1, 9, tzinfo=timezone.utc)], pa.timestamp("us", tz="UTC")),
            "money": pa.array([Decimal("10.50"), Decimal("-3.25"), None, Decimal("10.50"), Decimal("0.00")], pa.decimal128(10, 2)),
            "flags": pa.array([True, False, True, None, True], pa.bool_()),
            "nested": pa.array([[1, 2], None, [1, 2], [3], []], pa.list_(pa.int64())),
            "empty": pa.array([None] * 5, pa.null()),
        }
    )


def test_column_figures_match_the_value_by_value_reference_for_every_type() -> None:
    table = _table()
    for profile in profile_arrow_table(table, is_sampled=True):
        nulls, distinct, low, high = _profile_values(table[profile.column_name])
        assert (profile.null_count, profile.distinct_count, profile.min_value, profile.max_value) == (nulls, distinct, low, high), profile.column_name
        assert profile.duplicate_count == len(table) - nulls - distinct
        assert profile.is_sampled


def test_flat_columns_are_profiled_without_converting_values_to_python() -> None:
    table = _table().drop_columns(["nested", "empty"])
    with mock.patch.object(profiling, "_profile_values", side_effect=AssertionError("per-value path used")):
        profile_arrow_table(table)


def test_column_figures_are_kept_per_table_and_dropped_with_the_dataset() -> None:
    csv = base64.b64encode(b"order_id,amount\n001,100\n002,50\n002,50\n").decode("ascii")
    with tempfile.TemporaryDirectory() as td:
        client = TestClient(create_app(build_container(artifact_root=td)))
        sid = client.post(
            "/api/v1/workspaces/ws1/connectors/extract",
            json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": csv}, "selected_tables": ["orders"]},
        ).json()["snapshot"]["snapshot_id"]
        url = f"/api/v1/workspaces/ws1/snapshots/{sid}/profile"
        with mock.patch("app.api.routes.snapshots.profile_arrow_table", wraps=profile_arrow_table) as computed:
            first = client.get(url).json()
            assert client.get(url).json() == first
            assert computed.call_count == 1
            amount = next(c for c in first["columns"] if c["column_name"] == "amount")
            assert (amount["distinct_count"], amount["duplicate_count"], amount["min_value"], amount["max_value"]) == (2, 1, "50", "100")
            assert client.delete(f"/api/v1/workspaces/ws1/snapshots/{sid}").status_code == 200
            assert client.get(url).status_code == 404
