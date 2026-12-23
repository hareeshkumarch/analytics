import json
from typing import Any

from app.adapters.orchestration.supervisor import ReviewVerdict
from app.application.services.context_compiler import (
    MAX_COMPLETION_CRITERIA,
    MAX_CRITERION_CHARS,
    clip_statement,
)
from app.application.services.text_utils import (
    as_data,
    extract_json_object,
)
from app.application.services.text_utils import clean_single_line as _clean_objective
from app.application.services.text_utils import clean_text as _clean_text
from app.application.services.verification import stated_figures
from app.domain.errors import ClarificationRequired
from app.domain.limits import LONG_TEXT_CHARS
from app.domain.models import AnswerAssumption, Claim, PlanDAG, RunMode, TaskKind, TaskNode

MAX_TASK_ID_CHARS = 48


def _is_task_id(task_id: str) -> bool:
    plain = task_id.isascii() and 0 < len(task_id) <= MAX_TASK_ID_CHARS
    return plain and task_id[0].isalpha() and all(c.isalnum() or c == "_" for c in task_id)


def review_evidence(
    claims: list[Claim],
    flagged: set[str],
    remediation_claims: set[str],
    findings: dict[str, str] | None = None,
) -> ReviewVerdict:
    gaps: list[str] = []
    for claim in claims:
        if claim.claim_id in flagged or claim.claim_id in remediation_claims or claim.evidence_ids:
            continue
        step = claim.claim_id.removeprefix("clm_")
        if not stated_figures((findings or {}).get(step) or claim.statement):
            continue
        flagged.add(claim.claim_id)
        gaps.append(
            f"step {step} gave figures without query evidence; re-derive them with run_query_ir and cite evidence ids"
        )
    return ReviewVerdict(approved=not gaps, gaps=tuple(gaps))


def default_plan(
    question: str,
    mode: RunMode,
    snapshot_id: str,
    semantic_version_id: str,
    revision: int = 1,
) -> PlanDAG:
    tasks = [
        TaskNode(
            task_id="t1_analyze",
            kind="data_specialist",
            objective="Work out the answer from the data.",
            dependencies=(),
            snapshot_id=snapshot_id,
            semantic_version_id=semantic_version_id,
            required_inputs=(),
            result_schema="analytical_result_v1",
            priority=2,
            acceptance_criteria=DEFAULT_ACCEPTANCE["data_specialist"],
        )
    ]
    if mode == RunMode.DEEP:
        tasks.extend(
            [
                TaskNode(
                    task_id="t1_reconcile",
                    kind="reconciliation_specialist",
                    objective="Cross-check the totals behind the question and explain any variances or timing differences.",
                    dependencies=(),
                    snapshot_id=snapshot_id,
                    semantic_version_id=semantic_version_id,
                    required_inputs=(),
                    result_schema="reconciliation_result_v1",
                    priority=2,
                    acceptance_criteria=DEFAULT_ACCEPTANCE["reconciliation_specialist"],
                ),
                TaskNode(
                    task_id="t2_review",
                    kind="evidence_reviewer",
                    objective="Review the earlier findings: check units, currencies and conflicting figures, re-query anything doubtful, and state what is reliable.",
                    dependencies=("t1_analyze", "t1_reconcile"),
                    snapshot_id=snapshot_id,
                    semantic_version_id=semantic_version_id,
                    required_inputs=("t1_analyze", "t1_reconcile"),
                    result_schema="review_result_v1",
                    priority=1,
                    acceptance_criteria=DEFAULT_ACCEPTANCE["evidence_reviewer"],
                ),
            ]
        )
    return PlanDAG(
        revision=revision,
        goal=question,
        completion_criteria=(),
        tasks=tuple(tasks),
    )


def serialize_plan(plan: PlanDAG) -> dict[str, Any]:
    return {
        "revision": plan.revision,
        "goal": plan.goal,
        "completion_criteria": list(plan.completion_criteria),
        "tasks": [
            {
                "task_id": task.task_id,
                "kind": task.kind,
                "objective": task.objective,
                "dependencies": list(task.dependencies),
                "snapshot_id": task.snapshot_id,
                "semantic_version_id": task.semantic_version_id,
                "required_inputs": list(task.required_inputs),
                "result_schema": task.result_schema,
                "priority": task.priority,
                "attempt_limit": task.attempt_limit,
                "acceptance_criteria": list(task.acceptance_criteria),
            }
            for task in plan.tasks
        ],
    }


