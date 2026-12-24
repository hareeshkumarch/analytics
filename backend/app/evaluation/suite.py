import argparse
import json
import math
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterator

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.orchestration import supervisor
from app.application.prompts import ALL_TEMPLATES
from app.domain.events import EventType
from app.domain.limits import ERROR_DETAIL_CHARS, RunBudgetLimits
from app.evaluation.case_types import Case, Trap
from app.evaluation.cases import build_cases
from app.evaluation.grading import Grade, Trial, cited_ids, grade
from app.evaluation.live_warehouse import SCHEMA as LIVE_SCHEMA
from app.evaluation.live_warehouse import LiveSeat, connection_form, without_schema, write_postgres
from app.evaluation.players import PLAYER_PROVIDER, BridgeSeat, Play, ScriptedSeat, Seat
from app.evaluation.plays import scripted_plays
from app.evaluation.replay import RecordingSeat, ReplaySeat, merged_summary
from app.evaluation.subscriptions import build_subscription_cases, build_subscriptions, subscription_plays
from app.evaluation.subscriptions import SEED as SUBSCRIPTIONS_SEED
from app.evaluation.warehouse import SEED, Warehouse, build_warehouse

REPORT_SCHEMA_VERSION = 3
TRIALS = 3
WORKSPACE = "ws_eval"
BASE = f"/api/v1/workspaces/{WORKSPACE}"
DEFAULT_REPORT_DIR = Path("eval/reports")
DEFAULT_BASELINE_DIR = Path("eval/baselines")
SEATS = ("scripted", "bridge", "replay", "model")
BRIDGE_ACTIVE_SECONDS = 3_600
MAX_LISTED_CHANGES = 10


@dataclass(frozen=True, slots=True)
class Dataset:
    seed: int
    build: Callable[[int], Warehouse]
    cases: Callable[[Warehouse], tuple[Case, ...]]
    plays: Callable[[tuple[Case, ...]], dict[str, Play]]


DATASETS = {
    "trap_warehouse": Dataset(SEED, build_warehouse, build_cases, scripted_plays),
    "subscriptions": Dataset(SUBSCRIPTIONS_SEED, build_subscriptions, build_subscription_cases, lambda _cases: subscription_plays()),
}


@dataclass(slots=True)
class TrialRecord:
    case_id: str
    trap: str
    trial: int
    passed: bool
    checks: dict[str, bool]
    reasons: list[str]
    status: str
    outcome: str
    queries: int
    model_calls: int
    tools: list[str]
    latency_s: float
    run_ids: list[str]
    answer: str
    tokens: int = 0
    cost_usd: str = "0"


def import_warehouse(client: TestClient, warehouse: Warehouse, folder: Path) -> str:
    path = warehouse.write_duckdb(folder / f"{warehouse.title.lower().replace(' ', '_')}.duckdb")
    upload = client.post(f"{BASE}/uploads", content=path.read_bytes())
    if upload.status_code != 201:
        raise SystemExit(f"Could not upload {warehouse.title}: {upload.text[:ERROR_DETAIL_CHARS]}")
    extracted = client.post(
        f"{BASE}/connectors/extract",
        json={"family": "uploaded_duckdb", "config": {"upload_id": upload.json()["upload_id"]}, "display_name": warehouse.title},
    )
    if extracted.status_code != 201:
        raise SystemExit(f"Could not import {warehouse.title}: {extracted.text[:ERROR_DETAIL_CHARS]}")
    return _approved(client, warehouse, extracted.json())


def connect_warehouse(client: TestClient, warehouse: Warehouse, url: str) -> str:
    write_postgres(warehouse, url)
    tables = [f"{LIVE_SCHEMA}.{name}" for name in warehouse.tables]
    connected = client.post(f"{BASE}/connectors/live", json={**connection_form(url), "selected_tables": tables, "display_name": warehouse.title})
    if connected.status_code != 201:
        raise SystemExit(f"Could not connect {warehouse.title} live: {connected.text[:ERROR_DETAIL_CHARS]}")
    return _approved(client, warehouse, connected.json())


def _approved(client: TestClient, warehouse: Warehouse, added: dict[str, Any]) -> str:
    snapshot, semantics = added["snapshot"], added["semantics"]
    approved = client.post(f"{BASE}/semantics/{snapshot['snapshot_id']}/approve", json={"expected_version": int(semantics["version"])})
    if approved.status_code != 200:
        raise SystemExit(f"Could not approve the {warehouse.title} definitions: {approved.text[:ERROR_DETAIL_CHARS]}")
    return str(snapshot["snapshot_id"])


