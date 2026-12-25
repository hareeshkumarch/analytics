import argparse
import json
import tempfile
from datetime import date
from pathlib import Path
from time import perf_counter_ns
from typing import Any

import pyarrow as pa
import yaml

from app.adapters.query.result_cache import SingleFlightCache
from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.providers import ToolCallResult
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.bootstrap.container import build_container
from app.domain.limits import ERROR_DETAIL_CHARS
from app.domain.query_ir import SUPPORTED_KEYS
from app.evaluation.case_types import ResultTable
from app.evaluation.cases import build_cases
from app.evaluation.grading import table_matches
from app.evaluation.plays import scripted_plays
from app.evaluation.warehouse import SEED, build_warehouse
from app.evaluation.latency import (
    MILLISECOND_PRECISION,
    NANOSECONDS_PER_MILLISECOND,
    P50,
    P95,
    percentiles,
)
from tests.support import publish_tables

CATALOG = Path(__file__).with_name("skills.yaml")


def small_tables() -> dict[str, pa.Table]:
    return {
        "ledger": pa.table(
            {
                "id": list("ABCDEF"),
                "amount": [10, 20, 30, 10, 10, 80],
                "region": ["North", "North", "South", "North", "North", "South"],
                "day": [date(2026, 1, 31)] * 3 + [date(2026, 2, 1)] * 2 + [date(2026, 2, 28)],
            }
        ),
        "receipts": pa.table({"id": list("ABCDEG"), "amount": [10, 20, 30, 10, 9, 40]}),
        "pulses": pa.table(
            {"day": [date(2026, 1, d) for d in range(1, 14)], "amount": [10] * 12 + [100]}
        ),
    }


def matches(
    expected: ResultTable | list[dict[str, Any]], spec: dict[str, Any], evidence: dict[str, Any]
) -> bool:
    if isinstance(expected, ResultTable):
        return table_matches(expected, evidence["columns"], evidence["rows"])
    rows = [dict(zip(evidence["columns"], row, strict=True)) for row in evidence["rows"]]
    if len(rows) != spec.get("rows", len(expected)):
        return False
    for wanted in expected:
        for i, row in enumerate(rows):
            if wanted.items() <= row.items():
                rows.pop(i)
                break
        else:
            return False
    return True


def probe(samples: int) -> dict[str, Any]:
    if samples < 1:
        raise ValueError("Use at least one sample per operation")
    catalog = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    if set(catalog) != set(SUPPORTED_KEYS):
        raise ValueError(f"Skill coverage changed: {sorted(set(SUPPORTED_KEYS) ^ set(catalog))}")
    warehouse = build_warehouse(SEED)
    cases = build_cases(warehouse)
    plays = scripted_plays(cases)
    by_id = {case.case_id: case for case in cases}
    results = []
    with tempfile.TemporaryDirectory() as root:
        container = build_container(artifact_root=root)
        snapshot = publish_tables(container, {**warehouse.tables, **small_tables()})
        engine = SnapshotQueryEngine(
            container.artifacts, SqlGlotQueryCompiler(), result_cache=SingleFlightCache()
        )
        for operation, spec in catalog.items():
            if "case" in spec:
                case = by_id[spec["case"]]
                (step,) = plays[case.question].rounds
                ((tool, query),) = step([])
                if tool != "run_query_ir" or not isinstance(case.expect, ResultTable):
                    raise ValueError(f"{operation} needs a one-query reference case")
                expected = case.expect
            else:
                query = {"operation": operation, "purpose": spec["check"], **spec["query"]}
                expected = spec["expected"]
            if query["operation"] != operation:
                raise ValueError(f"Mismatched play for {operation}")
            timings: dict[str, list[float]] = {"miss": [], "hit": []}
            failures = []
            for repeat in range(samples):
                semantics = {"semantic_version_id": f"sem_{repeat}", "approved": True}
                budget = ToolBudget(max_invocations=len(timings), max_analytical=len(timings))
                box = AnalyticsToolbox(engine, snapshot, semantics, budget)
                for state in timings:
                    call = ToolCallResult(f"{operation}_{repeat}_{state}", "run_query_ir", query)
                    start = perf_counter_ns()
                    outcome = box.execute(call)
                    timings[state].append((perf_counter_ns() - start) / NANOSECONDS_PER_MILLISECOND)
                    evidence = outcome.evidence
                    if outcome.is_error or not evidence:
                        failures.append(outcome.content[:ERROR_DETAIL_CHARS])
                        continue
                    if evidence["cache_hit"] != (state == "hit"):
                        failures.append("Unexpected result cache state")
                    if not matches(expected, spec, evidence):
                        failures.append(f"Reference mismatch in {evidence['columns']}")
                    if spec.get("withheld") and (
                        not evidence["rows_withheld"] or json.loads(outcome.content).get("rows")
                    ):
                        failures.append("A detail row reached the model")
            results.append(
                {
                    "operation": operation,
                    "source": spec.get("case", "small_tables"),
                    "passed": not failures,
                    "problems": sorted(set(failures)),
                    "milliseconds": {
                        state: {
                            key: round(value, MILLISECOND_PRECISION)
                            for key, value in percentiles(values, P50, P95).items()
                        }
                        for state, values in timings.items()
                    },
                }
            )
    return {"seed": SEED, "samples_per_cache_state": samples, "skills": results}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Test every QueryIR operation with synthetic data and time tool calls."
    )
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = probe(args.samples)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for row in report["skills"]:
        print(row["operation"], row["problems"] or row["milliseconds"])
    return int(any(not row["passed"] for row in report["skills"]))


if __name__ == "__main__":
    raise SystemExit(main())
