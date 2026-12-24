from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import contextvars
from dataclasses import replace
from datetime import datetime, timezone
import json
import logging
import threading
import time
import uuid
from typing import Any, Callable, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.adapters.orchestration.deep_agent_runtime import DeepAgentTaskRunner, DirectAnswer
from app.adapters.persistence.langgraph_checkpointer import open_langgraph_checkpointer
from app.adapters.orchestration.structured_schemas import PLAN_SCHEMA, REPLAN_SCHEMA
from app.application.runtime_settings import AgentRuntime, agent_runtime, follow_up_suggestions
from app.application.services.context_compiler import (
    MAX_REVIEW_ITEM_CHARS,
    MAX_REVIEW_ITEMS,
    REPAIR_INPUT_TOKENS,
    REPLAN_FINDINGS_TOKENS,
    bounded_items,
    composer_findings,
    fit_text,
)
from app.application.services.task_records import (
    TaskLedger,
    budget_slice,
    outcome_result,
    restored_attempt,
    restored_claim,
    restored_error,
    restored_verdict,
    task_fingerprints,
)
from app.adapters.orchestration.supervisor import (
    DeterministicSupervisor,
    ReviewVerdict,
    SpecialistOutcome,
)
from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.query import SnapshotQueryPort
from app.application import prompts
from app.application.ports.tools import ToolExecution
from app.application.prompts import using_prompt
from app.application.services.tool_definitions import INSPECT_SCHEMA_TOOL, PROPOSE_DASHBOARD_TOOL, QUERY_TOOLS, STATE_ASSUMPTIONS_TOOL
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.tool_evidence import copied_rows_notes, method_notes
from app.application.services.answer_check import AnswerCheck, CheckedAnswer, Draft, conclude, correction_request
from app.application.services.answer_stream import AnswerStream
from app.application.services.dashboard_desk import DashboardDesk
from app.application.services.conversation import (
    NO_CONVERSATION,
    SCREEN_TASK_ID,
    RunConversation,
    added_block,
    changed_block,
    screen_block,
    screen_evidence,
)
from app.application.services.sealed_values import fill_sealed
from app.application.services.charts import build_answer_charts
from app.application.services.dataset_card import dataset_card
from app.application.services.text_scan import evidence_ids_in
from app.application.services.text_utils import (
    as_data,
    clean_text as _clean_text,
    strip_unknown_citations as _strip_unknown_citations,
)
from app.domain.errors import BudgetExhaustedError, ClarificationRequired
from app.domain.events import EventType, RunEvent
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE, business_date
from app.domain.limits import (
    CHECK_ATTEMPT_RESERVE,
    CORRECTION_MIN_SECONDS,
    DEFAULT_GLOBAL_LIMITS,
    FINAL_ANSWER_ATTEMPT_RESERVE,
    IDENTIFIER_CHARS,
    LONG_TEXT_CHARS,
    RECHECK_SECONDS,
    REPLAN_TASKS,
)
from app.domain.models import Answer, Claim, ExecutionRoute, PlanDAG, RunMode, RunStatus, TaskBudget, TaskKind, TaskNode, TaskStatus
from app.domain.providers import AgentRole, RoutingPolicy
from app.domain.run_errors import RunError, RunErrorCode

from app.application.services.answer_review import AnswerReview
from app.application.services.legacy_specialist import LegacySpecialistRunner
from app.application.services.run_planning import (
    DEFAULT_ACCEPTANCE,
    RESULT_SCHEMAS,
    analyst_message,
    default_plan,
    deserialize_plan,
    kept_assumptions,
    plan_from_agent,
    remediation_from_draft,
    reply_without_analysis,
    review_evidence,
    serialize_plan,
)

logger = logging.getLogger(__name__)

COMPOSER_ATTEMPT_RESERVE = 1
MIN_TOKENS_PER_STEP = 8_000
PRIOR_TURNS = 30
FULL_ANSWER_TURNS = 3
PRIOR_ANSWER_CHARS = 1500
PRIOR_QUESTION_CHARS = 500
EARLIER_ANSWER_CHARS = 300
MIN_ATTEMPTS_PER_TASK = 2
MAX_PROBLEMS_SHOWN = 5
TRIMMED_FINDINGS_LIMITATION = "Some step findings were shortened to fit the answer writer's context, so details from earlier steps may be missing."


class _OrchestrationState(TypedDict):
    action: str


_ROUTE_REASONS = {
    ExecutionRoute.DIRECT_QUERY: "One analyst works on the question until it can answer it.",
    ExecutionRoute.DEEP: "The question is planned, worked on by several analysts and reviewed.",
}
_TASK_TITLES = {
    "data_specialist": "Analysis",
    "reconciliation_specialist": "Reconciliation",
    "evidence_reviewer": "Evidence review",
}


def context_turns_for(orchestration_state: dict[str, Any]) -> list[dict[str, str]]:
    saved = orchestration_state.get("context_turns")
    if not isinstance(saved, list):
        return []
    turns = [
        {"question": str(turn.get("question", "")), "answer": str(turn.get("answer", ""))}
        for turn in saved
        if isinstance(turn, dict) and str(turn.get("question", "")).strip()
    ]
    return turns[-PRIOR_TURNS:]



