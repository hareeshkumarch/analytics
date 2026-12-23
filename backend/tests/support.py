import json
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import pyarrow as pa
import pyarrow.ipc as pa_ipc

from app.adapters.orchestration.structured_schemas import ANSWER_CHECK_SCHEMA
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget, cell_number
from app.application.services.charts import build_answer_charts, chart_from_dict
from app.domain.models import Answer
from app.domain.providers import ModelProfile


def _result_blocks(prompt: str) -> list[tuple[str, str]]:
    blocks = []
    for piece in prompt.split('<result id="')[1:]:
        name, _, rest = piece.partition('">\n')
        body, closed, _ = rest.partition("\n</result>")
        if closed and name[:1] == "E" and name[1:].isdecimal():
            blocks.append((name, body))
    return blocks


def _number_marks(prompt: str) -> list[tuple[str, str]]:
    marks = []
    for piece in prompt.split("[#")[1:]:
        position, colon, rest = piece.partition(": ")
        text, closed, _ = rest.partition("]")
        if colon and closed and text and position.isdecimal():
            marks.append((position, text))
    return marks


def _numbered_lines(text: str, lead: str, after: str) -> list[str]:
    numbers = []
    for line in text.splitlines():
        number, found, _ = line[len(lead) :].partition(after) if line.startswith(lead) else ("", "", "")
        if found and number.isdecimal():
            numbers.append(number)
    return numbers


def _listed_cells(prompt: str) -> dict[Decimal, str]:
    cells: dict[Decimal, str] = {}
    for name, block in _result_blocks(prompt):
        lines = dict(line.split(" ", 1) for line in block.splitlines())
        for row in (key for key in lines if key[1:].isdecimal()):
            for column, value in zip(json.loads(lines["columns:"]), json.loads(lines[row])):
                if (number := cell_number(value)) is not None:
                    cells.setdefault(number, f"{name}.{row}.{column}")
    return cells


def check_report(prompt: str, **changes: Any) -> dict[str, Any]:
    cells = _listed_cells(prompt)
    numbers = []
    for position, text in _number_marks(prompt):
        try:
            cell = cells.get(Decimal(text.replace(",", "")))
        except InvalidOperation:
            cell = None
        found = {"source": "cell", "cells": [cell]} if cell else {"source": "nothing", "cells": []}
        numbers.append({"number": int(position), **found, "baseline": [], "power_of_ten": 0, "percent": False, "reads": "value"})
    return {
        "numbers": numbers,
        "passages": [{"passage": int(n), "verdict": "right", "problem": ""} for n in _numbered_lines(prompt, "S", ": ")],
        "answered": "fully",
        "missing": "",
        "criteria": [{"criterion": int(n), "met": True} for n in _numbered_lines(prompt.partition("<criteria>")[2], "", ". ")],
        "follow_ups": [],
        **changes,
    }


def played_check(request: ModelRequest, model_profile: ModelProfile, **changes: Any) -> ModelResponse | None:
    if request.structured_schema != ANSWER_CHECK_SCHEMA:
        return None
    report = check_report(str(request.messages[-1]["content"]), **changes)
    return ModelResponse(model_profile.provider_id, model_profile.model_id, text="", structured_output=report, input_tokens=5, output_tokens=5)


async def _never_start(_run: dict[str, Any]) -> None:
    return None


def hold_runs_in_queue(app: Any) -> Any:
    app.state.api_context.execute_run_record = _never_start
    return app


