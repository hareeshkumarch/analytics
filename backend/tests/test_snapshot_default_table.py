import base64
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.application.services.profiling import profile_arrow_table
from app.bootstrap.container import build_container

CSV = base64.b64encode(b"order_id,amount\n001,100\n002,50\n").decode("ascii")


class TestProfileAndPreviewDefaultToFirstTable(unittest.TestCase):
    def test_table_parameter_is_optional(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            client = TestClient(create_app(build_container(artifact_root=td)))
            sid = client.post(
                "/api/v1/workspaces/ws1/connectors/extract",
                json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": CSV}, "selected_tables": ["orders"]},
            ).json()["snapshot"]["snapshot_id"]
            profile = client.get(f"/api/v1/workspaces/ws1/snapshots/{sid}/profile")
            self.assertEqual(profile.status_code, 200)
            self.assertEqual(profile.json()["table"], "orders")
            preview = client.get(f"/api/v1/workspaces/ws1/snapshots/{sid}/preview?limit=5")
            self.assertEqual((preview.status_code, preview.json()["table"]), (200, "orders"))

    def test_a_tables_profile_is_computed_once_and_dropped_with_its_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            client = TestClient(create_app(build_container(artifact_root=td)))
            sid = client.post(
                "/api/v1/workspaces/ws1/connectors/extract",
                json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": CSV}, "selected_tables": ["orders"]},
            ).json()["snapshot"]["snapshot_id"]
            url = f"/api/v1/workspaces/ws1/snapshots/{sid}/profile"
            with patch("app.api.routes.snapshots.profile_arrow_table", wraps=profile_arrow_table) as profiled:
                first, second = client.get(url).json(), client.get(url).json()
                self.assertEqual(first, second)
                self.assertEqual(profiled.call_count, 1)
                self.assertEqual(client.delete(f"/api/v1/workspaces/ws1/snapshots/{sid}").status_code, 200)
                self.assertEqual(client.get(url).status_code, 404)


class TestPreviewKeepsLongIdsExact(unittest.TestCase):
    def test_integers_beyond_javascripts_safe_range_are_sent_as_text(self) -> None:
        csv = base64.b64encode(b"account_id,amount\n9007199254740993,100\n12,50\n").decode("ascii")
        with tempfile.TemporaryDirectory() as td:
            client = TestClient(create_app(build_container(artifact_root=td)))
            sid = client.post(
                "/api/v1/workspaces/ws1/connectors/extract",
                json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "accounts", "raw_base64": csv}, "selected_tables": ["accounts"]},
            ).json()["snapshot"]["snapshot_id"]
            rows = client.get(f"/api/v1/workspaces/ws1/snapshots/{sid}/preview").json()["rows"]
            self.assertEqual([(r["account_id"], r["amount"]) for r in rows], [("9007199254740993", 100), (12, 50)])


if __name__ == "__main__":
    unittest.main()
