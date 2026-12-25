import asyncio
from dataclasses import replace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.adapters.query.dataset_engine import DatasetQueryEngine
from app.api.main import create_app
from app.bootstrap.container import build_container
from app.jobs import runner
from eval.harness.metric_fixture import BASE, ENDPOINT, FEBRUARY, METRIC, NORTH, ledger, revoke
from tests.support import hold_runs_in_queue
from tests.test_workspace_roles import OWNER, VIEWER


@pytest.fixture
def metric_app(tmp_path, monkeypatch):
    monkeypatch.setenv("METRIC_RUNS_ENABLED", "1")
    container = build_container(artifact_root=tmp_path)
    app = create_app(container)
    monkeypatch.setattr(runner, "get_worker_session_factory", lambda: app.state.session_factory)
    monkeypatch.setattr(runner, "get_worker_container", lambda factory: container)
    with patch(
        "app.application.services.orchestration_service.InvestigationOrchestrator.execute_local"
    ) as model:
        yield TestClient(app), ledger(app)
        model.assert_not_called()


def submit(client, body, **kwargs):
    response = client.post(ENDPOINT, json=body, **kwargs)
    assert response.status_code == 202, response.text
    return response.json()


def verified(client, started, amount):
    stored = client.get(started["status_url"]).json()
    assert stored["status"] == "completed", stored
    assert stored["answer"]["route"] == "metric"
    (figure,) = stored["answer"]["figures"]
    assert figure["value"] == amount
    assert f"{amount} INR [{figure['evidence_id']}]" in stored["answer"]["summary_markdown"]
    proof = client.get(f"{started['status_url']}/evidence/{figure['evidence_id']}").json()
    assert proof["rows"] == [[int(amount)]]
    assert proof["unit"] == proof["currencies"]["value"] == "INR"
    assert proof["metric_ids"] == [METRIC["metric_id"]]
    assert proof["semantic_version_id"] == stored["semantic_version_id"] == "v1"
    assert proof["snapshot_id"] == stored["snapshot_id"]
    assert proof["source_id"] == "src_ledger"
    assert proof["snapshot_created_at"]
    return proof


def test_m01_m02_one_query_then_warm_reuse(metric_app):
    client, body = metric_app
    state = client.app.state
    engine = state.api_context.get_query_engine()
    with (
        patch.object(engine, "run", wraps=engine.run) as query,
        patch.object(
            state.container.artifacts, "read_bytes", wraps=state.container.artifacts.read_bytes
        ) as read,
        patch.object(state.repo_runs, "conversation_turns") as turns,
        patch.object(state.repo_snapshots, "list_dataset_notes") as notes,
    ):
        first = submit(client, body)
        assert not verified(client, first, "160")["cache_hit"]
        query.assert_called_once()
        read.assert_called_once()
        read.reset_mock()
        second = submit(client, body)
        assert verified(client, second, "160")["cache_hit"]
        read.assert_not_called()
        turns.assert_not_called()
        notes.assert_not_called()
    replay = client.get(first["events_url"]).text
    assert replay.index("answer.delta") < replay.index("run.finished")


def test_m03_authenticated_north_selection_misses_unrestricted_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGN_IN", "required")
    monkeypatch.setenv("METRIC_RUNS_ENABLED", "1")
    container = build_container(artifact_root=tmp_path)
    client = TestClient(create_app(container))
    client.post("/api/v1/auth/first-account", json=OWNER)
    viewer = client.post(f"{BASE}/members", json={**VIEWER, "role": "viewer"}).json()["user_id"]
    container.metric_scope = lambda access: NORTH if access.actor_id == viewer else ()
    body = ledger(client.app)
    original = submit(client, body)
    proof = verified(client, original, "160")
    assert verified(client, submit(client, body), "160")["cache_hit"]
    client.post("/api/v1/auth/sign-out")
    assert client.post("/api/v1/auth/sign-in", json=VIEWER).is_success
    assert client.get(f"{BASE}/runs").json()["runs"] == []
    for path in ("", "/events", "/evidence", f"/evidence/{proof['evidence_id']}"):
        assert client.get(original["status_url"] + path).status_code == 404
    assert not verified(client, submit(client, body), "50")["cache_hit"]


def test_m04_inclusive_february(metric_app):
    client, body = metric_app
    started = submit(client, dict(body, period=FEBRUARY))
    assert verified(client, started, "100")["period"] == FEBRUARY


def no_release(client, started):
    stored = client.get(started["status_url"]).json()
    assert stored["status"] == "failed", stored
    assert not stored["answer_id"]
    assert not client.get(f"{started['status_url']}/evidence").json()["items"]
    assert "answer.delta" not in client.get(started["events_url"]).text