def _tools(client: TestClient, run_id: str) -> list[str]:
    events = client.app.state.repo_events.list_after(run_id, 0)  # type: ignore[attr-defined]
    return [str(e.payload["tool"]) for e in events if e.type == EventType.TOOL_RESULT and isinstance(e.payload.get("tool"), str)]


def _evidence(client: TestClient, run_id: str) -> tuple[dict[str, Any], ...]:
    listed = client.get(f"{BASE}/runs/{run_id}/evidence").json().get("items", [])
    return tuple(without_schema(client.get(f"{BASE}/runs/{run_id}/evidence/{item['evidence_id']}").json()) for item in listed)


def run_trial(client: TestClient, case: Case, snapshot_id: str, number: int) -> TrialRecord:
    started = time.perf_counter()
    run_ids: list[str] = []
    for question in case.turns:
        body: dict[str, Any] = {"question": question, "mode": case.mode, "snapshot_id": snapshot_id, "execute_inline": True}
        if run_ids:
            body["follow_up_of"] = run_ids[-1]
        created = client.post(f"{BASE}/runs", json=body)
        if created.status_code != 202:
            trial = Trial("refused", "", "", (), frozenset(), (), (), 0, created.text[:ERROR_DETAIL_CHARS])
            return _record(case, number, trial, grade(case, trial), started, run_ids, [])
        run_ids.append(created.json()["run_id"])
    run = client.get(f"{BASE}/runs/{run_ids[-1]}").json()
    answer = run.get("answer") or {}
    error = run.get("error")
    trial = Trial(
        status=str(run["status"]),
        outcome=str(answer.get("outcome") or ""),
        summary=str(answer.get("summary_markdown") or ""),
        evidence=_evidence(client, run_ids[-1]),
        cited=cited_ids(answer),
        tools=tuple(_tools(client, run_ids[-1])),
        conversation_tools=tuple(tool for run_id in run_ids for tool in _tools(client, run_id)),
        model_calls=len(client.get(f"{BASE}/runs/{run_ids[-1]}/model-calls").json().get("calls", [])),
        error=str(error.get("message") if isinstance(error, dict) else error or "")[:ERROR_DETAIL_CHARS],
    )
    usage = [r for r in client.get(f"{BASE}/usage").json()["runs"] if r["run_id"] in run_ids]
    return _record(case, number, trial, grade(case, trial), started, run_ids, usage)


def _record(case: Case, number: int, trial: Trial, verdict: Grade, started: float, run_ids: list[str], usage: list[dict[str, Any]]) -> TrialRecord:
    return TrialRecord(
        case_id=case.case_id,
        trap=case.trap.value,
        trial=number,
        passed=verdict.passed,
        checks=verdict.checks,
        reasons=list(verdict.reasons),
        status=trial.status,
        outcome=trial.outcome,
        queries=trial.queries,
        model_calls=trial.model_calls,
        tools=list(trial.tools),
        latency_s=round(time.perf_counter() - started, 3),
        run_ids=run_ids,
        answer=trial.summary,
        tokens=sum(int(r.get("total_tokens") or 0) for r in usage),
        cost_usd=str(sum((Decimal(str(r.get("total_cost_usd") or 0)) for r in usage), Decimal(0))),
    )


def run_suite(
    client: TestClient, warehouse: Warehouse, cases: tuple[Case, ...], folder: Path, trials: int, parallel: int, live: str = ""
) -> list[TrialRecord]:
    snapshot_id = connect_warehouse(client, warehouse, live) if live else import_warehouse(client, warehouse, folder)
    jobs = [(case, number) for number in range(1, trials + 1) for case in cases]
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        records = list(pool.map(lambda job: run_trial(client, job[0], snapshot_id, job[1]), jobs))
    return sorted(records, key=lambda record: (record.case_id, record.trial))


