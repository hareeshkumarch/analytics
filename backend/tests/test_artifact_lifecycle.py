import base64
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.application.services.artifact_lifecycle import sweep_artifacts
from app.bootstrap.container import build_container
from tests.support import hold_runs_in_queue

CSV = base64.b64encode(b"region,amount\nnorth,10\n").decode("ascii")


class TestArtifactLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.app = hold_runs_in_queue(create_app(build_container(artifact_root=self.root)))
        self.client = TestClient(self.app)
        self.run_id = self.client.post("/api/v1/workspaces/ws1/runs", json={"question": "q"}).json()["run_id"]

    def tearDown(self) -> None:
        self._td.cleanup()

    def _export(self) -> dict:
        return self.client.post("/api/v1/workspaces/ws1/exports", json={"run_id": self.run_id, "format": "html", "summary_markdown": "x"}).json()

    def _sweep(self, now: datetime | None = None, grace: float = 3600):
        return sweep_artifacts(self.app.state.container.artifacts, self.app.state.repo_artifacts, now or datetime.now(timezone.utc), grace)

    def test_exports_are_recorded_and_expire(self) -> None:
        made = self._export()
        record = self.app.state.repo_artifacts.get_export(made["artifact_id"])
        self.assertEqual((record["workspace_id"], record["run_id"], record["format"], record["sha256"]), ("ws1", self.run_id, "html", made["sha256"]))
        self.assertEqual(self.client.get(made["download_url"]).status_code, 200)
        later = datetime.now(timezone.utc) + timedelta(days=8)
        result = self._sweep(now=later)
        self.assertEqual(result.expired_exports, 1)
        self.assertEqual(self.client.get(made["download_url"]).status_code, 404)
        self.assertFalse((self.root / "published" / made["artifact_id"]).exists())
        self.assertIsNone(self.app.state.repo_artifacts.get_export(made["artifact_id"]))

    def test_expired_downloads_return_404_before_the_sweep(self) -> None:
        with patch.dict(os.environ, {"EXPORT_RETENTION_DAYS": "0"}):
            made = self._export()
        self.assertEqual(self.client.get(made["download_url"]).status_code, 404)

    def test_orphans_are_removed_and_referenced_files_are_kept(self) -> None:
        made = self.client.post(
            "/api/v1/workspaces/ws1/connectors/extract",
            json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": CSV}, "selected_tables": ["orders"]},
        ).json()
        table_files = list(made["snapshot"]["table_artifacts"].values())
        export = self._export()
        published = self.root / "published"
        orphan = published / "art_crashed__orders"
        orphan.write_bytes(b"left behind by a crash")
        fresh_orphan = published / "art_still_importing__orders"
        fresh_orphan.write_bytes(b"import in progress")
        old = time.time() - 7200
        for path in [orphan, *(published / f for f in table_files), published / export["artifact_id"]]:
            os.utime(path, (old, old))
        result = self._sweep()
        self.assertEqual(result.orphans, 1)
        self.assertFalse(orphan.exists())
        self.assertTrue(fresh_orphan.exists())
        for name in [*table_files, export["artifact_id"]]:
            self.assertTrue((published / name).exists(), name)
        self.assertEqual(self.client.get(export["download_url"]).status_code, 200)

    def _dataset(self) -> list[str]:
        made = self.client.post(
            "/api/v1/workspaces/ws1/connectors/extract",
            json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": CSV}, "selected_tables": ["orders"]},
        ).json()
        return list(made["snapshot"]["table_artifacts"].values())

    def _age(self, *names: str) -> None:
        old = time.time() - 7200
        for name in names:
            os.utime(self.root / "published" / name, (old, old))

    def test_a_start_with_another_database_removes_nothing(self) -> None:
        files = self._dataset()
        self._age(*files)
        self.assertEqual(self._sweep().skipped, "")
        self.assertTrue((self.root / "installation").exists())
        other = hold_runs_in_queue(create_app(build_container(artifact_root=self.root)))
        result = sweep_artifacts(other.state.container.artifacts, other.state.repo_artifacts, datetime.now(timezone.utc), 0)
        self.assertEqual(result.orphans, 0)
        self.assertIn("does not know the data folder", result.skipped)
        for name in files:
            self.assertTrue((self.root / "published" / name).exists(), name)
        self.assertEqual(self._sweep().skipped, "")

    def test_files_from_before_the_mark_are_kept_when_the_database_knows_none_of_them(self) -> None:
        (self.root / "published" / "art_from_last_year__orders").write_bytes(b"data")
        self._age("art_from_last_year__orders")
        result = self._sweep()
        self.assertIn("knows none of the stored files", result.skipped)
        self.assertTrue((self.root / "published" / "art_from_last_year__orders").exists())
        self.assertFalse((self.root / "installation").exists())
        self.assertIsNone(self.app.state.repo_artifacts.installation_id())

    def test_a_marked_database_does_not_claim_a_folder_full_of_unmarked_files(self) -> None:
        self.assertEqual(self._sweep().skipped, "")
        (self.root / "installation").unlink()
        (self.root / "published" / "art_elsewhere__orders").write_bytes(b"data")
        self._age("art_elsewhere__orders")
        self.assertIn("no installation mark", self._sweep().skipped)
        self.assertTrue((self.root / "published" / "art_elsewhere__orders").exists())

    def test_an_old_database_that_knows_few_of_the_files_removes_none(self) -> None:
        files = self._dataset()
        strays = [f"art_newer_{n}__orders" for n in range(3)]
        for name in strays:
            (self.root / "published" / name).write_bytes(b"data")
        self._age(*files, *strays)
        result = self._sweep()
        self.assertIn("most of what is stored", result.skipped)
        for name in [*files, *strays]:
            self.assertTrue((self.root / "published" / name).exists(), name)

    def test_a_set_aside_file_comes_back_when_read_and_goes_for_good_after_a_week(self) -> None:
        files = self._dataset()
        published = self.root / "published"
        for name in ("art_crashed__orders", "art_crashed__refunds"):
            (published / name).write_bytes(b"left behind")
        self._age(*files)
        self._age("art_crashed__orders")
        self.assertEqual(self._sweep().orphans, 1)
        self.assertFalse((published / "art_crashed__orders").exists())
        store = self.app.state.container.artifacts
        self.assertEqual(store.read_bytes("art_crashed__orders"), b"left behind")
        self.assertTrue((published / "art_crashed__orders").exists())
        self._age("art_crashed__orders")
        self.assertEqual(self._sweep().orphans, 1)
        self.assertEqual(self._sweep(grace=3600).purged, 0)
        result = sweep_artifacts(store, self.app.state.repo_artifacts, datetime.now(timezone.utc), 3600, 0)
        self.assertEqual(result.purged, 1)
        self.assertFalse(store.exists("art_crashed__orders"))

    def test_exports_from_another_workspace_are_not_served(self) -> None:
        made = self._export()
        self.assertEqual(self.client.get(made["download_url"].replace("/ws1/", "/ws2/")).status_code, 404)


if __name__ == "__main__":
    unittest.main()