@pytest.mark.parametrize("mode", ["inline", "worker"])
@pytest.mark.parametrize("revoked", [False, True], ids=["M05", "M06"])
def test_queued_metric_preserves_approval_boundary(metric_app, mode, revoked):
    client, body = metric_app
    app = client.app
    execute = app.state.api_context.execute_run_record
    hold_runs_in_queue(app)
    started = submit(client, dict(body, execute_inline=False))
    if revoked:
        revoke(app)
    else:
        repo = app.state.repo_snapshots
        repo.update_semantics(body["snapshot_id"], 1, [], remove_metric_ids=[body["metric_id"]])
        repo.approve_semantics(body["snapshot_id"], 2)
    run_id = started["run_id"]
    with (
        patch.object(
            DatasetQueryEngine, "run", autospec=True, side_effect=DatasetQueryEngine.run
        ) as query,
        patch.object(runner, "_load_saved_credentials") as credentials,
    ):
        if mode == "worker":
            runner.execute_persisted_run(run_id)
        else:
            asyncio.run(execute(app.state.runs[run_id]))
        credentials.assert_not_called()
        if revoked:
            query.assert_not_called()
            no_release(client, started)
        else:
            query.assert_called_once()
            verified(client, started, "160")


def test_invalid_or_forged_selection_is_rejected_before_admission(metric_app):
    client, body = metric_app
    for change in (
        {"metric_id": "unapproved"},
        {"actor_id": "owner"},
        {"filters": []},
        {"sql": "SELECT 1"},
        {"period": dict(FEBRUARY, date_field="region")},
        {"period": dict(FEBRUARY, start=0)},
        {"period": dict(FEBRUARY, start="2026-03-01")},
        {"period": dict(FEBRUARY, end="2026-02-30")},
    ):
        response = client.post(ENDPOINT, json={**body, **change})
        assert response.status_code == 422, response.text
    assert client.get(f"{BASE}/runs").json()["runs"] == []


def test_metric_retries_are_separate_from_chat_and_include_period(metric_app):
    client, body = metric_app
    headers = {"Idempotency-Key": "selected"}
    started = submit(client, body, headers=headers)
    assert submit(client, body, headers=headers) == started
    assert (
        client.post(ENDPOINT, json=dict(body, period=FEBRUARY), headers=headers).status_code == 409
    )
    hold_runs_in_queue(client.app)
    assert (
        client.post(f"{BASE}/runs", json={"question": "sales"}, headers=headers).status_code == 202
    )


@pytest.mark.parametrize(
    "change", ["revocation", "scope", "wrong_value", "wrong_version", "truncated"]
)
def test_no_answer_or_evidence_on_failed_publication(metric_app, change):
    client, body = metric_app
    state = client.app.state
    engine = state.api_context.get_query_engine()
    query = engine.run

    def changed(*args, **kwargs):
        result, sql = query(*args, **kwargs)
        if change == "revocation":
            revoke(client.app)
        elif change == "scope":
            state.container.metric_scope = lambda access: NORTH
        elif change == "wrong_value":
            result = replace(result, rows=((999,),))
        elif change == "wrong_version":
            result = replace(result, semantic_version_id="other")
        elif change == "truncated":
            result = replace(result, truncated=True)
        return result, sql

    with patch.object(engine, "run", changed):
        no_release(client, submit(client, body))


@pytest.mark.parametrize("change", ["approval", "scope"])
def test_saved_answer_requires_current_rights(metric_app, change):
    client, body = metric_app
    started = submit(client, body)
    verified(client, started, "160")
    if change == "approval":
        revoke(client.app)
    else:
        client.app.state.container.metric_scope = lambda access: NORTH
    for path in ("", "/events", "/evidence"):
        assert client.get(started["status_url"] + path).status_code == 404
    assert client.get(f"{BASE}/runs").json()["runs"] == []


def test_private_metric_cannot_be_copied_to_shared_surfaces(metric_app):
    client, body = metric_app
    started = submit(client, body)
    run_id = started["run_id"]
    for path, payload in (
        ("runs", {"question": "Why?", "follow_up_of": run_id}),
        ("pins", {"title": "Total", "question_text": "Total", "run_id": run_id}),
        ("exports", {"run_id": run_id}),
    ):
        assert client.post(f"{BASE}/{path}", json=payload).status_code == 409


def test_cancellation_while_computing_prevents_release(metric_app):
    client, body = metric_app
    state = client.app.state
    release = state.repo_runs.release_metric

    def cancelled(answer, evidence, fence):
        state.repo_runs.update_status(answer.run_id, "cancelled", outcome="cancelled")
        return release(answer, evidence, fence)

    with patch.object(state.repo_runs, "release_metric", cancelled):
        started = submit(client, body)
    assert started["status"] == "cancelled"
    assert not client.get(started["status_url"]).json()["answer_id"]
    assert not client.get(f"{started['status_url']}/evidence").json()["items"]
    assert "answer.delta" not in client.get(started["events_url"]).text


def test_missing_values_do_not_become_zero(metric_app):
    client, body = metric_app
    empty = dict(FEBRUARY, start="2026-02-02", end="2026-02-03")
    no_release(client, submit(client, dict(body, period=empty)))


def test_scope_changed_while_queued_stops_before_cache_lookup(metric_app):
    client, body = metric_app
    verified(client, submit(client, body), "160")
    hold_runs_in_queue(client.app)
    started = submit(client, dict(body, execute_inline=False))
    client.app.state.container.metric_scope = lambda access: NORTH
    with patch.object(DatasetQueryEngine, "run") as query:
        runner.execute_persisted_run(started["run_id"])
        query.assert_not_called()
    no_release(client, started)
