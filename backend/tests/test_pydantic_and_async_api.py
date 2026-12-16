import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.main import create_app
from app.api.schemas import QueryIREnvelope
from app.bootstrap.container import build_container
from tests.support import hold_runs_in_queue


class TestPydanticAndAsyncApi(unittest.TestCase):
    def test_pydantic_extra_fields_rejected_with_error_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            app = create_app(c)
            client = TestClient(app)

            r = client.post(
                "/api/v1/workspaces/ws1/runs",
                json={"question": "valid", "mode": "quick", "unexpected_hack_field": "malicious"},
            )
            self.assertEqual(r.status_code, 422)
            body = r.json()
            self.assertEqual(body["code"], "validation_error")
            self.assertIn("body.unexpected_hack_field", body["field_errors"])

    def test_discriminated_query_ir_pydantic_envelope(self) -> None:
        env = QueryIREnvelope.model_validate(
            {
                "query": {
                    "operation": "aggregate",
                    "table_id": "orders",
                    "metrics": [{"alias": "total", "func": "sum", "field_id": "amount_inr"}],
                    "limit": 100,
                }
            }
        )
        dom = env.to_domain()
        self.assertEqual(dom.operation, "aggregate")
        self.assertEqual(dom.table_id, "orders")

    def test_a_run_that_would_never_start_is_refused_and_every_created_run_is_started(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = create_app(build_container(artifact_root=td))
            started: list[str] = []

            async def record(run: dict) -> None:
                started.append(run["run_id"])

            app.state.api_context.execute_run_record = record
            client = TestClient(app)
            refused = client.post("/api/v1/workspaces/ws1/runs", json={"question": "q", "background_async": False})
            self.assertEqual(refused.status_code, 422)
            self.assertIn("never start", refused.text)
            self.assertEqual(app.state.repo_runs.count_queued_runs(), 0)
            background = client.post("/api/v1/workspaces/ws1/runs", json={"question": "q"}).json()["run_id"]
            inline = client.post("/api/v1/workspaces/ws1/runs", json={"question": "q", "background_async": False, "execute_inline": True})
            self.assertEqual(inline.status_code, 202)
            self.assertEqual(started, [background, inline.json()["run_id"]])

    def test_global_queue_limit_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            app = create_app(c)
            hold_runs_in_queue(app)
            client = TestClient(app)

            for i in range(10):
                res = client.post(
                    "/api/v1/workspaces/ws1/runs",
                    json={"question": f"q{i}", "mode": "quick"},
                )
                self.assertEqual(res.status_code, 202)

            res_overflow = client.post(
                "/api/v1/workspaces/ws1/runs",
                json={"question": "q11", "mode": "quick"},
            )
            self.assertEqual(res_overflow.status_code, 429)


if __name__ == "__main__":
    unittest.main()
