import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, TypeAdapter

from app.adapters.orchestration.tool_manifest import ALLOWED_ANALYTICAL_TOOLS
from app.evaluation.latency import p95

ROOT = Path(__file__).parent
STOPS = {"stop", "reject", "cancel"}
COUNTERS = ("model_attempts", "queries", "source_reads", "tool_calls")
ROUTES = {"metric", "query", "analyst", "deep", "dashboard", "ask", "reply", "reject"}
Facts = dict[str, str | int | bool]
Ending = Literal["answer", "reply", "ask", "preview", "publish", "cancel", "reject", "stop"]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Profile(Record):
    p95_ms: PositiveInt
    deadline_ms: PositiveInt
    ack_p95_ms: PositiveInt | None = None
    model_attempts: NonNegativeInt
    queries: NonNegativeInt
    source_reads: NonNegativeInt
    tool_calls: NonNegativeInt
    tools: list[str]


class Policy(Record):
    version: Literal[1]
    routes: dict[str, Profile]


class Scenario(Record):
    id: str
    setup: str
    request: str
    path: list[str] = Field(min_length=1)
    end: Ending
    events: list[str] = Field(default_factory=list)
    expect: Facts = Field(min_length=1)


class Step(Record):
    route: str
    model_attempts: NonNegativeInt
    queries: NonNegativeInt
    source_reads: NonNegativeInt
    tools: list[str]

    @property
    def tool_calls(self) -> int:
        return len(self.tools)


class Trace(Record):
    case_id: str
    trial: PositiveInt
    steps: list[Step] = Field(min_length=1)
    end: Ending
    events: list[str]
    observed: Facts
    violations: list[str]
    elapsed_ms: float = Field(gt=0)
    ack_ms: float | None = Field(default=None, ge=0)


def load_pack() -> tuple[dict[str, Profile], dict[str, Scenario]]:
    policy = Policy.model_validate(
        yaml.safe_load((ROOT / "profiles.yaml").read_text(encoding="utf-8"))
    )
    inputs: list[Scenario] = TypeAdapter(list[Scenario]).validate_python(
        yaml.safe_load((ROOT / "scenarios.yaml").read_text(encoding="utf-8"))
    )
    scenarios = {case.id: case for case in inputs}
    if len(scenarios) != len(inputs) or not all(
        case.id and case.setup and case.request for case in inputs
    ):
        raise ValueError("Invalid or duplicate scenario")
    covered = {route for case in inputs for route in case.path}
    if set(policy.routes) != ROUTES or covered != ROUTES:
        raise ValueError("Route coverage differs from the architecture")
    for name, profile in policy.routes.items():
        if profile.p95_ms > profile.deadline_ms or set(profile.tools) - ALLOWED_ANALYTICAL_TOOLS:
            raise ValueError(f"Invalid budget or unknown tool in {name}")
    return policy.routes, scenarios


def in_order(events: list[str], required: list[str]) -> bool:
    remaining = iter(events)
    return all(marker in remaining for marker in required)


def _usage(steps: list[Step], profiles: dict[str, Profile]) -> tuple[Counter[str], list[str]]:
    spent: Counter[str] = Counter()
    errors = []
    for step in steps:
        if step.route not in profiles:
            errors.append("unknown route")
            continue
        profile = profiles[step.route]
        if set(step.tools) - set(profile.tools):
            errors.append("tool policy")
        for key in COUNTERS:
            spent[key] += getattr(step, key)
            if spent[key] > getattr(profile, key):
                errors.append(f"{key} budget")
    return spent, errors


def _access_errors(case: Scenario, events: list[str]) -> list[str]:
    authorized = False
    verified = False
    for event in events:
        if event == "rights.checked":
            authorized = True
        elif event == "rights.denied":
            if case.end not in STOPS:
                return ["release after access denial"]
            authorized = False
        elif event in {"cache.hit", "cache.miss"}:
            if not authorized or verified:
                return ["cache access order"]
        elif event == "verify.pass":
            if case.path[-1] == "metric" and not authorized:
                return ["missing metric access check"]
            verified = True
    return []


