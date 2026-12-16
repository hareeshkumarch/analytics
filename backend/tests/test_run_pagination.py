import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.bootstrap.container import build_container
from tests.support import hold_runs_in_queue


class TestRunPagination(unittest.TestCase):
    def test_runs_are_paged_newest_first_with_a_cursor(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            client = TestClient(hold_runs_in_queue(create_app(build_container(artifact_root=td))))
            created = [
                client.post("/api/v1/workspaces/ws1/runs", json={"question": f"q{i}"}).json()["run_id"]
                for i in range(5)
            ]
            seen: list[str] = []
            cursor = None
            pages = 0
            while True:
                params = {"limit": 2, **({"before": cursor} if cursor else {})}
                body = client.get("/api/v1/workspaces/ws1/runs", params=params).json()
                pages += 1
                self.assertLessEqual(len(body["runs"]), 2)
                seen.extend(r["run_id"] for r in body["runs"])
                cursor = body["next_before"]
                if cursor is None:
                    break
            self.assertEqual(pages, 3)
            self.assertEqual(seen, list(reversed(created)))
            self.assertEqual(client.get("/api/v1/workspaces/ws1/runs", params={"limit": 501}).status_code, 422)

    def test_runs_sharing_a_timestamp_are_all_paged(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = hold_runs_in_queue(create_app(build_container(artifact_root=td)))
            client = TestClient(app)
            created = [client.post("/api/v1/workspaces/ws1/runs", json={"question": f"q{i}"}).json()["run_id"] for i in range(3)]
            with app.state.session_factory() as db, db.begin():
                from app.adapters.persistence.orm_models import RunRow

                same = db.get(RunRow, created[0]).created_at
                for run_id in created[1:]:
                    db.get(RunRow, run_id).created_at = same
            seen: list[str] = []
            params: dict = {"limit": 1}
            while True:
                body = client.get("/api/v1/workspaces/ws1/runs", params=params).json()
                seen.extend(r["run_id"] for r in body["runs"])
                if body["next_before"] is None:
                    break
                params = {"limit": 1, "before": body["next_before"]}
            self.assertEqual(sorted(seen), sorted(created))
            self.assertEqual(len(seen), 3)
            older = client.get("/api/v1/workspaces/ws1/runs", params={"before": "2999-01-01T00:00:00+00:00"}).json()
            self.assertEqual(len(older["runs"]), 3)
            self.assertEqual(client.get("/api/v1/workspaces/ws1/runs", params={"before": "yesterday"}).status_code, 422)

    def test_run_list_carries_only_the_answer_summary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = hold_runs_in_queue(create_app(build_container(artifact_root=td)))
            client = TestClient(app)
            run_id = client.post("/api/v1/workspaces/ws1/runs", json={"question": "q"}).json()["run_id"]
            full = {"answer_id": "ans_1", "summary_markdown": "Total is 350", "claims": [{"x": 1}], "limitations": ["l"]}
            with app.state.session_factory() as db, db.begin():
                from app.adapters.persistence.orm_models import RunRow

                db.get(RunRow, run_id).answer_json = {**full, "question": "q"}
            listed = client.get("/api/v1/workspaces/ws1/runs").json()["runs"][0]
            self.assertEqual(listed["answer"], {"answer_id": "ans_1", "summary_markdown": "Total is 350"})
            self.assertEqual(listed["question"], "q")


if __name__ == "__main__":
    unittest.main()
