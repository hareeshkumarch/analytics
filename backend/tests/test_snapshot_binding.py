import asyncio
import base64
import tempfile
import unittest
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, update

from app.adapters.persistence.orm_models import SemanticVersionRow
from app.api.main import create_app
from app.bootstrap.container import build_container
from app.domain.providers import ProviderId
from app.jobs import runner
from tests.test_direct_answers import ScriptedAnalyst
from tests.test_tool_loop import ToolCallingGateway
from tests.support import hold_runs_in_queue


def _csv(rows: str) -> str:
    return base64.b64encode(f"region,amount\n{rows}".encode()).decode("ascii")


WORKSPACE = "/api/v1/workspaces/ws1"
SALES_ID = "orders__amount__sum"


def sales_by_region(results, can_query):
    if results or not can_query:
        return "North leads.", ()
    return "", (("run_query_ir", {
        "operation": "aggregate",
        "table_id": "orders",
        "purpose": "Sales by region",
        "metrics": [{"metric_id": SALES_ID, "alias": "sales"}],
        "group_by": ["region"],
    }),)


@pytest.fixture
def queued_run(tmp_path, monkeypatch):
    container = build_container(artifact_root=tmp_path)
    gateway = ScriptedAnalyst(sales_by_region)
    container.providers.register(gateway)
    container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
    app = create_app(container)
    execute = app.state.api_context.execute_run_record
    hold_runs_in_queue(app)
    client = TestClient(app)
    made = client.post(
        f"{WORKSPACE}/connectors/extract",
        json={
            "family": "uploaded_file",
            "config": {"format": "csv", "table_name": "orders", "raw_base64": _csv("north,10\nsouth,5\n")},
            "selected_tables": ["orders"],
        },
    ).json()
    snapshot = made["snapshot"]["snapshot_id"]
    approved = client.post(
        f"{WORKSPACE}/semantics/{snapshot}/approve",
        json={"expected_version": made["semantics"]["version"]},
    ).json()
    run_id = client.post(
        f"{WORKSPACE}/runs", json={"question": "Sales by region?", "snapshot_id": snapshot}
    ).json()["run_id"]
    monkeypatch.setattr(runner, "get_worker_session_factory", lambda: app.state.session_factory)
    monkeypatch.setattr(runner, "build_container", lambda: container)

    def launch(mode):
        if mode == "worker":
            runner.execute_persisted_run(run_id)
        else:
            asyncio.run(execute(app.state.runs[run_id]))
        return client.get(f"{WORKSPACE}/runs/{run_id}").json()

    return client, approved, run_id, gateway, launch


@pytest.mark.parametrize("mode", ["inline", "worker"])
def test_newer_approval_cannot_change_run_evidence_or_follow_up(queued_run, mode):
    client, approved, run_id, _, launch = queued_run
    snapshot = approved["snapshot_id"]
    version = approved["semantic_version_id"]
    path = f"{WORKSPACE}/semantics/{snapshot}"
    draft = client.patch(
        path, json={"expected_version": approved["version"], "remove_metric_ids": [SALES_ID]}
    ).json()
    newer = client.post(f"{path}/approve", json={"expected_version": draft["version"]}).json()
    assert newer["semantic_version_id"] != version
    assert SALES_ID not in {m["metric_id"] for m in newer["metrics"]}
    stored = launch(mode)
    assert stored["status"] == "completed"
    assert stored["semantic_version_id"] == version
    items = client.get(f"{WORKSPACE}/runs/{run_id}/evidence").json()["items"]
    (aggregate,) = [item for item in items if item.get("operation") == "aggregate"]
    assert aggregate["semantic_version_id"] == version
    assert aggregate["metric_ids"] == [SALES_ID]
    child = client.post(
        f"{WORKSPACE}/runs", json={"question": "Which was higher?", "follow_up_of": run_id}
    ).json()
    assert client.get(child["status_url"]).json()["semantic_version_id"] == version
    fresh = client.post(f"{WORKSPACE}/runs", json={"question": "Sales?"}).json()
    assert client.get(fresh["status_url"]).json()["semantic_version_id"] == newer["semantic_version_id"]