def _release_errors(case: Scenario, events: list[str]) -> list[str]:
    errors = []
    stopped = case.end in STOPS
    guarded = False
    for event in events:
        if event in {"guard.pass", "guard.block"}:
            guarded = event == "guard.pass"
        elif event in {"answer.delta", "tool.result", "result.released"} and (
            stopped or not guarded
        ):
            errors.append("unguarded public event")
            break
    if stopped:
        if set(events) & {"deliver", "dashboard.committed", "pause"}:
            errors.append("output after stop")
        return errors

    required = []
    if case.end in {"answer", "preview", "publish"}:
        required.extend(["verify.pass", "render"])
    required.append("guard.pass")
    if case.end == "publish":
        required.extend(["approval.checked", "dashboard.committed"])
    required.append("pause" if case.end == "ask" else "deliver")
    markers = {*required, "pause", "deliver", "dashboard.committed", "guard.block"}
    if [event for event in events if event in markers] != required:
        errors.append("public output order")
    return errors


def check(case: Scenario, trace: Trace, profiles: dict[str, Profile]) -> list[str]:
    errors = list(trace.violations)
    if [step.route for step in trace.steps] != case.path:
        errors.append("route")
    if trace.end != case.end:
        errors.append("ending")
    if not in_order(trace.events, case.events):
        errors.append("scenario events")
    spent, usage_errors = _usage(trace.steps, profiles)
    errors.extend(usage_errors)
    route = case.path[-1]
    target = profiles[route]
    if trace.elapsed_ms > target.deadline_ms:
        errors.append("deadline")
    if target.ack_p95_ms and (trace.ack_ms is None or trace.ack_ms > trace.elapsed_ms):
        errors.append("missing or invalid background acknowledgement")
    if case.end == "answer" and not spent["queries"]:
        errors.append("missing analytical query")
    if (
        case.end == "answer"
        and route == "deep"
        and not in_order(trace.events, ["reviewer.query", "verify.pass"])
    ):
        errors.append("missing reviewer evidence")
    if (
        route == "dashboard"
        and case.end in {"preview", "publish", "answer"}
        and not in_order(trace.events, ["cards.tested", "verify.pass"])
    ):
        errors.append("missing card tests before verification")
    errors.extend(_access_errors(case, trace.events))
    errors.extend(_release_errors(case, trace.events))
    facts = {**trace.observed, **{key: spent[key] for key in COUNTERS}}
    for key, value in case.expect.items():
        if type(facts.get(key)) is not type(value) or facts.get(key) != value:
            errors.append(f"fact {key}")
    return errors


def score(traces: list[Trace], trials: int) -> dict[str, object]:
    profiles, scenarios = load_pack()
    if trials < 1:
        raise ValueError("At least one trial is required")
    missing = {(case, n) for case in scenarios for n in range(1, trials + 1)}
    failures = []
    times: dict[str, list[float]] = defaultdict(list)
    acknowledgements: dict[str, list[float]] = defaultdict(list)
    for trace in traces:
        key = (trace.case_id, trace.trial)
        if key not in missing:
            raise ValueError(f"Duplicate or unexpected result {key}")
        missing.remove(key)
        case = scenarios[trace.case_id]
        errors = check(case, trace, profiles)
        if errors:
            failures.append({"case": trace.case_id, "trial": trace.trial, "errors": errors})
        if case.end not in STOPS and len(case.path) == 1:
            route = case.path[0]
            times[route].append(trace.elapsed_ms)
            if trace.ack_ms is not None and profiles[route].ack_p95_ms is not None:
                acknowledgements[route].append(trace.ack_ms)
    latency = []
    for metric, data in (("p95_ms", times), ("ack_p95_ms", acknowledgements)):
        for route, values in sorted(data.items()):
            target = getattr(profiles[route], metric)
            value = p95(values)
            latency.append(
                {
                    "route": route,
                    "metric": metric,
                    "n": len(values),
                    "value": value,
                    "target": target,
                    "over": value > target,
                }
            )
    return {
        "contract_passed": not failures and not missing,
        "expected": len(scenarios) * trials,
        "received": len(traces),
        "missing": sorted(missing),
        "failures": failures,
        "latency_diagnostics": latency,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check the proposed harness pack or grade a complete JSONL trace set."
    )
    parser.add_argument("--traces", type=Path)
    parser.add_argument("--trials", type=int, default=1)
    args = parser.parse_args()
    if not args.traces:
        profiles, scenarios = load_pack()
        print(
            f"Validated {len(scenarios)} scenario definitions and {len(profiles)} profiles. No traces graded."
        )
        return 0
    traces = [
        Trace.model_validate_json(line)
        for line in args.traces.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    report = score(traces, args.trials)
    print(json.dumps(report, indent=2))
    return int(not report["contract_passed"])


if __name__ == "__main__":
    raise SystemExit(main())
