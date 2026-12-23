import hashlib
import json
import logging
import time
import uuid
from typing import Any, Callable

from app.adapters.orchestration.deep_agents_bridge import (
    BoundedChildContext,
    GatewayChatModelBridge,
    build_restricted_deep_agent_config,
    compact_child_context,
    estimate_input_tokens,
)
from app.adapters.orchestration.supervisor import (
    SpecialistOutcome,
    TaskAttemptResult,
)
from app.application import prompts
from app.application.prompts import using_prompt
from app.application.services.analytics_tools import AnalyticsToolbox, ToolErrorCode
from app.application.services.context_compiler import (
    CLAIM_STATEMENT_CHARS,
    clip_statement,
    compact_older_tool_results,
    specialist_context,
)
from app.application.services.text_scan import evidence_ids_in
from app.application.services.text_utils import clean_single_line as _clean_objective
from app.application.services.text_utils import clean_text as _clean_text
from app.application.services.text_utils import strip_unknown_citations as _strip_unknown_citations
from app.domain.errors import BudgetExhaustedError, ProviderError, public_message
from app.domain.limits import (
    DEFAULT_GLOBAL_LIMITS,
    MAX_TOOL_ROUNDS,
    MIN_CALL_TIMEOUT_SECONDS,
    MODEL_CALL_TIMEOUT_SECONDS,
    STEP_MAX_OUTPUT_TOKENS,
    TOKEN_HEADROOM_FACTOR,
)
from app.domain.models import Claim, TaskNode
from app.domain.providers import RoutingPolicy, role_for_kind
from app.domain.run_errors import RunError

logger = logging.getLogger(__name__)

DEADLINE_MARGIN_SECONDS = 45
FINAL_ROUND_MIN_TIMEOUT_SECONDS = 30


def _call_timeout(deadline: float | None, final_round: bool = False) -> int:
    if deadline is None:
        return MODEL_CALL_TIMEOUT_SECONDS
    floor = FINAL_ROUND_MIN_TIMEOUT_SECONDS if final_round else MIN_CALL_TIMEOUT_SECONDS
    return max(floor, min(MODEL_CALL_TIMEOUT_SECONDS, int(deadline - time.monotonic())))