def pass_rates(records: list[TrialRecord]) -> dict[str, Any]:
    by_case: dict[str, list[bool]] = {}
    for record in records:
        by_case.setdefault(record.case_id, []).append(record.passed)
    cases = len(by_case)
    every = sum(all(results) for results in by_case.values())
    cost = sum((Decimal(r.cost_usd) for r in records), Decimal(0))
    passed = sum(r.passed for r in records)
    some = sum(any(results) for results in by_case.values())
    return {
        "cases": cases,
        "trials": len(records),
        "pass_hat_k": round(every / cases, 4) if cases else 0.0,
        "pass_at_k": round(some / cases, 4) if cases else 0.0,
        "trial_pass_rate": round(passed / len(records), 4) if records else 0.0,
        "tokens": sum(r.tokens for r in records),
        "cost_usd": str(cost),
        "cost_per_passed_trial_usd": str((cost / passed).quantize(Decimal("0.000001"))) if passed else None,
        "latency_p95_s": _p95([r.latency_s for r in records]),
        "passed_every_trial": sorted(case for case, results in by_case.items() if all(results)),
        "flaky": sorted(case for case, results in by_case.items() if any(results) and not all(results)),
    }


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)] if ordered else 0.0


def wording_rates(cases: tuple[Case, ...], records: list[TrialRecord]) -> dict[str, Any]:
    groups: dict[str, set[str]] = {}
    for case in cases:
        if case.variant_of:
            groups.setdefault(case.variant_of, {case.variant_of}).add(case.case_id)
    steady = {
        original: {all(r.passed for r in records if r.case_id == case_id) for case_id in members} for original, members in groups.items()
    }
    return {
        "groups": len(groups),
        "reworded": pass_rates([r for r in records if any(r.case_id in members - {original} for original, members in groups.items())]),
        "unsteady": sorted(original for original, outcomes in steady.items() if len(outcomes) > 1),
    }


def build_report(warehouse: Warehouse, cases: tuple[Case, ...], records: list[TrialRecord], seat: str, trials: int) -> dict[str, Any]:
    by_trap = {
        trap.value: pass_rates([r for r in records if r.trap == trap.value]) for trap in Trap if any(r.trap == trap.value for r in records)
    }
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": _git_commit(),
        "seat": seat,
        "trials_per_case": trials,
        "warehouse": {"title": warehouse.title, "seed": warehouse.seed, "fingerprint": warehouse.fingerprint(), "rows": {n: t.num_rows for n, t in warehouse.tables.items()}},
        "prompt_versions": {t.template_id: t.version for t in ALL_TEMPLATES},
        "totals": pass_rates(records),
        "traps": by_trap,
        "wordings": wording_rates(cases, records),
        "cases": {
            case.case_id: {"trap": case.trap.value, "turns": list(case.turns), "multi_step": case.multi_step, "variant_of": case.variant_of or None}
            for case in cases
        },
        "results": [asdict(record) for record in records],
    }


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


SEAT_NOTES = {
    "scripted": "Answers come from the deterministic scripted seat: fixed queries and a fixed writer per case, not a language model.",
    "bridge": (
        "Answers come from a person or agent in the model's seat through the bridge folder, not from a provider's model. "
        f"Each run may take {BRIDGE_ACTIVE_SECONDS} seconds instead of its usual limit, because the seat answers slower than a model; "
        "call, query and token budgets are unchanged."
    ),
    "replay": (
        "Answers are replayed from a recording of an earlier run: the same replies, checks included, against this build of the app. "
        "Requests that differ from the recorded ones are counted below, because a recorded reply may no longer fit them."
    ),
    "model": "Answers come from the routed provider model, which also checks each answer.",
}


def regressions(report: dict[str, Any], baseline: dict[str, Any] | None) -> list[str]:
    if not baseline:
        return []
    before = set(baseline["totals"]["passed_every_trial"])
    now = set(report["totals"]["passed_every_trial"])
    return sorted(before - now)


