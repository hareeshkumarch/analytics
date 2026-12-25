import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.adapters.orchestration.tool_manifest import ALLOWED_ANALYTICAL_TOOLS
from app.application.services.query_guide import OPERATIONS
from app.domain.query_ir import SUPPORTED_KEYS
from app.evaluation.latency import P50, P95, P99, percentiles
from eval.harness.probe import CATALOG, matches
from eval.harness.report import collect, summarize
from eval.harness.score import Trace, check, load_pack, score


def metric_trace() -> dict:
    return {
        "case_id": "M01",
        "trial": 1,
        "steps": [
            {"route": "metric", "queries": 1, "model_attempts": 0, "source_reads": 1, "tools": []}
        ],
        "events": [
            "router.rules",
            "rights.checked",
            "verify.pass",
            "render",
            "guard.pass",
            "deliver",
        ],
        "end": "answer",
        "observed": {"amount": "160", "unit": "INR", "semantic": "v1"},
        "violations": [],
        "elapsed_ms": 123.5,
    }


def problems(raw: dict) -> list[str]:
    profiles, cases = load_pack()
    return check(cases[raw["case_id"]], Trace.model_validate(raw), profiles)


def test_skill_and_tool_coverage_tracks_the_application() -> None:
    profiles, cases = load_pack()
    assert (
        set(yaml.safe_load(Path(CATALOG).read_text(encoding="utf-8")))
        == set(SUPPORTED_KEYS)
        == set(OPERATIONS)
    )
    assert {
        tool for profile in profiles.values() for tool in profile.tools
    } == ALLOWED_ANALYTICAL_TOOLS
    assert {case.end for case in cases.values()} == {
        "reject",
        "answer",
        "ask",
        "reply",
        "preview",
        "publish",
        "stop",
        "cancel",
    }


def test_named_cells_require_matching_rows_and_preserve_duplicates() -> None:
    evidence = {"columns": ["name", "amount"], "rows": [["North", 50], ["South", 110]]}
    assert matches([{"name": "South", "amount": 110}], {"rows": 2}, evidence)
    assert not matches([{"name": "North", "amount": 110}], {"rows": 2}, evidence)
    assert not matches([{"name": "North"}, {"name": "North"}], {}, evidence)


def test_score_refuses_missing_or_duplicate_results() -> None:
    trace = Trace.model_validate(metric_trace())
    assert not problems(metric_trace())
    result = score([trace], 1)
    assert not result["contract_passed"]
    assert ("Q01", 1) in result["missing"]
    with pytest.raises(ValueError):
        score([trace, trace], 1)
    with pytest.raises(ValidationError):
        Trace.model_validate({**metric_trace(), "elapsed_ms": float("nan")})


@pytest.mark.parametrize("key", ["queries", "source_reads", "model_attempts", "tools"])
def test_metric_cannot_use_agent_or_exceed_limits(key: str) -> None:
    profiles, _ = load_pack()
    trace = metric_trace()
    trace["steps"][0][key] = (
        ["remember"] if key == "tools" else getattr(profiles["metric"], key) + 1
    )
    assert problems(trace)


def test_fact_order_and_deadline_fail_independently() -> None:
    profiles, _ = load_pack()
    trace = metric_trace()
    trace["events"].insert(0, "deliver")
    trace["observed"]["amount"] = "161"
    trace["elapsed_ms"] = profiles["metric"].deadline_ms + 1
    assert set(problems(trace)) == {"fact amount", "public output order", "deadline"}


def test_cache_hits_need_current_access_and_observed_counters() -> None:
    trace = metric_trace()
    trace["case_id"] = "M02"
    trace["events"][:2] = ["cache.hit", "rights.checked"]
    trace["observed"]["source_reads"] = 0
    assert set(problems(trace)) == {"fact source_reads", "scenario events", "cache access order"}


def test_cache_hit_before_permission_cannot_be_hidden_by_later_events() -> None:
    trace = metric_trace()
    trace["case_id"] = "M02"
    trace["steps"][0]["source_reads"] = 0
    trace["events"][:2] = ["rights.checked", "cache.hit"]
    assert not problems(trace)
    trace["events"].insert(0, "cache.hit")
    assert problems(trace) == ["cache access order"]
    trace["events"] = [
        "verify.pass",
        "render",
        "guard.pass",
        "deliver",
        "rights.checked",
        "cache.hit",
    ]
    assert problems(trace) == ["missing metric access check"]