class LegacySpecialistRunner:
    def __init__(self, container: Any) -> None:
        self._container = container

    def _attempts_left(self, run_id: str, max_attempts: int) -> int:
        used = int(self._container.budget_ledger.get_run_totals(run_id).get("used_attempts", 0))
        return max_attempts - used

    def run(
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
        token_budget: int | None = None,
        dataset: str = "",
    ) -> SpecialistOutcome:
        role = role_for_kind(task.kind)
        tools = toolbox.definitions if toolbox.available else ()
        bridge = GatewayChatModelBridge(self._container.routing_service, policy, run_id, role)

        clean_task_obj = _clean_objective(task.objective)
        template = prompts.SPECIALIST if tools else prompts.SPECIALIST_NO_DATA
        harness = build_restricted_deep_agent_config(
            role=role,
            allowed_tools=tools,
            system_prompt=template.text,
        )
        child_ctx = compact_child_context(
            BoundedChildContext(
                task_id=task.task_id,
                objective=clean_task_obj,
                snapshot_id=task.snapshot_id,
                semantic_version_id=task.semantic_version_id,
                approved_schema_summary={"snapshot_id": task.snapshot_id},
                relevant_evidence_ids=task.required_inputs,
                unresolved_contradictions=(),
                hard_constraints=("No raw SQL", "Use Decimal for money"),
                remaining_tool_calls=remaining_tools,
                acceptance_criteria="; ".join(task.acceptance_criteria)
                or "All numbers backed by evidence_ids",
                bounded_summary=clean_task_obj,
            ),
            gateway_bridge=None,
        )

        context = specialist_context(
            task_summary=child_ctx.bounded_summary,
            criteria=child_ctx.acceptance_criteria,
            question=_clean_text(question),
            prior_findings=[
                (dep, str(prior_findings[dep]).strip())
                for dep in task.required_inputs
                if prior_findings.get(dep)
            ],
            tool_calls=remaining_tools,
        )
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": f"{harness['system_prompt']}\n\nTask {task.task_id}\nDataset snapshot: {task.snapshot_id}",
            },
            {"role": "user", "content": f"{dataset}\n\n{context.text}".strip()},
        ]

        trace: list[dict[str, Any]] = []
        evidence: list[dict[str, Any]] = []
        error: RunError | None = None
        text = ""
        provider_str = "none"
        model_str = "setup_required"
        used_tools = False
        stopped_early: str | None = None
        tokens_used = 0
        try:
            for round_idx in range(MAX_TOOL_ROUNDS + 1):
                if round_idx > 0 and should_cancel is not None and should_cancel():
                    stopped_early = "cancelled"
                    break
                final_round = round_idx == MAX_TOOL_ROUNDS or (
                    used_tools
                    and (
                        toolbox.budget.exhausted
                        or toolbox.budget.analytical_exhausted
                        or len(trace) >= remaining_tools
                        or (token_budget is not None and tokens_used >= token_budget)
                        or self._attempts_left(run_id, max_model_attempts) <= 1
                        or self._container.routing_service.tokens_left(run_id)
                        < TOKEN_HEADROOM_FACTOR
                        * (estimate_input_tokens(tuple(messages), tools) + STEP_MAX_OUTPUT_TOKENS)
                        or (
                            deadline is not None
                            and time.monotonic() >= deadline - DEADLINE_MARGIN_SECONDS
                        )
                    )
                )
                if final_round and used_tools:
                    messages.append({"role": "user", "content": prompts.FINAL_ROUND.text})
                offer = tools if (tools and (not final_round or used_tools)) else ()
                pinned = model_str if used_tools else None
                call_kwargs: dict[str, Any] = {
                    "messages": tuple(messages),
                    "tools": offer,
                    "max_output_tokens": STEP_MAX_OUTPUT_TOKENS if offer else None,
                    "timeout_seconds": _call_timeout(deadline, final_round) if offer else None,
                    "tool_choice": "none" if (offer and final_round) else None,
                    "deadline": deadline,
                }
                try:
                    with using_prompt(template):
                        resp = bridge.invoke_messages(
                            request_id=f"req_{uuid.uuid4().hex[:8]}",
                            manual_model_id=pinned,
                            **call_kwargs,
                        )
                except Exception as exc:  # noqa: BLE001
                    if not used_tools:
                        raise
                    resp = None
                    past_deadline = deadline is not None and time.monotonic() >= deadline
                    if pinned and not past_deadline and not isinstance(exc, BudgetExhaustedError):
                        if offer:
                            call_kwargs["timeout_seconds"] = _call_timeout(deadline, final_round)
                        try:
                            with using_prompt(template):
                                resp = bridge.invoke_messages(
                                    request_id=f"req_{uuid.uuid4().hex[:8]}", **call_kwargs
                                )
                        except Exception as retry_exc:  # noqa: BLE001
                            exc = retry_exc
                    if resp is None:
                        stopped_early = public_message(exc)
                        break
                assert resp is not None
                tokens_used += resp.input_tokens + resp.output_tokens
                provider_str = resp.provider_id.value
                model_str = resp.model_id
                text = resp.text
                if not resp.tool_calls or not offer or final_round:
                    break
                used_tools = True
                compact_older_tool_results(messages, len(messages))
                calls = [
                    {
                        "id": c.call_id or f"call_{round_idx}_{i}",
                        "name": c.tool_name,
                        "arguments": c.arguments,
                    }
                    for i, c in enumerate(resp.tool_calls)
                ]
                messages.append(
                    {
                        "role": "assistant",
                        "content": resp.text,
                        "tool_calls": calls,
                        "provider_state": {
                            "provider": provider_str,
                            "continuation": resp.continuation_state,
                        },
                    }
                )
                cap = DEFAULT_GLOBAL_LIMITS.max_proposed_tool_calls_per_response
                for n, (call, raw) in enumerate(zip(calls, resp.tool_calls)):
                    if should_cancel is not None and should_cancel():
                        stopped_early = "cancelled"
                        outcome = toolbox.failure(
                            raw.tool_name,
                            "The run was cancelled before this query ran.",
                            ToolErrorCode.CANCELLED,
                        )
                    elif len(trace) >= remaining_tools:
                        outcome = toolbox.failure(
                            raw.tool_name,
                            f"This step used its share of {remaining_tools} tool calls; answer with the results you have.",
                            ToolErrorCode.LIMIT_EXCEEDED,
                        )
                    elif n >= cap:
                        outcome = toolbox.failure(
                            raw.tool_name,
                            f"Too many tool calls in one turn; only the first {cap} were run.",
                            ToolErrorCode.LIMIT_EXCEEDED,
                        )
                    else:
                        try:
                            outcome = toolbox.execute(raw)
                        except Exception as exc:  # noqa: BLE001
                            outcome = toolbox.failure(
                                raw.tool_name, f"Tool failed: {public_message(exc)}"
                            )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "name": call["name"],
                            "content": outcome.content,
                            "is_error": outcome.is_error,
                        }
                    )
                    entry = {**outcome.summary, "round": round_idx + 1}
                    trace.append(entry)
                    if outcome.evidence:
                        evidence.append(outcome.evidence)
                    if on_tool is not None:
                        on_tool(entry, outcome.evidence)
                if stopped_early == "cancelled":
                    break
            known_ids = {e["evidence_id"] for e in evidence if e.get("evidence_id")}
            for finding in prior_findings.values():
                known_ids.update(evidence_ids_in(finding))
            text, _dropped_citations = _strip_unknown_citations(text, known_ids)
            if stopped_early:
                reason = (
                    "the run was cancelled"
                    if stopped_early == "cancelled"
                    else "a model call failed or the step's budget ran out"
                )
                note = f"_This step stopped early ({reason}) after {len(trace)} queries; the figures below are partial._"
                text = f"{note}\n\n{text}".strip() if text.strip() else note
            elif not text.strip() and used_tools:
                text = "This step ran out of tool budget before it could write an answer."
            elif not text.strip():
                raise ProviderError(
                    "The AI model returned an empty answer.", code="provider_empty_response"
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Task %s failed", task.task_id, exc_info=True)
            error = RunError.of(exc)
            text = ""
            provider_str = "none"
            model_str = "setup_required"

        evidence_ids = tuple(dict.fromkeys(e["evidence_id"] for e in evidence))
        payload = {
            "text": text,
            "evidence_id": evidence_ids[0] if evidence_ids else None,
            "stopped_early": stopped_early,
            "evidence": evidence,
            "tool_calls": len(trace),
            "harness_profile": harness["harness_profile_id"],
            "error": error.message if error else None,
        }
        r_hash = hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        attempt = TaskAttemptResult(
            task_id=task.task_id,
            attempt=1,
            generation=generation,
            result_hash=r_hash,
            payload=payload,
            evidence_ids=evidence_ids,
        )
        claim = (
            None
            if error
            else Claim(
                claim_id=f"clm_{task.task_id}",
                label="observation" if evidence and not stopped_early else "unverified_observation",
                statement=clip_statement(text, CLAIM_STATEMENT_CHARS) or "Completed bounded step",
                value=None,
                unit=None,
                currency=None,
                evidence_ids=evidence_ids,
            )
        )
        return SpecialistOutcome(attempt, claim, provider_str, model_str, error, trace)