class InvestigationOrchestrator:
    def __init__(self, container: Any, query_engine: SnapshotQueryPort | None = None) -> None:
        self._container = container
        self._query_engine = query_engine
        self._deep_agent_runner = DeepAgentTaskRunner(container.routing_service)
        self._legacy_specialist = LegacySpecialistRunner(container)
        self._answer_review = AnswerReview(container.routing_service, self._deep_agent_runner)

    def _engine(self) -> SnapshotQueryPort:
        if self._query_engine is None:
            self._query_engine = SnapshotQueryEngine(self._container.artifacts, SqlGlotQueryCompiler())
        return self._query_engine

    def _run_specialist_task(
        self,
        *,
        task: TaskNode,
        question: str,
        run_id: str,
        policy: RoutingPolicy,
        generation: int,
        remaining_tools: int,
        toolbox: AnalyticsToolbox,
        prior_findings: dict[str, str],
        max_model_attempts: int,
        deadline: float | None = None,
        on_tool: Callable[[dict[str, Any], dict[str, Any] | None], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        evidence_lookup: Callable[[str], dict[str, Any] | None] | None = None,
        task_history_loader: Callable[[str], tuple[list[dict[str, Any]], list[dict[str, Any]]]] | None = None,
        token_budget: int | None = None,
        dataset: str = "",
        direct: DirectAnswer | None = None,
    ) -> SpecialistOutcome:
        if agent_runtime() == AgentRuntime.LEGACY:
            return self._legacy_specialist.run(
                task=task,
                question=question,
                run_id=run_id,
                policy=policy,
                generation=generation,
                remaining_tools=remaining_tools,
                toolbox=toolbox,
                prior_findings=prior_findings,
                max_model_attempts=max_model_attempts,
                deadline=deadline,
                on_tool=on_tool,
                should_cancel=should_cancel,
                token_budget=token_budget,
                dataset=dataset,
            )
        return self._deep_agent_runner.run(
            task=task,
            question=question,
            run_id=run_id,
            policy=policy,
            generation=generation,
            remaining_tools=remaining_tools,
            toolbox=toolbox,
            prior_findings=prior_findings,
            deadline=deadline,
            on_tool=on_tool,
            should_cancel=should_cancel,
            evidence_lookup=evidence_lookup,
            task_history_loader=task_history_loader,
            token_budget=token_budget,
            max_model_attempts=max_model_attempts,
            dataset=dataset,
            direct=direct,
        )

    def _record_tool_execution(
        self, run_id: str, task_id: str, entry: dict[str, Any], evidence: dict[str, Any] | None
    ) -> None:
        execution = ToolExecution(
            execution_id=f"tex_{uuid.uuid4().hex[:16]}",
            run_id=run_id,
            task_id=task_id,
            tool=str(entry.get("tool") or "")[:IDENTIFIER_CHARS],
            tool_version=str(entry.get("tool_version") or ""),
            args_fingerprint=str(entry.get("args_fingerprint") or ""),
            status=str(entry.get("status") or ("success" if entry.get("ok") else "failed")),
            error_code=entry.get("code"),
            duration_ms=int(entry.get("duration_ms") or 0),
            evidence_id=(evidence or {}).get("evidence_id") or entry.get("evidence_id"),
            cache_hit=bool(entry.get("cache_hit")),
        )
        try:
            self._container.tool_executions.record(execution)
        except Exception:  # noqa: BLE001
            logger.exception("Could not record tool execution for run %s", run_id)

    def _raw_record_egress_allowed(self, policy: RoutingPolicy) -> bool:
        profiles = self._container.provider_profiles
        return bool(policy.allowed_providers) and all(
            profiles[provider].allow_raw_record_egress if provider in profiles else False
            for provider in policy.allowed_providers
        )

    def execute_local(
        self,
        *,
        run_id: str,
        workspace_id: str,
        question: str,
        mode: RunMode,
        snapshot_id: str = "",
        semantic_version_id: str = "",
        snapshot: dict[str, Any] | None = None,
        semantics: dict[str, Any] | None = None,
        emit_event: Callable[[RunEvent], None] | None = None,
        policy_override: RoutingPolicy | None = None,
        replan_evaluator: Callable[[list[Claim], int], ReviewVerdict] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        on_evidence: Callable[[dict[str, Any]], None] | None = None,
        initial_tool_invocations: int = 0,
        initial_analytical_calls: int = 0,
        evidence_lookup: Callable[[str], dict[str, Any] | None] | None = None,
        task_history_loader: Callable[[str], tuple[list[dict[str, Any]], list[dict[str, Any]]]] | None = None,
        clarification_answer: str | None = None,
        clarification_question: str | None = None,
        prior_turns: list[dict[str, str]] | None = None,
        initial_plan: Any = None,
        on_plan: Callable[[dict[str, Any]], None] | None = None,
        business_timezone: str = DEFAULT_BUSINESS_TIMEZONE,
        keep_note: Callable[[str], dict[str, Any] | None] | None = None,
        dashboards: DashboardDesk | None = None,
        conversation: RunConversation = NO_CONVERSATION,
    ) -> Answer:
        seq = 1
        emit_lock = threading.Lock()
        run_evidence: list[dict[str, Any]] = []

        def _keep_evidence(items: list[dict[str, Any]]) -> None:
            with emit_lock:
                known = {str(item.get("evidence_id")) for item in run_evidence}
                run_evidence.extend(item for item in items if str(item.get("evidence_id")) not in known)

        def _filled(text: str) -> str:
            with emit_lock:
                known = list(run_evidence)
            return fill_sealed(text, known)

        def _known_evidence(evidence_id: str) -> dict[str, Any] | None:
            with emit_lock:
                kept = next((item for item in run_evidence if item.get("evidence_id") == evidence_id), None)
            return kept or (evidence_lookup(evidence_id) if evidence_lookup is not None else None)

        def _cancelled() -> bool:
            return bool(should_cancel and should_cancel())

        def _emit(etype: EventType, payload: dict[str, Any]) -> None:
            nonlocal seq
            with emit_lock:
                seq += 1
                evt = RunEvent(
                    schema_version=1,
                    event_id=f"evt_{uuid.uuid4().hex[:10]}",
                    sequence=seq,
                    workspace_id=workspace_id,
                    run_id=run_id,
                    type=etype,
                    occurred_at=datetime.now(timezone.utc),
                    payload=payload,
                )
                if emit_event is not None:
                    emit_event(evt)

        stated_assumptions: list[dict[str, Any]] = []
        added_messages: list[str] = []

        def _take_messages(close: bool) -> list[dict[str, str]]:
            if conversation.take_messages is None:
                return []
            try:
                return conversation.take_messages(close)
            except Exception:  # noqa: BLE001
                logger.warning("Run %s: messages added while it worked could not be read", run_id, exc_info=True)
                return []

        def _applied(taken: list[dict[str, str]]) -> list[str]:
            texts = [str(m["text"]) for m in taken]
            if taken:
                added_messages.extend(texts)
                _emit(EventType.MESSAGE_APPLIED, {"message_ids": [m["message_id"] for m in taken]})
            return texts

        def _tool_callback(task_id: str) -> Callable[[dict[str, Any], dict[str, Any] | None], None]:
            def _on_tool(entry: dict[str, Any], evidence: dict[str, Any] | None) -> None:
                if entry.get("tool") == STATE_ASSUMPTIONS_TOOL.name and entry.get("ok"):
                    stated_assumptions[:] = entry["assumptions"]
                self._record_tool_execution(run_id, task_id, entry, evidence)
                if evidence is not None:
                    _keep_evidence([evidence])
                    if on_evidence is not None:
                        on_evidence({**evidence, "task_id": task_id})
                _emit(EventType.TOOL_RESULT, {"task_id": task_id, **entry})

            return _on_tool

        clean_question = _clean_text(question, DEFAULT_GLOBAL_LIMITS.max_question_chars)
        question_for_agents = clean_question
        earlier = (prior_turns or [])[-PRIOR_TURNS:]
        recent_turns = [
            {
                "question": _clean_text(turn.get("question"), PRIOR_QUESTION_CHARS),
                "answer": _clean_text(
                    turn.get("answer"), PRIOR_ANSWER_CHARS if position >= len(earlier) - FULL_ANSWER_TURNS else EARLIER_ANSWER_CHARS
                ),
            }
            for position, turn in enumerate(earlier)
        ]
        asked = _clean_text(clarification_question, LONG_TEXT_CHARS)
        clean_clarification: str | None = None
        if clarification_answer:
            clean_clarification = _clean_text(clarification_answer, DEFAULT_GLOBAL_LIMITS.max_clarification_chars)
            exchange = "\n".join([*([f"Asked: {asked}"] if asked else []), f"Reply: {clean_clarification}"])
            question_for_agents += f"\n\n<user_clarification>\n{exchange}\n</user_clarification>"
        if recent_turns:
            turns = "\n".join(as_data(turn) for turn in recent_turns)
            question_for_agents += f"\n\n<previous_turns>\n{turns}\n</previous_turns>"
        around = "\n\n".join(
            [
                *([screen_block(conversation.on_screen)] if conversation.on_screen is not None else []),
                *([changed_block(conversation.changed_assumption)] if conversation.changed_assumption is not None else []),
            ]
        )
        if around:
            question_for_agents += f"\n\n{around}"

        _emit(EventType.RUN_STATUS, {"status": RunStatus.RUNNING.value, "mode": mode.value})

        supervisor = DeterministicSupervisor(mode=mode, run_id=run_id, clarified=clean_clarification is not None)
        limits = supervisor.state.limits
        deadline = time.monotonic() + limits.active_seconds
        finish_by = deadline + limits.check_seconds
        policy = policy_override or self._container.default_routing_policy
        timed_out = False
        card = dataset_card(snapshot, semantics, self._engine(), business_timezone)
        toolbox = AnalyticsToolbox(
            engine=self._engine(),
            snapshot=snapshot,
            semantics=semantics,
            definitions=(
                *(() if card.lists_every_column else (INSPECT_SCHEMA_TOOL,)),
                *QUERY_TOOLS,
                PROPOSE_DASHBOARD_TOOL,
                STATE_ASSUMPTIONS_TOOL,
            ),
            budget=ToolBudget(
                limits.max_tool_invocations,
                limits.analytical_calls,
                used_invocations=initial_tool_invocations,
                used_analytical=initial_analytical_calls,
            ),
            raw_record_egress=self._raw_record_egress_allowed(policy),
            business_timezone=business_timezone,
            keep_note=keep_note,
            dashboards=dashboards,
            inbox=lambda: _applied(_take_messages(False)),
        )
        if conversation.on_screen is not None:
            shown = screen_evidence(conversation.on_screen)
            _keep_evidence([shown])
            toolbox.restore([shown])
            if on_evidence is not None:
                on_evidence({**shown, "task_id": SCREEN_TASK_ID})

        self._container.budget_ledger.configure_run(
            run_id,
            max_attempts=limits.total_model_attempts,
            max_tokens=limits.total_tokens,
            max_cost_usd=policy.hard_cost_ceiling_usd,
            finalization_reserve_tokens=limits.finalization_reserve_tokens,
        )
        use_deep_agents = agent_runtime() == AgentRuntime.DEEP_AGENTS
        route = ExecutionRoute.DEEP if mode == RunMode.DEEP else ExecutionRoute.DIRECT_QUERY
        if isinstance(initial_plan, dict) and initial_plan.get("route") == ExecutionRoute.STANDARD.value:
            route = ExecutionRoute.STANDARD
        route_info = {"route": route.value, "route_reason": _ROUTE_REASONS.get(route, "")}
        direct = route == ExecutionRoute.DIRECT_QUERY
        attempt_reserve = CHECK_ATTEMPT_RESERVE + (COMPOSER_ATTEMPT_RESERVE if use_deep_agents and not direct else 0)
        stream = AnswerStream(_emit, _filled)
        answer_check = AnswerCheck(
            dataset=card.text,
            question=clean_question
            + (f"\nThe app asked back: {asked}\nThey replied: {clean_clarification}" if clean_clarification else "")
            + (f"\n{around}" if around else ""),
            turns=recent_turns,
            today=business_date(datetime.now(timezone.utc), business_timezone),
            suggest_follow_ups=follow_up_suggestions(),
        )

        def _check_answer(markdown: str) -> CheckedAnswer | None:
            with emit_lock:
                draft = Draft(markdown, run_evidence)
            if not draft.needs_check:
                return None
            return self._answer_review.checked(
                draft, answer_check, emit=_emit, run_id=run_id, policy=policy, deadline=finish_by, should_cancel=_cancelled
            )

        def _remaining_attempts() -> int:
            used = int(self._container.budget_ledger.get_run_totals(run_id).get("used_attempts", 0))
            return limits.total_model_attempts - used

        plan = initial_plan if isinstance(initial_plan, PlanDAG) else deserialize_plan(initial_plan)
        plan_fell_back = False
        plan_notes: list[str] = []
        plan_limitations: list[str] = []
        if plan is None:
            if use_deep_agents and not direct:
                planner_task_limit = limits.planner_task_limit
                planner_input = {
                    "question": clean_question,
                    "mode": mode.value,
                    "clarification_question": asked if clean_clarification else None,
                    "clarification_answer": clean_clarification,
                    "previous_turns": recent_turns,
                    "around_the_question": around or None,
                    "max_tasks": planner_task_limit,
                }
                planner_failed = False
                try:
                    with using_prompt(prompts.PLANNER):
                        planner_text, planner_provider, planner_model = self._deep_agent_runner.run_control_agent(
                            role=AgentRole.PLANNER,
                            system_prompt=prompts.PLANNER.text,
                            user_prompt=f"{card.text}\n\n{as_data(planner_input)}",
                            run_id=run_id,
                            policy=policy,
                            toolbox=toolbox,
                            on_tool=_tool_callback("planner"),
                            deadline=deadline,
                            should_cancel=_cancelled,
                        )
                except ClarificationRequired:
                    raise
                except Exception:  # noqa: BLE001
                    if _cancelled():
                        raise
                    logger.warning("Planner call failed for run %s; using the standard plan", run_id, exc_info=True)
                    planner_failed = True
                    planner_text, planner_provider, planner_model = "", "none", "standard_plan"
                _emit(
                    EventType.ROUTE_SELECTED,
                    {"task_id": "planner", "provider": planner_provider, "model": planner_model},
                )
                reply = reply_without_analysis(planner_text)
                checked_reply = _check_answer(reply) if reply else None
                if reply and not (checked_reply and checked_reply.open_points()):
                    _emit(EventType.PLAN_UPDATED, {"revision": 1, "tasks": [], "fallback": False, **route_info})
                    stream.finish(reply)
                    reply_outcome, reply_criteria = conclude(checked_reply)
                    conversational = Answer(
                        answer_id=f"ans_{uuid.uuid4().hex[:10]}",
                        run_id=run_id,
                        summary_markdown=reply,
                        claims=(),
                        charts=(),
                        limitations=(),
                        snapshot_id=snapshot_id,
                        semantic_version_id=semantic_version_id,
                        created_at=datetime.now(timezone.utc),
                        outcome=reply_outcome.value,
                        criteria=reply_criteria,
                        route=route.value,
                        follow_ups=checked_reply.follow_ups if checked_reply else (),
                        figures=checked_reply.figures if checked_reply else (),
                    )
                    _emit(
                        EventType.RUN_FINISHED,
                        {
                            "answer_id": conversational.answer_id,
                            "tool_calls": toolbox.budget.used,
                            "route": route.value,
                            "status": RunStatus.COMPLETED.value,
                            "outcome": conversational.outcome,
                            "criteria": [{"criterion": c.criterion, "status": c.status} for c in reply_criteria],
                        },
                    )
                    return conversational
                plan_kwargs: dict[str, Any] = {
                    "question": question,
                    "mode": mode,
                    "snapshot_id": snapshot_id,
                    "semantic_version_id": semantic_version_id,
                    "revision": 1,
                    "max_tasks": planner_task_limit,
                    "clarification_answered": bool(clarification_answer),
                }
                if reply:
                    plan = default_plan(question, mode, snapshot_id, semantic_version_id)
                else:
                    plan, plan_fell_back, plan_notes = plan_from_agent(planner_text, **plan_kwargs)
                if plan_fell_back and not planner_failed and _remaining_attempts() > attempt_reserve + MIN_ATTEMPTS_PER_TASK:
                    try:
                        with using_prompt(prompts.PLAN_REPAIR):
                            repaired, _, _ = self._deep_agent_runner.run_structured(
                                role=AgentRole.PLANNER,
                                system_prompt=prompts.PLAN_REPAIR.with_context(f"Use at most {planner_task_limit} tasks. Mode is {mode.value}."),
                                user_prompt=fit_text(planner_text, REPAIR_INPUT_TOKENS),
                                schema=PLAN_SCHEMA,
                                run_id=run_id,
                                policy=policy,
                                deadline=deadline,
                                should_cancel=_cancelled,
                            )
                        plan, plan_fell_back, plan_notes = plan_from_agent(json.dumps(repaired), **plan_kwargs)
                    except ClarificationRequired:
                        raise
                    except Exception:  # noqa: BLE001
                        logger.warning("Plan repair failed for run %s", run_id, exc_info=True)
            else:
                plan = default_plan(question, mode, snapshot_id, semantic_version_id)
        plan_limitations.extend(plan_notes)
        if plan_fell_back:
            plan_limitations.append("The planner's reply couldn't be used, so the standard plan ran instead.")
        plan.validate_dag()
        if on_plan is not None:
            on_plan({**serialize_plan(plan), **route_info})
        supervisor.accept_plan(plan)
        if plan.revision > 1:
            supervisor.resume_revision(plan.revision)
        fingerprints = task_fingerprints(plan, question_for_agents)
        ledger = TaskLedger(self._container.task_store, run_id)
        ledger.add_plan(plan, fingerprints)
        planned_criteria = plan.completion_criteria if mode == RunMode.DEEP else ()
        answer_check = replace(answer_check, criteria=planned_criteria)
        _emit(
            EventType.PLAN_UPDATED,
            {
                "revision": plan.revision,
                "tasks": [t.task_id for t in plan.tasks],
                "fallback": plan_fell_back,
                **route_info,
            },
        )

        collected_claims: list[Claim] = []
        summary_parts: list[str] = []
        review_part_indexes: set[int] = set()
        findings: dict[str, str] = {}
        task_errors: list[RunError] = []
        unfinished_steps: set[str] = set()
        flagged: set[str] = set()
        latest_review_verdict: ReviewVerdict | None = None
        final_review_verdict: ReviewVerdict | None = None
        reviewer_ran_queries = False
        budget_limitations: list[str] = []
        cancelled = False

        ready_batch: tuple[TaskNode, ...] = ()
        batch_outcomes: list[tuple[TaskNode, SpecialistOutcome]] = []

        budget_warned: set[str] = set()
        task_budgets: dict[str, TaskBudget] = {}
        direct_answer = (
            DirectAnswer(
                message=analyst_message(
                    dataset=card.text,
                    question=clean_question,
                    around=around,
                    turns=recent_turns,
                    queries=max(0, limits.analytical_calls - initial_analytical_calls) if toolbox.available else 0,
                    asked=asked,
                    reply=clean_clarification,
                ),
                user_reply=clean_clarification,
                on_delta=stream.write,
                on_reset=stream.restart,
            )
            if direct
            else None
        )

        for task in plan.tasks:
            record = ledger.records[task.task_id]
            if record.status == TaskStatus.COMPLETED.value and record.input_fingerprint == fingerprints[task.task_id]:
                supervisor.record_task_result(restored_attempt(record, supervisor.state.generation))
                text = str((record.result or {}).get("text") or "")
                findings[task.task_id] = text
                summary_parts.append(text)
                if (record.result or {}).get("stopped_early"):
                    unfinished_steps.add(task.task_id)
                if task.kind == TaskKind.EVIDENCE_REVIEWER:
                    review_part_indexes.add(len(summary_parts) - 1)
                restored = restored_claim(record)
                if restored is not None and task.kind != TaskKind.EVIDENCE_REVIEWER:
                    collected_claims.append(restored)
                verdict = restored_verdict(record)
                if verdict is not None and task.kind == TaskKind.EVIDENCE_REVIEWER:
                    latest_review_verdict = verdict
                    reviewer_ran_queries = bool((record.result or {}).get("tool_calls"))
                _keep_evidence([item for item in map(_known_evidence, record.evidence_ids) if item is not None])
                _emit(
                    EventType.TASK_STATUS,
                    {"task_id": task.task_id, "status": "completed", "restored": True, "evidence_ids": list(record.evidence_ids)},
                )
            elif record.status in (TaskStatus.FAILED.value, TaskStatus.CANCELLED.value, TaskStatus.SUPERSEDED.value):
                supervisor.restore_status(task.task_id, TaskStatus(record.status))
                if record.status == TaskStatus.FAILED.value:
                    task_errors.append(restored_error(record))

        def _check_budget() -> None:
            totals = self._container.budget_ledger.get_run_totals(run_id)
            usage = {
                "model_calls": (int(str(totals.get("used_attempts", 0))), limits.total_model_attempts),
                "tokens": (int(str(totals.get("total_tokens", 0))), limits.total_tokens),
            }
            for resource, (used, limit) in usage.items():
                if resource not in budget_warned and limit and used >= limits.warning_fraction * limit:
                    budget_warned.add(resource)
                    _emit(EventType.BUDGET_WARNING, {"resource": resource, "used": used, "limit": limit})

        def _stop_scheduling(reason: str) -> None:
            for task_id in supervisor.abandon_pending():
                _emit(EventType.TASK_STATUS, {"task_id": task_id, "status": "cancelled", "error": reason})
            ledger.sync_statuses(supervisor.state.task_statuses)
            budget_limitations.append(reason)

        def prepare_batch(state: _OrchestrationState) -> _OrchestrationState:
            nonlocal ready_batch, cancelled, timed_out
            if _cancelled():
                cancelled = True
                return {"action": "finish"}
            if time.monotonic() >= deadline:
                timed_out = True
                return {"action": "finish"}
            _check_budget()
            if supervisor.all_tasks_joined():
                return {"action": "review"}
            attempts_for_tasks = _remaining_attempts() - attempt_reserve
            if attempts_for_tasks <= 0:
                _stop_scheduling(
                    f"The run reached its limit of {limits.total_model_attempts} model calls, so some planned steps did not run."
                )
                return {"action": "finish"}
            tokens_left = self._container.routing_service.tokens_left(run_id)
            if tokens_left - (limits.check_reserve_tokens if findings else 0) < MIN_TOKENS_PER_STEP:
                _stop_scheduling(f"The run reached its limit of {limits.total_tokens:,} tokens, so some planned steps did not run.")
                return {"action": "finish"}
            try:
                ready_batch = supervisor.next_ready_tasks(max_tasks=attempts_for_tasks)
            except BudgetExhaustedError:
                _stop_scheduling(
                    f"The run reached its limit of {limits.lifetime_specialist_instances} analysis steps, "
                    "so some planned steps did not run."
                )
                return {"action": "finish"}
            if not ready_batch:
                task_errors.append(RunError(RunErrorCode.UNEXPECTED, "The plan has pending work but no dependency-ready tasks."))
                return {"action": "finish"}
            unfinished = sum(1 for st in supervisor.state.task_statuses.values() if st in (TaskStatus.PENDING, TaskStatus.RUNNING))
            for task in ready_batch:
                task_budgets[task.task_id] = budget_slice(
                    tokens_left=tokens_left,
                    reserve_tokens=limits.check_reserve_tokens,
                    tools_left=limits.max_tool_invocations - toolbox.budget.used,
                    unfinished=unfinished,
                    min_tokens=MIN_TOKENS_PER_STEP,
                )
                ledger.move(
                    task.task_id,
                    TaskStatus.RUNNING,
                    attempt=ledger.records[task.task_id].attempt + 1,
                    budget=task_budgets[task.task_id],
                    input_fingerprint=fingerprints[task.task_id],
                )
                _emit(
                    EventType.TASK_STATUS,
                    {
                        "task_id": task.task_id,
                        "status": "running",
                        "budget": {"tokens": task_budgets[task.task_id].tokens, "tool_calls": task_budgets[task.task_id].tool_calls},
                    },
                )
            return {"action": "dispatch"}

        def dispatch_batch(state: _OrchestrationState) -> _OrchestrationState:
            nonlocal batch_outcomes
            with ThreadPoolExecutor(max_workers=len(ready_batch)) as pool:
                futures = [
                    pool.submit(
                        contextvars.copy_context().run,
                        self._run_specialist_task,
                        task=task,
                        question=question_for_agents,
                        run_id=run_id,
                        policy=policy,
                        generation=supervisor.state.generation,
                        remaining_tools=task_budgets[task.task_id].tool_calls,
                        token_budget=task_budgets[task.task_id].tokens,
                        toolbox=toolbox,
                        prior_findings=dict(findings),
                        max_model_attempts=limits.total_model_attempts - attempt_reserve + FINAL_ANSWER_ATTEMPT_RESERVE,
                        deadline=deadline,
                        on_tool=_tool_callback(task.task_id),
                        should_cancel=_cancelled,
                        evidence_lookup=evidence_lookup,
                        task_history_loader=task_history_loader,
                        dataset=card.text,
                        direct=direct_answer,
                    )
                    for task in ready_batch
                ]
                batch_outcomes = [
                    (task, future.result()) for task, future in zip(ready_batch, futures)
                ]
            return {"action": "record"}

        def record_batch(state: _OrchestrationState) -> _OrchestrationState:
            nonlocal latest_review_verdict, reviewer_ran_queries
            for task, outcome in batch_outcomes:
                _keep_evidence(outcome.attempt.payload["evidence"])
                supervisor.record_task_result(outcome.attempt, failed=bool(outcome.error))
                ledger.move(
                    task.task_id,
                    TaskStatus.FAILED if outcome.error else TaskStatus.COMPLETED,
                    evidence_ids=outcome.attempt.evidence_ids,
                    result=outcome_result(outcome),
                    error=outcome.error.message if outcome.error else None,
                )
                if outcome.error:
                    task_errors.append(outcome.error)
                    if task.kind == TaskKind.EVIDENCE_REVIEWER:
                        latest_review_verdict = ReviewVerdict(
                            approved=False,
                            gaps=("The evidence review failed and must be repeated.",),
                        )
                    _emit(
                        EventType.TASK_STATUS,
                        {"task_id": task.task_id, "status": "failed", **outcome.error.payload()},
                    )
                    continue
                if task.kind == TaskKind.EVIDENCE_REVIEWER and outcome.review_verdict is not None:
                    latest_review_verdict = outcome.review_verdict
                    reviewer_ran_queries = any(entry.get("ok") and entry.get("evidence_id") for entry in outcome.tool_trace)
                if outcome.claim is not None and task.kind != TaskKind.EVIDENCE_REVIEWER:
                    collected_claims.append(outcome.claim)
                text = str(outcome.attempt.payload["text"])
                if outcome.attempt.payload.get("stopped_early"):
                    unfinished_steps.add(task.task_id)
                    budget_limitations.append(
                        f"{'The analyst' if direct else f'Step {task.task_id}'} stopped before it could write a conclusion; the evidence it gathered is kept."
                    )
                findings[task.task_id] = text
                summary_parts.append(text)
                if task.kind == TaskKind.EVIDENCE_REVIEWER:
                    review_part_indexes.add(len(summary_parts) - 1)
                _emit(
                    EventType.ROUTE_SELECTED,
                    {"task_id": task.task_id, "provider": outcome.provider, "model": outcome.model},
                )
                if not direct:
                    title = f"### {_TASK_TITLES.get(task.kind, task.task_id)}\n" if mode == RunMode.DEEP else ""
                    _emit(EventType.ANSWER_DELTA, {"text": _filled(f"{title}{text}\n\n"), "draft_id": f"draft_{task.task_id}"})
                _emit(
                    EventType.TASK_STATUS,
                    {
                        "task_id": task.task_id,
                        "status": "completed",
                        "tool_calls": len(outcome.tool_trace),
                        "evidence_ids": list(outcome.attempt.evidence_ids),
                        "review_verdict": (
                            {
                                "approved": outcome.review_verdict.approved,
                                "gaps": list(outcome.review_verdict.gaps),
                                "contradictions": list(outcome.review_verdict.contradictions),
                            }
                            if outcome.review_verdict is not None
                            else None
                        ),
                    },
                )
            return {"action": "prepare"}

        def review_and_replan(state: _OrchestrationState) -> _OrchestrationState:
            nonlocal cancelled, timed_out, final_review_verdict
            if _cancelled():
                cancelled = True
                return {"action": "finish"}
            if time.monotonic() >= deadline:
                timed_out = True
                return {"action": "finish"}
            if mode != RunMode.DEEP:
                return {"action": "finish"}
            if replan_evaluator is not None:
                verdict = replan_evaluator(collected_claims, supervisor.state.replan_count)
            else:
                remediation_claims = {f"clm_{task_id}" for task_id, record in ledger.records.items() if record.plan_revision > 1}
                evidence_verdict = review_evidence(collected_claims, flagged, remediation_claims, findings)
                review_skipped = latest_review_verdict is None and any(
                    task.kind == TaskKind.EVIDENCE_REVIEWER
                    and supervisor.state.task_statuses.get(task.task_id) == TaskStatus.FAILED
                    for task in (supervisor.state.plan.tasks if supervisor.state.plan else ())
                )
                if review_skipped:
                    verdict = ReviewVerdict(
                        approved=False,
                        gaps=("The evidence review did not run because a step it depends on failed.", *evidence_verdict.gaps),
                    )
                elif latest_review_verdict is None:
                    verdict = evidence_verdict
                else:
                    gaps = tuple(
                        dict.fromkeys((*latest_review_verdict.gaps, *latest_review_verdict.contradictions, *evidence_verdict.gaps))
                    )
                    verdict = ReviewVerdict(
                        approved=latest_review_verdict.approved and evidence_verdict.approved,
                        gaps=gaps,
                        contradictions=latest_review_verdict.contradictions,
                    )
            final_review_verdict = verdict
            if verdict.approved or supervisor.state.replan_count >= limits.max_replans:
                return {"action": "finish"}
            planner_call = 1 if use_deep_agents else 0
            if not supervisor.can_accept_replan(REPLAN_TASKS) or (
                _remaining_attempts() < REPLAN_TASKS * MIN_ATTEMPTS_PER_TASK + attempt_reserve + planner_call
            ):
                return {"action": "finish"}

            bounded_gaps = list(bounded_items(verdict.gaps, MAX_REVIEW_ITEMS, MAX_REVIEW_ITEM_CHARS))
            if not bounded_gaps:
                bounded_gaps = ["additional evidence is required"]
            remediation_kind = "data_specialist"
            remediation_objective = f"Resolve these evidence gaps with new queries: {'; '.join(bounded_gaps)}"
            replan_fell_back = False
            if use_deep_agents:
                replan_input = {
                    "question": question_for_agents,
                    "gaps": bounded_gaps,
                    "contradictions": list(bounded_items(verdict.contradictions, MAX_REVIEW_ITEMS, MAX_REVIEW_ITEM_CHARS)),
                    "findings": dict(zip(findings, (s.text for s in composer_findings(list(findings.values()), REPLAN_FINDINGS_TOKENS).sections))),
                }
                try:
                    with using_prompt(prompts.REPLAN):
                        replan_draft, _, _ = self._deep_agent_runner.run_structured(
                            role=AgentRole.PLANNER,
                            system_prompt=prompts.REPLAN.text,
                            user_prompt=json.dumps(replan_input, ensure_ascii=False, default=str),
                            schema=REPLAN_SCHEMA,
                            run_id=run_id,
                            policy=policy,
                            deadline=deadline,
                            should_cancel=_cancelled,
                        )
                    decision = remediation_from_draft(replan_draft)
                except Exception:  # noqa: BLE001
                    logger.warning("Replanning call failed for run %s", run_id, exc_info=True)
                    decision = None
                if isinstance(decision, str):
                    plan_limitations.append(f"The planner stopped remediation: {decision}")
                    return {"action": "finish"}
                if decision is None:
                    replan_fell_back = True
                else:
                    remediation_kind, remediation_objective = decision
            replan_idx = supervisor.state.replan_count + 2
            existing_tasks = supervisor.state.plan.tasks if supervisor.state.plan else ()
            existing_ids = {task.task_id for task in existing_tasks}
            remediation_index = replan_idx
            followup_task_id = f"t{remediation_index}_remediate"
            while followup_task_id in existing_ids:
                remediation_index += 1
                followup_task_id = f"t{remediation_index}_remediate"
            followup_task = TaskNode(
                task_id=followup_task_id,
                kind=remediation_kind,
                objective=remediation_objective,
                dependencies=(),
                snapshot_id=snapshot_id,
                semantic_version_id=semantic_version_id,
                required_inputs=(),
                result_schema=RESULT_SCHEMAS[remediation_kind],
                priority=2,
                acceptance_criteria=DEFAULT_ACCEPTANCE[remediation_kind],
            )
            review_index = remediation_index + 1
            review_task_id = f"t{review_index}_review"
            while review_task_id in existing_ids or review_task_id == followup_task.task_id:
                review_index += 1
                review_task_id = f"t{review_index}_review"
            review_dependencies = tuple(
                task.task_id
                for task in existing_tasks
                if task.kind != TaskKind.EVIDENCE_REVIEWER
                and supervisor.state.task_statuses.get(task.task_id) == TaskStatus.COMPLETED
            ) + (followup_task.task_id,)
            followup_review = TaskNode(
                task_id=review_task_id,
                kind="evidence_reviewer",
                objective="Reassess all prior findings after the remediation task; return a structured approval verdict and any remaining gaps.",
                dependencies=review_dependencies,
                snapshot_id=snapshot_id,
                semantic_version_id=semantic_version_id,
                required_inputs=review_dependencies,
                result_schema="review_result_v1",
                priority=1,
                acceptance_criteria=DEFAULT_ACCEPTANCE["evidence_reviewer"],
            )
            new_plan = PlanDAG(
                revision=replan_idx,
                goal=question,
                completion_criteria=planned_criteria,
                tasks=(*existing_tasks, followup_task, followup_review),
            )
            try:
                supervisor.accept_plan(new_plan, is_replan=True)
            except BudgetExhaustedError as exc:
                task_errors.append(RunError.of(exc))
                return {"action": "finish"}
            fingerprints.update(task_fingerprints(new_plan, question_for_agents))
            ledger.add_plan(new_plan, fingerprints)
            ledger.sync_statuses(supervisor.state.task_statuses)
            if on_plan is not None:
                on_plan({**serialize_plan(new_plan), **route_info})
            _emit(
                EventType.PLAN_UPDATED,
                {"revision": replan_idx, "tasks": [task.task_id for task in new_plan.tasks], "fallback": replan_fell_back},
            )
            return {"action": "prepare"}

        workflow = StateGraph(_OrchestrationState, input_schema=_OrchestrationState)
        workflow.add_node("prepare", prepare_batch)
        workflow.add_node("dispatch", dispatch_batch)
        workflow.add_node("record", record_batch)
        workflow.add_node("review", review_and_replan)
        workflow.add_edge(START, "prepare")
        workflow.add_conditional_edges(
            "prepare",
            lambda state: state["action"],
            {"dispatch": "dispatch", "review": "review", "finish": END},
        )
        workflow.add_edge("dispatch", "record")
        workflow.add_edge("record", "prepare")
        workflow.add_conditional_edges(
            "review",
            lambda state: state["action"],
            {"prepare": "prepare", "finish": END},
        )
        in_memory = InMemorySaver() if direct else None

        @contextmanager
        def _saved_conversations() -> Iterator[Any]:
            with open_langgraph_checkpointer() as durable:
                self._deep_agent_runner.set_checkpointer(durable if durable is not None else in_memory)
                try:
                    yield durable
                finally:
                    self._deep_agent_runner.set_checkpointer(None)

        with _saved_conversations() as checkpointer:
            graph_config: RunnableConfig = {
                "recursion_limit": 200,
                "configurable": {"thread_id": f"run:{run_id}"},
            }
            initial_state: _OrchestrationState = {"action": "prepare"}
            workflow.compile(checkpointer=checkpointer).invoke(
                initial_state, config=graph_config, durability="sync" if checkpointer is not None else None
            )
        ledger.sync_statuses(supervisor.state.task_statuses)

        answer_markdown = "\n\n".join(summary_parts)
        answer_limitations: list[str] = []
        failure: RunError | None = None
        if not summary_parts:
            failure = next(
                iter(task_errors),
                RunError(RunErrorCode.TIME_LIMIT, f"The question used all {limits.active_seconds} seconds one run may take.")
                if timed_out
                else RunError(RunErrorCode.RUN_LIMIT, " ".join(budget_limitations)),
            )
        if timed_out:
            answer_limitations.append(
                f"The run stopped at the {limits.active_seconds}s active time budget; some steps did not run."
            )
        if task_errors:
            answer_limitations.append("One or more steps failed, so the findings may be partial.")
        answer_limitations.extend(budget_limitations)
        answer_limitations.extend(plan_limitations)
        if (
            mode == RunMode.DEEP
            and final_review_verdict is not None
            and not final_review_verdict.approved
        ):
            answer_limitations.append("The review found unresolved gaps after the available remediation steps.")
        correct: Callable[[CheckedAnswer], str] | None = None
        if use_deep_agents and summary_parts and not cancelled and not direct:
            composer_context = composer_findings(
                [_clean_text(text, strip=False) for text in summary_parts], review_indexes=frozenset(review_part_indexes)
            )
            if composer_context.trimmed or composer_context.dropped:
                logger.info("Run %s composer findings trimmed %s, dropped %s", run_id, composer_context.trimmed, composer_context.dropped)
                answer_limitations.append(TRIMMED_FINDINGS_LIMITATION)
            unsettled = final_review_verdict if final_review_verdict is not None and not final_review_verdict.approved else None
            _applied(_take_messages(True))
            composer_input = {
                "question": question_for_agents,
                "added_while_working": list(added_messages),
                "findings": [section.text for section in composer_context.sections],
                "claims": [
                    {
                        "statement": _clean_text(claim.statement, 500, strip=False),
                        "label": claim.label,
                        "evidence_ids": list(claim.evidence_ids),
                    }
                    for claim in collected_claims
                ],
                "open_points": list(dict.fromkeys((*unsettled.gaps, *unsettled.contradictions))) if unsettled is not None else [],
                "limitations": list(answer_limitations),
            }

            def _compose(until: float, **rework: Any) -> str:
                with using_prompt(prompts.COMPOSER):
                    composed, composer_provider, composer_model = self._deep_agent_runner.run_text(
                        role=AgentRole.ANSWER_COMPOSER,
                        system_prompt=prompts.COMPOSER.text,
                        user_prompt=json.dumps({**composer_input, **rework}, ensure_ascii=False, default=str),
                        run_id=run_id,
                        policy=policy,
                        on_delta=stream.write,
                        on_reset=stream.restart,
                        deadline=until,
                        should_cancel=_cancelled,
                    )
                with emit_lock:
                    known_ids = {str(item["evidence_id"]) for item in run_evidence if item.get("evidence_id")}
                known_ids.update(evidence_id for claim in collected_claims for evidence_id in claim.evidence_ids)
                composed, _ = _strip_unknown_citations(composed, known_ids)
                if composed.strip():
                    _emit(
                        EventType.ROUTE_SELECTED,
                        {"task_id": "answer_composer", "provider": composer_provider, "model": composer_model},
                    )
                return composed.strip()

            def _recompose(checked: CheckedAnswer) -> str:
                return _compose(finish_by - RECHECK_SECONDS, previous_answer=answer_markdown, problems=checked.open_points())

            try:
                answer_markdown = _compose(deadline) or answer_markdown
                stream.finish(answer_markdown)
                correct = _recompose
            except Exception as exc:
                if _cancelled():
                    cancelled = True
                elif findings.keys() <= unfinished_steps:
                    failure = RunError.of(exc)
                    answer_markdown = ""
                    collected_claims.clear()
                    _emit(EventType.ANSWER_RESET, {})
                else:
                    answer_markdown = (
                        "\n\n".join(summary_parts)
                        + "\n\n> The findings are listed by analysis step because a concise summary could not be generated."
                    )
                    answer_limitations.append(
                        "The final synthesis step was unavailable, so this answer shows the completed step findings."
                    )
                    if not timed_out and deadline is not None and time.monotonic() >= deadline:
                        timed_out = True
                        answer_limitations.append(
                            f"The run stopped at the {limits.active_seconds}s active time budget; some steps did not run."
                        )
                    stream.finish(answer_markdown)
        elif direct and summary_parts and not cancelled:
            answer_markdown = answer_markdown.strip()
            stream.finish(answer_markdown)

            def _continue_with(correction: str) -> str:
                task = plan.tasks[0]
                with _saved_conversations():
                    outcome = self._run_specialist_task(
                        task=task,
                        question=question_for_agents,
                        run_id=run_id,
                        policy=policy,
                        generation=supervisor.state.generation,
                        remaining_tools=limits.max_tool_invocations - toolbox.budget.used,
                        toolbox=toolbox,
                        prior_findings=dict(findings),
                        max_model_attempts=limits.total_model_attempts,
                        deadline=finish_by - RECHECK_SECONDS,
                        on_tool=_tool_callback(task.task_id),
                        should_cancel=_cancelled,
                        evidence_lookup=_known_evidence,
                        task_history_loader=task_history_loader,
                        dataset=card.text,
                        direct=replace(direct_answer, correction=correction) if direct_answer is not None else None,
                    )
                _keep_evidence(outcome.attempt.payload["evidence"])
                if outcome.claim is None or outcome.attempt.payload["stopped_early"]:
                    return ""
                collected_claims[:] = [outcome.claim]
                return str(outcome.attempt.payload["text"]).strip()

            def _continue_analysis(checked: CheckedAnswer) -> str:
                return _continue_with(correction_request(checked))

            late = _take_messages(True)
            steered = ""
            if late and use_deep_agents and _remaining_attempts() > 1 and finish_by - time.monotonic() > CORRECTION_MIN_SECONDS:
                _emit(EventType.TASK_STATUS, {"task_id": "added_messages", "status": "running"})
                stream.rewrite()
                try:
                    steered = _continue_with(added_block(late))
                except Exception:  # noqa: BLE001
                    logger.warning("Run %s: the messages added while it worked could not be taken in", run_id, exc_info=True)
                _emit(EventType.TASK_STATUS, {"task_id": "added_messages", "status": "completed" if steered else "failed"})
                answer_markdown = steered or answer_markdown
                stream.finish(answer_markdown)
            if steered:
                _applied(late)
            elif late:
                answer_limitations.append(
                    "Sent while the answer was being written, too late to be used: "
                    + "; ".join(f"“{m['text']}”" for m in late)
                    + ". Ask it again as a new question."
                )
            if use_deep_agents and not budget_limitations:
                correct = _continue_analysis

        checked: CheckedAnswer | None = None
        if failure is None and not cancelled and not (direct and budget_limitations):
            answer_markdown, checked = self._answer_review.checked_and_corrected(
                answer_markdown,
                check=_check_answer,
                correct=correct,
                may_correct=lambda: _remaining_attempts() > 1 and finish_by - time.monotonic() > CORRECTION_MIN_SECONDS,
                emit=_emit,
                stream=stream,
                run_id=run_id,
            )
            cancelled = _cancelled()
        if checked is not None:
            answer_limitations.extend(problem.for_reader() for problem in checked.problems[:MAX_PROBLEMS_SHOWN])
        cited_now = evidence_ids_in(answer_markdown)
        answer_limitations.extend([*copied_rows_notes(run_evidence, cited_now), *method_notes(run_evidence, cited_now)])

        review: str | None = None
        if mode == RunMode.DEEP:
            review = "verified" if reviewer_ran_queries else "unreviewed"
            if final_review_verdict is not None and not final_review_verdict.approved:
                review = "unmet"
        outcome, criteria = conclude(
            checked,
            cited=tuple(dict.fromkeys(evidence_ids_in(answer_markdown))),
            used_data=bool(run_evidence),
            criteria=planned_criteria,
            review=review,
            contradicted=bool(final_review_verdict and final_review_verdict.contradictions),
            incomplete=timed_out or bool(task_errors) or bool(budget_limitations),
        )
        shown_markdown = _filled(answer_markdown)
        answer = Answer(
            answer_id=f"ans_{uuid.uuid4().hex[:10]}",
            run_id=run_id,
            summary_markdown=shown_markdown,
            sealed_markdown=answer_markdown if shown_markdown != answer_markdown else "",
            claims=tuple(replace(claim, statement=_filled(claim.statement)) for claim in collected_claims),
            charts=build_answer_charts(
                run_evidence,
                {e for c in collected_claims for e in c.evidence_ids} | set(evidence_ids_in(answer_markdown)),
            ),
            limitations=tuple(map(_filled, answer_limitations)),
            snapshot_id=snapshot_id,
            semantic_version_id=semantic_version_id,
            created_at=datetime.now(timezone.utc),
            outcome=outcome.value,
            criteria=criteria,
            route=route.value,
            follow_ups=checked.follow_ups if checked is not None else (),
            figures=checked.figures if checked is not None else (),
            assumptions=kept_assumptions(stated_assumptions, run_evidence) if failure is None and not cancelled else (),
            added_messages=tuple(added_messages),
        )
        finished: dict[str, Any] = {"answer_id": answer.answer_id, "tool_calls": toolbox.budget.used, "route": route.value}
        if cancelled:
            finished["status"] = RunStatus.CANCELLED.value
        elif failure is not None:
            finished["status"] = RunStatus.FAILED.value
            finished.update(failure.payload())
        else:
            finished["status"] = RunStatus.COMPLETED.value
            finished["outcome"] = outcome.value
            finished["criteria"] = [{"criterion": c.criterion, "status": c.status} for c in criteria]
            if timed_out:
                finished["time_budget_exceeded"] = True
        _emit(EventType.RUN_FINISHED, finished)
        return answer