def deserialize_plan(value: Any) -> PlanDAG | None:
    if not isinstance(value, dict) or not isinstance(value.get("tasks"), list):
        return None
    try:
        plan = PlanDAG(
            revision=int(value.get("revision", 1)),
            goal=str(value.get("goal", "")),
            completion_criteria=tuple(str(item) for item in value.get("completion_criteria", [])),
            tasks=tuple(
                TaskNode(
                    task_id=str(task["task_id"]),
                    kind=str(task["kind"]),
                    objective=str(task["objective"]),
                    dependencies=tuple(str(item) for item in task.get("dependencies", [])),
                    snapshot_id=str(task.get("snapshot_id", "")),
                    semantic_version_id=str(task.get("semantic_version_id", "")),
                    required_inputs=tuple(str(item) for item in task.get("required_inputs", [])),
                    result_schema=str(task["result_schema"]),
                    priority=int(task.get("priority", 1)),
                    attempt_limit=int(task.get("attempt_limit", 3)),
                    acceptance_criteria=tuple(
                        str(item) for item in task.get("acceptance_criteria", [])
                    ),
                )
                for task in value["tasks"]
                if isinstance(task, dict)
            ),
        )
        plan.validate_dag()
        return plan if plan.tasks else None
    except (KeyError, TypeError, ValueError):
        return None


def _parse_json_object(text: str) -> dict[str, Any]:
    return extract_json_object(text, error_message="Planner response must contain a JSON object")


RESULT_SCHEMAS = {
    "data_specialist": "analytical_result_v1",
    "reconciliation_specialist": "reconciliation_result_v1",
    "evidence_reviewer": "review_result_v1",
}
_REMEDIATION_KINDS = ("data_specialist", "reconciliation_specialist")
DEFAULT_ACCEPTANCE = {
    "data_specialist": ("Every figure comes from a query result and cites its evidence id",),
    "reconciliation_specialist": (
        "Each variance names both totals and the evidence ids behind them",
    ),
    "evidence_reviewer": ("Returns a verdict that lists every unsupported or conflicting figure",),
}
MAX_TASK_CRITERIA = 3


