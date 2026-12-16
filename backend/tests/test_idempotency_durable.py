import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.bootstrap.container import build_container
from tests.support import hold_runs_in_queue

BODY = {"question": "q"}


class TestDurableIdempotency(unittest.TestCase):
    def test_key_survives_restart_and_is_scoped_to_the_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env = patch.dict(os.environ, {"TESTING": "0", "DATABASE_URL": f"sqlite:///{td}/app.db"})
            env.start()
            self.addCleanup(env.stop)
            first = TestClient(hold_runs_in_queue(create_app(build_container(artifact_root=td))))
            run_id = first.post("/api/v1/workspaces/ws1/runs", headers={"Idempotency-Key": "k"}, json=BODY).json()["run_id"]

            restarted = TestClient(hold_runs_in_queue(create_app(build_container(artifact_root=td))))
            again = restarted.post("/api/v1/workspaces/ws1/runs", headers={"Idempotency-Key": "k"}, json=BODY)
            self.assertEqual(again.json()["run_id"], run_id)
            conflict = restarted.post(
                "/api/v1/workspaces/ws1/runs", headers={"Idempotency-Key": "k"}, json={**BODY, "question": "other"}
            )
            self.assertEqual(conflict.status_code, 409)
            other_ws = restarted.post("/api/v1/workspaces/ws2/runs", headers={"Idempotency-Key": "k"}, json=BODY)
            self.assertNotEqual(other_ws.json()["run_id"], run_id)

    def test_concurrent_requests_with_one_key_start_one_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = hold_runs_in_queue(create_app(build_container(artifact_root=td)))
            first = TestClient(app).post("/api/v1/workspaces/ws1/runs", json=BODY).json()["run_id"]
            barrier = threading.Barrier(3, timeout=10)
            count_queued_runs = app.state.repo_runs.count_queued_runs

            def after_every_key_check() -> int:
                barrier.wait()
                return count_queued_runs()

            app.state.repo_runs.count_queued_runs = after_every_key_check

            def post(_: int):
                return TestClient(app).post("/api/v1/workspaces/ws1/runs", headers={"Idempotency-Key": "k"}, json=BODY)

            with ThreadPoolExecutor(3) as pool:
                responses = list(pool.map(post, range(3)))
            self.assertEqual([r.status_code for r in responses], [202, 202, 202])
            keyed = {r.json()["run_id"] for r in responses}
            self.assertEqual(len(keyed), 1)
            self.assertEqual({r["run_id"] for r in app.state.repo_runs.list_runs("ws1", limit=10)}, keyed | {first})

            conflicting = TestClient(app).post("/api/v1/workspaces/ws1/runs", headers={"Idempotency-Key": "k"}, json={**BODY, "question": "other"})
            self.assertEqual(conflicting.status_code, 409)


if __name__ == "__main__":
    unittest.main()