def render_markdown(report: dict[str, Any], regressed: list[str]) -> str:
    totals = report["totals"]
    lines = [
        f"# {report['warehouse']['title']} evaluation",
        "",
        SEAT_NOTES[report["seat"]],
        *(["The answer check is played by a cell matcher, so wording is not judged by a second model."] if report["seat"] != "model" else []),
        "",
        f"Commit {report['git_commit'] or 'unknown'} · {report['created_at']} · warehouse seed {report['warehouse']['seed']} "
        f"({report['warehouse']['fingerprint'][:12]}) · {report['trials_per_case']} trials per case",
        "",
        f"**pass^{report['trials_per_case']} {totals['pass_hat_k']:.0%}** ({len(totals['passed_every_trial'])} of {totals['cases']} cases passed every trial) · "
        f"pass@{report['trials_per_case']} {totals['pass_at_k']:.0%} · trials passed {totals['trial_pass_rate']:.0%} · flaky: {', '.join(totals['flaky']) or 'none'}",
        "",
        f"Tokens {totals['tokens']} · cost ${totals['cost_usd']} · per passed trial ${totals['cost_per_passed_trial_usd'] or 'n/a'} · p95 latency {totals['latency_p95_s']}s",
        "",
        *(
            [
                f"Reworded questions: {report['wordings']['reworded']['pass_hat_k']:.0%} pass^k over {report['wordings']['reworded']['cases']} rewordings "
                f"of {report['wordings']['groups']} questions · answer changes with the wording: {', '.join(report['wordings']['unsteady']) or 'none'}",
                "",
            ]
            if report["wordings"]["groups"]
            else []
        ),
        *(
            [
                f"Replayed {report['replay']['calls']} recorded replies from {report['replay']['recording']} · requests that changed since the recording: "
                f"{len(report['replay']['changed_requests'])} · recorded replies not asked for: {report['replay']['unused_replies']}",
                *(
                    f"- {change['role']} call {change['call'] + 1} on “{change['question']}”: {', '.join(change['changed'])} changed"
                    for change in report["replay"]["changed_requests"][:MAX_LISTED_CHANGES]
                ),
                "",
            ]
            if report.get("replay")
            else []
        ),
        *(f"**Regression:** {case} passed every trial in the baseline and no longer does." for case in regressed),
        *([""] if regressed else []),
        "| Trap | Cases | pass^k | pass@k |",
        "|---|---|---|---|",
        *(f"| {trap} | {rates['cases']} | {rates['pass_hat_k']:.0%} | {rates['pass_at_k']:.0%} |" for trap, rates in report["traps"].items()),
        "",
        "| Case | Trial | Result | Queries | Model calls | Reasons |",
        "|---|---|---|---|---|---|",
    ]
    for record in report["results"]:
        reasons = "; ".join(record["reasons"]).replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {record['case_id']} | {record['trial']} | {'pass' if record['passed'] else 'FAIL'} | {record['queries']} | {record['model_calls']} | {reasons} |"
        )
    return "\n".join(lines) + "\n"


def _seat(args: argparse.Namespace, plays: dict[str, Play]) -> Seat | None:
    if args.seat == "model":
        if args.record:
            raise SystemExit("--record works with the scripted and bridge seats")
        return None
    if args.seat == "bridge" and args.bridge is None:
        raise SystemExit("--bridge needs a folder for the seat's asks and answers")
    seat = BridgeSeat(args.bridge) if args.seat == "bridge" else ScriptedSeat(plays)
    return RecordingSeat(seat, args.record) if args.record else seat


@contextmanager
def patient_runs(seconds: int) -> Iterator[None]:
    names = vars(supervisor)
    original = names["limits_for"]

    def slower(mode: Any, *, clarified: bool = False) -> RunBudgetLimits:
        limits: RunBudgetLimits = original(mode, clarified=clarified)
        return replace(limits, active_seconds=seconds)

    names["limits_for"] = slower
    try:
        yield
    finally:
        names["limits_for"] = original


def seated_app(seat: Seat | None, artifact_root: Path) -> FastAPI:
    from app.api.main import create_app
    from app.bootstrap.container import build_container

    container = build_container(artifact_root=str(artifact_root))
    if seat is not None:
        container.providers.register(seat)
        container.routing_service._api_keys[PLAYER_PROVIDER] = "evaluation-seat"
    return create_app(container)


def _client(seat: Seat | None, folder: Path) -> TestClient:
    return TestClient(seated_app(seat, folder / "artifacts"))


def route_model(client: TestClient, model: str) -> None:
    url = f"{BASE}/routing"
    policy = client.get(url).json()
    routed = []
    for role in policy["role_routes"]:
        res = client.put(url, json={"expected_version": policy["policy_version"], "role_routes": {role: [model]}})
        if res.status_code == 200:
            policy = res.json()
            routed.append(role)
    if not routed:
        raise SystemExit(f"Model {model!r} is not enabled for any role")


