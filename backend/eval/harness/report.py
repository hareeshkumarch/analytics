import argparse
from collections import Counter
import json
import os
from pathlib import Path
from typing import Any

from app.evaluation.latency import MILLISECONDS_PER_SECOND, P50, P95, P99, percentiles
from app.evaluation.suite import REPORT_SCHEMA_VERSION


def summarize(report: dict[str, Any], source: str) -> dict[str, Any]:
    results = report["results"]
    if report["report_schema_version"] != REPORT_SCHEMA_VERSION or not results:
        raise ValueError(f"Expected a non-empty v{REPORT_SCHEMA_VERSION} trial report")
    times = [float(r["latency_s"]) for r in results]
    tested = {r["case_id"] for r in results}
    expected = set(report["cases"])
    if not tested <= expected:
        raise ValueError("Unknown case in trial data")
    replay = report.get("replay")
    counts = Counter((r["case_id"], r["trial"]) for r in results)
    summary = {
        "dataset": report["warehouse"]["title"],
        "source": source,
        "seat": report["seat"],
        "created_at": report["created_at"],
        "cases": len(tested),
        "trials": len(results),
        "passed": sum(r["passed"] for r in results),
        "failed_cases": sorted({r["case_id"] for r in results if not r["passed"]}),
        "missing_cases": sorted(expected - tested),
        "repeated_case_trials": sum(n - 1 for n in counts.values()),
        "missing_case_trials": sum(
            (case, trial) not in counts
            for case in expected
            for trial in range(1, report["trials_per_case"] + 1)
        ),
        "application_runs": sum(len(r["run_ids"]) for r in results),
        "latency_ms": {
            key: round(seconds * MILLISECONDS_PER_SECOND)
            for key, seconds in percentiles(times, P50, P95, P99).items()
        },
        "last_turn_query_counts": dict(sorted(Counter(r["queries"] for r in results).items())),
        "last_turn_model_call_counts": dict(
            sorted(Counter(r["model_calls"] for r in results).items())
        ),
    }
    if replay:
        changes = replay["changed_requests"]
        summary["replay"] = {
            "calls": replay["calls"],
            "changed_requests": len(changes),
            "changed_sections": dict(
                Counter(key for change in changes for key in change["changed"])
            ),
            "unused_replies": replay["unused_replies"],
        }
    return summary


def collect(root: Path, revision: str) -> dict[str, Any]:
    suites = []
    datasets: dict[str, Any] = {}
    prompts = None
    seen = set()
    files = (Path(folder, name) for folder, _, names in os.walk(root) for name in names)
    for path in sorted(file for file in files if file.suffix == ".json"):
        report = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(report, dict) or "report_schema_version" not in report:
            continue
        if path.parent not in {root, root / "postgres"}:
            raise ValueError(f"Expected a snapshot or postgres report with a known source: {path}")
        if report.get("git_commit") and report["git_commit"] != revision:
            raise ValueError(f"Revision mismatch in {path}")
        warehouse = report["warehouse"]
        source = "postgres" if path.parent != root else "snapshot"
        key = (warehouse["title"], source, report["seat"])
        if key in seen:
            raise ValueError(f"Duplicate suite in {path}")
        seen.add(key)
        if datasets.setdefault(warehouse["title"], warehouse) != warehouse:
            raise ValueError("Warehouse fixtures changed between reports")
        if prompts is not None and report["prompt_versions"] != prompts:
            raise ValueError("Prompt versions changed between reports")
        prompts = report["prompt_versions"]
        suites.append(summarize(report, source))
    if not suites:
        raise ValueError("No suite results found")
    skills = json.loads((root / "skill-probe.json").read_text(encoding="utf-8"))
    summary = {
        "revision": revision,
        "datasets": datasets,
        "prompt_versions": prompts,
        "suites": suites,
        "tool_probe": skills,
    }
    fault_path = root / "fault_injection.json"
    if fault_path.exists():
        clean, *faults = json.loads(fault_path.read_text(encoding="utf-8"))
        names = [f["fault"] for f in faults]
        if clean["fault"] != "none" or not names or len(set(names) - {"none"}) != len(names):
            raise ValueError("Expected a clean control and unique injected faults")
        summary["faults"] = {
            "clean_control": not clean["caught"],
            "injected": len(faults),
            "detected": sum(item["caught"] for item in faults),
            "missed": [item["fault"] for item in faults if not item["caught"]],
            "results": {
                item["fault"]: {
                    "failed_cases": item["failed_cases"],
                    "unflagged_probes": item["unflagged_probes"],
                }
                for item in [clean, *faults]
            },
        }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Summarize a single harness benchmark run without copying answer text."
    )
    parser.add_argument("folder", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = collect(args.folder, args.revision)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