def publish_tables(container: Any, tables: dict[str, pa.Table], **snapshot: Any) -> dict[str, Any]:
    job = f"job_{uuid.uuid4().hex[:10]}"
    details = []
    for name, table in tables.items():
        sink = pa.BufferOutputStream()
        with pa_ipc.new_stream(sink, table.schema) as writer:
            writer.write_table(table)
        staged = container.artifacts.stage_bytes(job, f"{name}.arrow", sink.getvalue().to_pybytes(), "application/octet-stream")
        container.artifacts.publish_staged(job, staged, f"{job}__{name}")
        columns = [
            {"name": f.name, "type": str(f.type), "nullable": True, **({"currency": "INR"} if pa.types.is_decimal(f.type) else {})}
            for f in table.schema
        ]
        details.append({"name": name, "row_count": table.num_rows, "columns": columns})
    return {
        "snapshot_id": f"snap_{job}",
        "source_id": "src_orders",
        "table_artifacts": {name: f"{job}__{name}" for name in tables},
        "table_details": details,
        **snapshot,
    }


def answer_from(
    engine: Any,
    snapshot: dict[str, Any],
    question: str,
    calls: list[dict[str, Any]],
    markdown: str,
    *,
    asked_at: str,
    semantics: dict[str, Any] | None = None,
    business_timezone: str = "UTC",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """In `markdown`, {0} cites the first query and {0:revenue|2|,.2f} is its revenue column in row 2."""
    box = AnalyticsToolbox(
        engine=engine, snapshot=snapshot, semantics=semantics, budget=ToolBudget(40, 40), business_timezone=business_timezone
    )
    evidence: list[dict[str, Any]] = []
    for call in calls:
        arguments = json.loads(json.dumps(call))
        for value in arguments.get("values") or []:
            value["evidence_id"] = evidence[value["evidence_id"]]["evidence_id"]
        tool = "calculate" if "values" in arguments else "run_query_ir"
        outcome = box.execute(ToolCallResult("c", tool, arguments))
        assert outcome.evidence is not None, outcome.content
        evidence.append(outcome.evidence)
    text = markdown.format(*(_Cited(item) for item in evidence))
    charts = build_answer_charts(evidence, {item["evidence_id"] for item in evidence if item["evidence_id"] in text})
    run = {
        "run_id": f"run_{uuid.uuid4().hex[:10]}",
        "question": question,
        "created_at": asked_at,
        "answer": {"summary_markdown": text, "claims": [], "charts": [asdict(chart) for chart in charts]},
    }
    return run, evidence


def save_answered_run(
    app: Any, snapshot_id: str, question: str, calls: list[dict[str, Any]], markdown: str, *, workspace_id: str = "ws1", conversation_id: str = ""
) -> str:
    """Store a finished run in the app's database the way an investigation does, without calling a model."""
    context = app.state.api_context
    snapshot, semantics = context.snapshot_record(snapshot_id), context.semantics_for(snapshot_id)
    now = datetime.now(timezone.utc)
    run, evidence = answer_from(
        context.get_query_engine(), snapshot, question, calls, markdown, asked_at=now.isoformat(), semantics=semantics
    )
    run_id, definitions = run["run_id"], semantics.get("semantic_version_id")
    app.state.repo_runs.create_run(
        run_id=run_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id or f"conv_{run_id}",
        mode="quick",
        status="completed",
        question=question,
        snapshot_id=snapshot_id,
        semantic_version_id=definitions,
    )
    for item in evidence:
        app.state.repo_evidence.save(run_id, workspace_id, item)
    app.state.repo_runs.save_answer(
        Answer(
            answer_id=f"ans_{run_id}",
            run_id=run_id,
            summary_markdown=run["answer"]["summary_markdown"],
            claims=(),
            charts=tuple(chart_from_dict(chart) for chart in run["answer"]["charts"]),
            limitations=(),
            snapshot_id=snapshot_id,
            semantic_version_id=definitions,
            created_at=now,
        )
    )
    return run_id


class _Cited:
    def __init__(self, evidence: dict[str, Any]) -> None:
        self._evidence = evidence

    def __format__(self, spec: str) -> str:
        if not spec:
            return f"[{self._evidence['evidence_id']}]"
        column, row, style = spec.split("|")
        return format(float(self._evidence["rows"][int(row)][self._evidence["columns"].index(column)]), style)