def _answer(args: argparse.Namespace, seat: Seat | None, warehouse: Warehouse, cases: tuple[Case, ...]) -> list[TrialRecord]:
    if not cases:
        return []
    with ExitStack() as stack:
        if args.seat == "bridge":
            stack.enter_context(patient_runs(BRIDGE_ACTIVE_SECONDS))
        td = stack.enter_context(tempfile.TemporaryDirectory())
        if args.live and seat is not None:
            seat = LiveSeat(seat, frozenset(warehouse.tables))
        client = stack.enter_context(_client(seat, Path(td)))
        if args.seat == "model" and args.model:
            route_model(client, args.model)
        return run_suite(client, warehouse, cases, Path(td), args.trials, args.parallel, args.live)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.evaluation", description="Run the trap-warehouse cases and grade every trial.")
    parser.add_argument("--seat", choices=SEATS, default="scripted", help="Who answers in the model's seat")
    parser.add_argument("--bridge", type=Path, help="Folder where the bridge seat writes asks and reads answers")
    parser.add_argument("--record", type=Path, help="Write every reply of the scripted or bridge seat to this JSONL file, to replay later")
    parser.add_argument("--replay", type=Path, nargs="+", help="Recordings that the replay seat answers from, each replayed on its own with the cases it recorded")
    parser.add_argument("--model", help="Model id from config/models.yaml to route every role to in the model seat; default is the workspace routing")
    parser.add_argument("--only", nargs="*", help="Case ids to run")
    parser.add_argument("--trials", type=int, default=TRIALS)
    parser.add_argument("--parallel", type=int, default=1, help="Trials run at once; MAX_ACTIVE_RUNS must allow as many")
    parser.add_argument("--seed", type=int, help="Seed for the warehouse; default is the one its baseline was made with")
    parser.add_argument("--live", default="", help="PostgreSQL URL to write the warehouse to and question live, instead of importing it")
    parser.add_argument("--out", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--warehouse", choices=sorted(DATASETS), default="trap_warehouse", help="Which seeded warehouse to ask; subscriptions is held out from the plays the harness was tuned on")
    parser.add_argument("--baseline", type=Path, help="Baseline report; default eval/baselines/<warehouse>_<seat>.json")
    parser.add_argument("--update-baseline", action="store_true", help="Save the report as the new baseline unless it regressed")
    args = parser.parse_args(argv)

    dataset = DATASETS[args.warehouse]
    warehouse = dataset.build(dataset.seed if args.seed is None else args.seed)
    every_case = dataset.cases(warehouse)
    cases = tuple(case for case in every_case if not args.only or case.case_id in args.only)
    if not cases:
        parser.error("No case matches --only")
    if args.seat == "replay":
        if not args.replay or not all(path.exists() for path in args.replay):
            raise SystemExit("--replay needs recordings made with --record")
        replays = [ReplaySeat(path) for path in args.replay]
        records = [record for replay in replays for record in _answer(args, replay, warehouse, tuple(c for c in cases if c.case_id in replay.cases))]
    else:
        if args.record:
            args.record.parent.mkdir(parents=True, exist_ok=True)
            args.record.write_text(json.dumps({"cases": [case.case_id for case in cases]}) + "\n", encoding="utf-8")
        records = _answer(args, _seat(args, dataset.plays(every_case)), warehouse, cases)
    report = build_report(warehouse, cases, records, args.seat, args.trials)
    if args.seat == "replay":
        report["replay"] = merged_summary(replays)
    baseline_path = args.baseline or DEFAULT_BASELINE_DIR / f"{args.warehouse}_{args.seat}.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else None
    regressed = regressions(report, baseline)
    markdown = render_markdown(report, regressed)
    args.out.mkdir(parents=True, exist_ok=True)
    name = f"{args.warehouse}_{args.seat}_{report['created_at'].replace(':', '').replace('-', '').replace('+0000', 'Z')}"
    (args.out / f"{name}.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    (args.out / f"{name}.md").write_text(markdown, encoding="utf-8")
    if args.update_baseline and not regressed:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        kept = {key: report[key] for key in ("created_at", "git_commit", "seat", "trials_per_case", "warehouse", "totals", "traps")}
        baseline_path.write_text(json.dumps(kept, indent=2, default=str) + "\n", encoding="utf-8")
    sys.stdout.write(markdown)
    return 1 if regressed else 0
