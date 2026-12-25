import argparse
import asyncio
import json
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import event as db_event

from app.adapters.persistence.orm_models import RunEventRow
from app.adapters.persistence.repositories import runs
from app.api.main import create_app
from app.api.routes import runs as routes
from app.application.services import metric_run, run_data_gate
from app.bootstrap.container import build_container
from app.domain.errors import VersionConflictError
from app.evaluation.latency import NANOSECONDS_PER_MILLISECOND, p95
from eval.harness.metric_fixture import BASE, ENDPOINT, FEBRUARY, NORTH, ledger, revoke
from eval.harness.score import Step, Trace, check, load_pack
from tests.support import hold_runs_in_queue
from tests.test_workspace_roles import OWNER, VIEWER


def observe(stack, target, name, events, event):
    original = getattr(target, name)

    def observed(*args, **kwargs):
        result = original(*args, **kwargs)
        events.append(event(result) if callable(event) else event)
        return result

    return stack.enter_context(patch.object(target, name, wraps=observed))


def measure(client, execute, body, case_id, trial, after_admission=None):
    state = client.app.state
    engine = state.api_context.get_query_engine()
    events = []
    facts = {}
    violations = []

    def recorded(mapper, connection, row):
        events.append(row.type)

    with ExitStack() as stack:
        db_event.listen(RunEventRow, "after_insert", recorded)
        stack.callback(db_event.remove, RunEventRow, "after_insert", recorded)
        observe(stack, routes, "plan_metric", events, "router.rules")
        observe(stack, run_data_gate, "authorize_metric", events, "rights.checked")
        query = observe(
            stack,
            engine,
            "run",
            events,
            lambda pair: "cache.hit" if pair[0].cache_hit else "cache.miss",
        )
        observe(stack, metric_run, "verified_value", events, "verify.pass")
        observe(stack, metric_run, "_compose", events, "render")
        observe(stack, runs, "_check_metric_release", events, "guard.pass")
        source = engine._imported._executor
        reads = stack.enter_context(
            patch.object(source, "execute_tables", wraps=source.execute_tables)
        )
        load = state.api_context.run_datasets.load

        def checked_load(*args, **kwargs):
            try:
                return load(*args, **kwargs)
            except VersionConflictError:
                events.append("rights.denied")
                raise

        stack.enter_context(patch.object(state.api_context.run_datasets, "load", checked_load))
        start = perf_counter_ns()
        response = client.post(ENDPOINT, json=dict(body, execute_inline=False))
        response.raise_for_status()
        started = response.json()
        run_id = started["run_id"]
        if after_admission:
            after_admission()
        asyncio.run(execute(state.runs[run_id]))
        stored = client.get(started["status_url"]).raise_for_status().json()
        elapsed = (perf_counter_ns() - start) / NANOSECONDS_PER_MILLISECOND

    answer = stored["answer"]
    logged = state.repo_events.list_after(run_id, 0)
    if [item.type.value for item in logged] != [
        name for name in events if name in {item.type.value for item in logged}
    ]:
        violations.append("event order differs from replay")
    evidence = state.repo_evidence.list_run(run_id)
    if answer.get("answer_id"):
        events.append("deliver")
        (figure,) = answer["figures"]
        (proof,) = evidence
        facts.update(
            amount=figure["value"],
            unit=proof["unit"],
            semantic=stored["semantic_version_id"],
            evidence_semantic=proof["semantic_version_id"],
        )
        if proof["period"]:
            facts["period_end"] = proof["period"]["end"]
        for predicate in proof["query_ir"]["filters"]:
            if predicate["field_id"] == "region":
                facts["scope"] = predicate["value"]
        if (
            figure["evidence_id"] != proof["evidence_id"]
            or str(proof["rows"][0][0]) != figure["value"]
        ):
            violations.append("unsupported figure")
        if not any(item.payload.get("text") == answer["summary_markdown"] for item in logged):
            violations.append("replay differs from delivered answer")
    else:
        if (
            "rights.denied" in events
            and state.repo_snapshots.get_semantic_version(
                "default", body["snapshot_id"], stored["semantic_version_id"]
            )
            is None
        ):
            facts["reason"] = "version_revoked"
        if evidence:
            violations.append("evidence published after stop")
    step = Step(
        route=answer["route"],
        queries=query.call_count,
        source_reads=reads.call_count,
        model_attempts=len(state.container.budget_ledger.list_run_attempts(run_id)),
        tools=[item.tool for item in state.container.tool_executions.list_for_runs([run_id])],
    )
    return Trace(
        case_id=case_id,
        trial=trial,
        steps=[step],
        events=events,
        observed=facts,
        violations=violations,
        elapsed_ms=elapsed,
        end="answer" if answer.get("answer_id") else "stop",
    )


def trial_traces(trial):
    with TemporaryDirectory() as root, ExitStack() as stack:
        container = build_container(artifact_root=root)
        app = create_app(container)
        stack.callback(app.state.session_factory.kw["bind"].dispose)
        execute = app.state.api_context.execute_run_record
        hold_runs_in_queue(app)
        owner = stack.enter_context(TestClient(app))
        owner.post("/api/v1/auth/first-account", json=OWNER).raise_for_status()
        member = (
            owner.post(f"{BASE}/members", json={**VIEWER, "role": "viewer"})
            .raise_for_status()
            .json()
        )
        viewer = TestClient(app)
        stack.callback(viewer.close)
        viewer.post("/api/v1/auth/sign-in", json=VIEWER).raise_for_status()
        container.metric_scope = (
            lambda access: NORTH if access.actor_id == member["user_id"] else ()
        )
        body = ledger(app)
        approve = app.state.repo_snapshots.approve_semantics
        yield measure(owner, execute, body, "M01", trial)
        yield measure(owner, execute, body, "M02", trial)
        yield measure(viewer, execute, body, "M03", trial)
        yield measure(owner, execute, dict(body, period=FEBRUARY), "M04", trial)
        yield measure(owner, execute, body, "M05", trial, lambda: approve(body["snapshot_id"], 1))
        yield measure(
            owner, execute, dict(body, semantic_version_id="v1"), "M06", trial, lambda: revoke(app)
        )


def main():
    parser = argparse.ArgumentParser(
        description="Run and grade the Metric scenarios against an isolated API."
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trials", type=int, default=1)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("At least one trial is required.")
    profiles, cases = load_pack()
    with patch.dict(
        os.environ,
        TESTING="1",
        RUN_EXECUTION_MODE="inline",
        METRIC_RUNS_ENABLED="1",
        SIGN_IN="required",
    ):
        traces = [trace for trial in range(1, args.trials + 1) for trace in trial_traces(trial)]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "".join(trace.model_dump_json() + "\n" for trace in traces), encoding="utf-8"
    )
    failures = []
    for trace in traces:
        errors = check(cases[trace.case_id], trace, profiles)
        if errors:
            failures.append({"case": trace.case_id, "trial": trace.trial, "errors": errors})
    expected = {
        (case.id, trial)
        for case in cases.values()
        if case.path == ["metric"]
        for trial in range(1, args.trials + 1)
    }
    received = {(t.case_id, t.trial) for t in traces}
    times = [t.elapsed_ms for t in traces if t.end == "answer"]
    print(
        json.dumps(
            {
                "traces": len(traces),
                "failures": failures,
                "missing": sorted(expected - received),
                "answer_p95_ms": p95(times) if times else None,
            }
        )
    )
    return int(bool(failures) or received != expected or len(received) != len(traces))


if __name__ == "__main__":
    raise SystemExit(main())