def test_denial_blocks_release_even_after_a_successful_check() -> None:
    trace = metric_trace()
    trace["events"].insert(trace["events"].index("deliver"), "rights.denied")
    assert problems(trace) == ["release after access denial"]


def test_escalation_counts_previous_queries() -> None:
    profiles, _ = load_pack()
    trace = metric_trace()
    trace["case_id"] = "A03"
    trace["events"][:1] = ["verify.escalate"]
    trace["steps"][0]["route"] = "query"
    trace["steps"].append(
        {
            "route": "analyst",
            "queries": profiles["analyst"].queries,
            "source_reads": 0,
            "tools": [],
            "model_attempts": 0,
        }
    )
    trace["observed"] = {"prior_evidence_reused": True, "budget_reset": False}
    assert problems(trace) == ["queries budget"]


def test_no_commit_before_approval_and_no_delivery_after_block() -> None:
    trace = metric_trace()
    trace.update(
        case_id="B02",
        end="publish",
        ack_ms=12,
        observed={"dashboard_writes": 1, "duplicate_cards": 0},
    )
    trace["steps"][0]["route"] = "dashboard"
    trace["events"][:1] = ["cards.tested"]
    trace["events"][-1:] = ["approval.checked", "dashboard.committed", "deliver"]
    assert not problems(trace)
    trace["events"].remove("approval.checked")
    assert "public output order" in problems(trace)
    trace.update(case_id="Q06", end="stop", observed={"reason": "unsupported_number"})
    trace["steps"][0]["route"] = "query"
    trace["events"] = ["verify.pass", "render", "guard.block", "deliver"]
    assert problems(trace) == ["output after stop"]


def test_streaming_and_independent_review_order() -> None:
    trace = metric_trace()
    trace["events"].insert(0, "answer.delta")
    assert problems(trace) == ["unguarded public event"]
    trace.update(
        case_id="D01", ack_ms=10, observed={"review": "verified", "independent_review": True}
    )
    trace["steps"][0]["route"] = "deep"
    trace["events"][:3] = ["enqueued", "plan.ready"]
    trace["events"].append("reviewer.query")
    assert problems(trace) == ["missing reviewer evidence"]
    trace["events"].insert(2, trace["events"].pop())
    assert not problems(trace)


def suite_report() -> dict:
    return {
        "report_schema_version": 3,
        "seat": "replay",
        "warehouse": {"title": "test"},
        "prompt_versions": {},
        "created_at": "2026-12-24",
        "cases": ["a", "b"],
        "trials_per_case": 1,
        "results": [
            {
                "case_id": "a",
                "trial": 1,
                "latency_s": value,
                "passed": True,
                "run_ids": ["run"],
                "queries": 1,
                "model_calls": 1,
            }
            for value in (0.24, 0.05)
        ],
    }


def test_latency_uses_nearest_rank_for_small_samples() -> None:
    assert percentiles([7, 2, 5, 1], P50, P95, P99) == {"p50": 2, "p95": 7, "p99": 7}
    with pytest.raises(ValueError):
        percentiles([], P95)
    with pytest.raises(ValueError):
        percentiles([float("inf")], P95)


def test_summary_counts_coverage_separately_from_trials() -> None:
    report = suite_report()
    summary = summarize(report, "snapshot")
    assert summary["latency_ms"] == {"p50": 50, "p95": 240, "p99": 240}
    assert summary["missing_cases"] == ["b"]
    assert summary["trials"] == summary["passed"] == 2
    assert summary["repeated_case_trials"] == summary["missing_case_trials"] == 1
    report["results"][0]["latency_s"] = -1
    with pytest.raises(ValueError):
        summarize(report, "snapshot")


def test_summary_keeps_sources_separate_and_rejects_duplicate_suites(tmp_path: Path) -> None:
    payload = json.dumps(suite_report())
    (tmp_path / "skill-probe.json").write_text("{}", encoding="utf-8")
    (tmp_path / "postgres").mkdir()
    for folder in (tmp_path, tmp_path / "postgres"):
        (folder / "trial.json").write_text(payload, encoding="utf-8")
    (tmp_path / "unrelated.json").write_text("[]", encoding="utf-8")
    summary = collect(tmp_path, "test")
    assert {suite["source"] for suite in summary["suites"]} == {"snapshot", "postgres"}
    (tmp_path / "test_20261224T020000Z.json").write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError):
        collect(tmp_path, "test")