def plan_from_agent(
    text: str,
    *,
    question: str,
    mode: RunMode,
    snapshot_id: str,
    semantic_version_id: str,
    revision: int,
    max_tasks: int,
    clarification_answered: bool,
) -> tuple[PlanDAG, bool, list[str]]:
    try:
        draft = _parse_json_object(text)
        if draft.get("needs_clarification") is True and not clarification_answered:
            prompt = str(draft.get("clarification_question") or "").strip()
            if prompt:
                raise ClarificationRequired(prompt[:LONG_TEXT_CHARS])
        notes: list[str] = []
        raw_tasks = draft.get("tasks")
        if not isinstance(raw_tasks, list) or not 1 <= len(raw_tasks) <= max_tasks:
            raise ValueError("Planner returned an invalid number of tasks")
        raw_task_ids = {
            str(item.get("task_id") or "") for item in raw_tasks if isinstance(item, dict)
        }
        tasks: list[TaskNode] = []
        for item in raw_tasks:
            if not isinstance(item, dict):
                raise ValueError("Planner returned an invalid task")
            task_id = str(item.get("task_id") or "")
            kind = str(item.get("kind") or "")
            clean_objective = _clean_objective(item.get("objective"))
            dependencies = item.get("dependencies", [])
            required_inputs = item.get("required_inputs", dependencies)
            raw_criteria = item.get("acceptance_criteria")
            listed = (
                [c for c in raw_criteria if isinstance(c, str) and _clean_objective(c)]
                if isinstance(raw_criteria, list)
                else []
            )
            task_criteria = tuple(
                clip_statement(_clean_objective(c), MAX_CRITERION_CHARS)
                for c in listed[:MAX_TASK_CRITERIA]
            )
            if len(listed) > MAX_TASK_CRITERIA:
                notes.append(
                    f"Step {task_id} listed {len(listed)} acceptance criteria; only the first {MAX_TASK_CRITERIA} were used."
                )
            if (
                not _is_task_id(task_id)
                or kind not in RESULT_SCHEMAS
                or not clean_objective
                or not isinstance(dependencies, list)
                or not isinstance(required_inputs, list)
                or any(
                    not isinstance(value, str) or value not in raw_task_ids
                    for value in dependencies
                )
                or any(
                    not isinstance(value, str) or value not in dependencies
                    for value in required_inputs
                )
            ):
                raise ValueError("Planner returned an invalid task definition")
            tasks.append(
                TaskNode(
                    task_id=task_id,
                    kind=kind,
                    objective=clean_objective,
                    dependencies=tuple(str(value) for value in dependencies),
                    snapshot_id=snapshot_id,
                    semantic_version_id=semantic_version_id,
                    required_inputs=tuple(str(value) for value in required_inputs),
                    result_schema=RESULT_SCHEMAS[kind],
                    priority=1 if kind == TaskKind.EVIDENCE_REVIEWER else 2,
                    acceptance_criteria=task_criteria or DEFAULT_ACCEPTANCE[kind],
                )
            )
        if not any(task.kind == TaskKind.DATA_SPECIALIST for task in tasks):
            raise ValueError("Planner omitted a data specialist")
        if mode == RunMode.DEEP and not any(
            task.kind == TaskKind.EVIDENCE_REVIEWER for task in tasks
        ):
            raise ValueError("Planner omitted the evidence reviewer")
        if mode == RunMode.DEEP:
            analytical_ids = {
                task.task_id for task in tasks if task.kind != TaskKind.EVIDENCE_REVIEWER
            }
            reviewers = [task for task in tasks if task.kind == TaskKind.EVIDENCE_REVIEWER]
            if len(reviewers) != 1 or not analytical_ids.issubset(set(reviewers[0].dependencies)):
                raise ValueError("Planner reviewer must depend on all analytical tasks")
        criteria = draft.get("completion_criteria", [])
        if not isinstance(criteria, list):
            raise ValueError("Planner returned invalid completion criteria")
        plan = PlanDAG(
            revision=revision,
            goal=str(draft.get("goal") or question)[:LONG_TEXT_CHARS],
            completion_criteria=tuple(
                clip_statement(str(value), MAX_CRITERION_CHARS)
                for value in criteria[:MAX_COMPLETION_CRITERIA]
            ),
            tasks=tuple(tasks),
        )
        plan.validate_dag()
        if len(criteria) > MAX_COMPLETION_CRITERIA:
            notes.append(
                f"The plan listed {len(criteria)} completion criteria; only the first {MAX_COMPLETION_CRITERIA} were checked."
            )
        return plan, False, notes
    except ClarificationRequired:
        raise
    except (TypeError, ValueError, json.JSONDecodeError):
        return default_plan(question, mode, snapshot_id, semantic_version_id, revision), True, []


def reply_without_analysis(planner_text: str) -> str:
    try:
        draft = _parse_json_object(planner_text)
    except ValueError:
        return ""
    reply = draft.get("reply")
    return _clean_text(reply) if isinstance(reply, str) and not draft.get("tasks") else ""


def analyst_message(
    *,
    dataset: str,
    question: str,
    around: str = "",
    turns: list[dict[str, str]],
    queries: int,
    asked: str,
    reply: str | None,
) -> str:
    parts = [dataset]
    if queries:
        parts.append(
            f"You can run up to {queries} queries for this reply. Ask for independent ones in the same turn."
        )
    if turns:
        parts.append(
            "\n".join(["<conversation>", *(as_data(turn) for turn in turns), "</conversation>"])
        )
    if around:
        parts.append(around)
    parts.append(f"<question>\n{question}\n</question>")
    if reply is not None:
        parts.append(f"<your_question>\n{asked}\n</your_question>\n\n<reply>\n{reply}\n</reply>")
    return "\n\n".join(parts)


def kept_assumptions(
    stated: list[dict[str, Any]], evidence: list[dict[str, Any]]
) -> tuple[AnswerAssumption, ...]:
    known = {str(item.get("evidence_id")) for item in evidence}
    return tuple(
        AnswerAssumption(
            assumption_id=str(item["assumption_id"]),
            about=str(item["about"]),
            assumed=str(item["assumed"]),
            alternatives=tuple(map(str, item["alternatives"])),
            evidence_ids=tuple(e for e in item["evidence_ids"] if e in known),
        )
        for item in stated
        if known & set(item["evidence_ids"])
    )


def remediation_from_draft(draft: dict[str, Any]) -> tuple[str, str] | str | None:
    if draft.get("action") == "stop":
        return _clean_objective(draft.get("reason")) or "no reason given"
    kind = str(draft.get("kind") or "")
    objective = _clean_objective(draft.get("objective"))
    if draft.get("action") != "remediate" or kind not in _REMEDIATION_KINDS or not objective:
        return None
    return kind, objective