@pytest.mark.parametrize("mode", ["inline", "worker"])
@pytest.mark.parametrize("change", ["revoke", "delete"])
def test_lost_approval_stops_before_any_model_or_query(queued_run, mode, change):
    client, approved, run_id, gateway, launch = queued_run
    version = approved["semantic_version_id"]
    state = client.app.state
    statement = delete(SemanticVersionRow) if change == "delete" else update(SemanticVersionRow).values(approved=False)
    with state.session_factory.begin() as db:
        db.execute(statement.where(SemanticVersionRow.semantic_version_id == version))
    assert state.semantics[approved["snapshot_id"]]["approved"]
    with patch("app.adapters.query.dataset_engine.DatasetQueryEngine.run") as query:
        stored = launch(mode)
        query.assert_not_called()
    assert not gateway.requests
    assert stored["status"] == "failed"
    assert stored["error_code"] == "request_rejected"
    assert client.get(f"{WORKSPACE}/runs/{run_id}/evidence").json()["items"] == []
    assert launch("worker")["status"] == "failed"


def test_version_must_belong_to_workspace_and_snapshot(queued_run):
    client, approved, _, _, _ = queued_run
    lookup = client.app.state.repo_snapshots.get_semantic_version
    snapshot = approved["snapshot_id"]
    version = approved["semantic_version_id"]
    assert lookup("ws2", snapshot, version) is None
    assert lookup("ws1", "different", version) is None
    result = client.post(
        f"{WORKSPACE}/runs",
        json={"question": "Sales?", "snapshot_id": snapshot, "semantic_version_id": "unknown"},
    )
    assert result.status_code == 404


def test_revoked_version_cannot_be_replaced_with_an_identical_successor(queued_run):
    client, approved, run_id, _, _ = queued_run
    path = f"{WORKSPACE}/semantics/{approved['snapshot_id']}"
    assert client.post(f"{path}/approve", json={"expected_version": approved["version"]}).is_success
    with client.app.state.session_factory.begin() as db:
        db.get(SemanticVersionRow, approved["semantic_version_id"]).approved = False
    response = client.post(f"{WORKSPACE}/runs", json={"question": "Again?", "follow_up_of": run_id})
    assert response.status_code == 404


class TestRunStaysOnItsSnapshot(unittest.TestCase):
    def test_reimport_after_the_run_was_created_does_not_change_its_data(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = create_app(build_container(artifact_root=td))
            hold_runs_in_queue(app)
            client = TestClient(app)

            def import_version(rows: str) -> str:
                made = client.post(
                    "/api/v1/workspaces/ws1/connectors/extract",
                    json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": _csv(rows)}, "selected_tables": ["orders"]},
                ).json()
                sid = made["snapshot"]["snapshot_id"]
                client.post(f"/api/v1/workspaces/ws1/semantics/{sid}/approve", json={"expected_version": made["semantics"]["version"]})
                return sid

            v1 = import_version("north,10\nsouth,5\n")
            run = client.post("/api/v1/workspaces/ws1/runs", json={"question": "Sales by region?", "mode": "quick"}).json()
            v2 = import_version("north,999\nsouth,888\n")
            self.assertNotEqual(v1, v2)

            def build():
                c = build_container(artifact_root=td)
                c.providers.register(ToolCallingGateway())
                c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
                return c

            with patch.object(runner, "get_worker_session_factory", return_value=app.state.session_factory), patch.object(runner, "build_container", build):
                result = runner.execute_persisted_run(run["run_id"])
            self.assertEqual(result["status"], "completed")
            stored = client.get(f"/api/v1/workspaces/ws1/runs/{run['run_id']}").json()
            self.assertEqual(stored["snapshot_id"], v1)
            items = client.get(f"/api/v1/workspaces/ws1/runs/{run['run_id']}/evidence").json()["items"]
            query = [e for e in items if e.get("operation") == "aggregate"]
            self.assertTrue(query)
            self.assertEqual({e["snapshot_id"] for e in query}, {v1})
            rows = client.get(f"/api/v1/workspaces/ws1/runs/{run['run_id']}/evidence/{query[0]['evidence_id']}").json()["rows"]
            self.assertIn(["north", 10], [list(r) for r in rows])


if __name__ == "__main__":
    unittest.main()
