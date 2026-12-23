"""Deep Agents task runtime backed by the application's provider and tool services."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
import logging
import threading
import time
import uuid
from typing import Any, Literal

from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool

from app.adapters.orchestration.deep_agents_bridge import (
    BoundedChildContext,
    DEFAULT_HARNESS_PROFILES,
    build_restricted_deep_agent_config,
    compact_child_context,
    estimate_input_tokens,
)
from app.adapters.orchestration.structured_schemas import REVIEW_SCHEMA
from app.adapters.orchestration.tool_manifest import FORBIDDEN_DEFAULT_TOOLS
from app.adapters.orchestration.supervisor import ReviewVerdict, SpecialistOutcome, TaskAttemptResult
from app.adapters.providers.http_utils import parse_strict_json
from app.adapters.providers.langchain_gateway import GatewayChatModel
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult, ToolDefinition
from app.application.services.context_compiler import (
    CLAIM_STATEMENT_CHARS,
    MAX_REVIEW_ITEM_CHARS,
    MAX_REVIEW_ITEMS,
    REPAIR_INPUT_TOKENS,
    bounded_items,
    clip_statement,
    fit_text,
    specialist_context,
)
from app.application.services.analytics_tools import ASK_USER_TOOL, AnalyticsToolbox, ToolErrorCode, ToolOutcome
from app.application.services.routing_service import RoutingService
from app.application.services.text_utils import (
    EVIDENCE_ID_RE as _EVIDENCE_ID_RE,
    clean_single_line,
    clean_text,
    extract_json_object,
    strip_unknown_citations,
)
from app.application import prompts
from app.application.prompts import using_prompt
from app.domain.errors import ClarificationRequired, ProviderError, public_message
from app.domain.models import Claim, TaskNode
from app.domain.providers import AgentRole, RoutingPolicy, role_for_kind
from app.domain.limits import LONG_TEXT_CHARS, MAX_TOOL_ROUNDS, MODEL_CALL_TIMEOUT_SECONDS, STEP_MAX_OUTPUT_TOKENS, STRUCTURED_MAX_OUTPUT_TOKENS

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DirectAnswer:
    """What an analyst who answers the person directly gets in place of a planned step."""

    message: str
    user_reply: str | None
    on_delta: Callable[[str], None]
    on_reset: Callable[[], None]
    correction: str | None = None

# Deep Agents adds `task` only when a step is given subagents, and steps never are: the general-purpose
# subagent is disabled below and no step passes its own. Excluding it here as well keeps the tool off every
# request even if that changes, as the manifest in tool_manifest.py requires.
_TOOL_EXCLUSIONS = frozenset(
    {
        *FORBIDDEN_DEFAULT_TOOLS,
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "delete",
        "glob",
        "grep",
        "write_todos",
        "read_todos",
        "update_todos",
    }
)
_PROFILE_READY = False
_PROFILE_LOCK = threading.Lock()


def _register_restricted_profile() -> None:
    global _PROFILE_READY
    if _PROFILE_READY:
        return
    with _PROFILE_LOCK:
        if _PROFILE_READY:
            return
        register_harness_profile(
            "analytics_gateway",
            HarnessProfile(
                excluded_tools=_TOOL_EXCLUSIONS,
                general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
            ),
        )
        _PROFILE_READY = True


def _to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(block["text"])
            for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        )
    return str(content or "")


def _strip_unknown_citations(text: str, known_ids: set[str]) -> str:
    return strip_unknown_citations(text, known_ids)[0]


def _parse_json_object(text: str) -> dict[str, Any]:
    return extract_json_object(text, error_message="Expected a JSON object")


def _langchain_tool(
    definition: ToolDefinition,
    toolbox: AnalyticsToolbox,
    *,
    on_tool: Callable[[dict[str, Any], dict[str, Any] | None], None] | None,
    should_cancel: Callable[[], bool] | None,
    trace: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    calls_left: Callable[[], int] | None = None,
) -> StructuredTool:
    def execute(**arguments: Any) -> str:
        if should_cancel is not None and should_cancel():
            raise RuntimeError("The investigation run was cancelled")
        call = ToolCallResult(
            call_id=f"call_{uuid.uuid4().hex[:12]}",
            tool_name=definition.name,
            arguments=arguments,
        )
        if calls_left is not None and calls_left() <= 0:
            outcome: ToolOutcome = toolbox.failure(
                definition.name,
                "This step used its share of the tool calls; answer with the results you have.",
                ToolErrorCode.LIMIT_EXCEEDED,
            )
        else:
            outcome = toolbox.execute(call)
        entry = {**outcome.summary, "call_index": len(trace) + 1}
        trace.append(entry)
        if outcome.evidence is not None:
            evidence.append(outcome.evidence)
        if on_tool is not None:
            on_tool(entry, outcome.evidence)
        return outcome.content

    return StructuredTool(
        name=definition.name,
        description=definition.description,
        args_schema=definition.parameters_schema,
        func=execute,
    )


class _AskUser:
    """One question to the person per run: asking pauses the run, and the same call returns their reply when it goes on."""

    def __init__(self, user_reply: str | None, *, may_ask: bool = True) -> None:
        self.may_ask = may_ask and user_reply is None
        self.waiting_reply = user_reply

    def ask(self, question: str) -> str:
        if self.waiting_reply is not None:
            reply, self.waiting_reply = self.waiting_reply, None
            return json.dumps({"status": "success", "reply": reply}, ensure_ascii=False)
        prompt = clean_text(question, limit=LONG_TEXT_CHARS)
        if self.may_ask and prompt:
            raise ClarificationRequired(prompt)
        return json.dumps(
            {
                "status": "denied" if prompt else "failed",
                "safe_message": "The person can't be asked now. Take the most likely reading and name your choice in the reply."
                if prompt
                else "Write the question.",
            }
        )

    def as_tool(self) -> StructuredTool:
        return StructuredTool(
            name=ASK_USER_TOOL.name,
            description=ASK_USER_TOOL.description,
            args_schema=ASK_USER_TOOL.parameters_schema,
            func=self.ask,
        )


def _rounds_since_reply(messages: list[Any]) -> int:
    rounds = 0
    for message in messages:
        kind = getattr(message, "type", None)
        calls = getattr(message, "tool_calls", ()) if kind == "ai" else ()
        if kind == "human" or any(call["name"] == ASK_USER_TOOL.name for call in calls):
            rounds = 0
        elif calls:
            rounds += 1
    return rounds


def _review_verdict(result: Any) -> tuple[ReviewVerdict, str]:
    if not isinstance(result, dict) or not isinstance(result.get("approved"), bool):
        raise ValueError("The evidence reviewer returned an invalid verdict")
    gaps = result.get("gaps", [])
    contradictions = result.get("contradictions", [])
    if (
        not isinstance(gaps, list)
        or any(not isinstance(gap, str) for gap in gaps)
        or not isinstance(contradictions, list)
        or any(not isinstance(item, str) for item in contradictions)
    ):
        raise ValueError("The evidence reviewer returned invalid gaps")
    bounded_gaps = bounded_items(gaps, MAX_REVIEW_ITEMS, MAX_REVIEW_ITEM_CHARS)
    bounded_contradictions = bounded_items(contradictions, MAX_REVIEW_ITEMS, MAX_REVIEW_ITEM_CHARS)
    verdict = ReviewVerdict(
        approved=result["approved"] and not bounded_gaps and not bounded_contradictions,
        gaps=bounded_gaps,
        contradictions=bounded_contradictions,
    )
    return verdict, str(result.get("summary") or "Evidence review completed.").strip()


class DeepAgentTaskRunner:
    """Run one specialist using Deep Agents while retaining gateway/tool policy."""

    def __init__(self, routing_service: RoutingService) -> None:
        self._routing = routing_service
        self._checkpointer: Any | None = None
        _register_restricted_profile()

    def run_structured(
        self,
        *,
        role: AgentRole,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        run_id: str,
        policy: RoutingPolicy,
        deadline: float | None = None,
        should_cancel: Callable[[], bool] | None = None,
        max_output_tokens: int = STRUCTURED_MAX_OUTPUT_TOKENS,
    ) -> tuple[dict[str, Any], str, str]:
        if should_cancel is not None and should_cancel():
            raise RuntimeError("The investigation run was cancelled")
        messages = ({"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt})
        remaining = 60 if deadline is None else int(deadline - time.monotonic())
        response = self._routing.execute_step(
            request=ModelRequest(
                request_id=f"struct_{uuid.uuid4().hex[:12]}",
                run_id=run_id,
                role=role,
                model_id="",
                messages=messages,
                structured_schema=schema,
                max_output_tokens=max_output_tokens,
                timeout_seconds=max(10, min(60, remaining)),
            ),
            policy=policy,
            estimated_input_tokens=estimate_input_tokens(messages),
            deadline=deadline,
        )
        data = response.structured_output if isinstance(response.structured_output, dict) else parse_strict_json(response.text, schema)
        return data, response.provider_id.value, response.model_id

    def run_text(
        self,
        *,
        role: AgentRole,
        system_prompt: str,
        user_prompt: str,
        run_id: str,
        policy: RoutingPolicy,
        on_delta: Callable[[str], None],
        on_reset: Callable[[], None],
        deadline: float | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> tuple[str, str, str]:
        if should_cancel is not None and should_cancel():
            raise RuntimeError("The investigation run was cancelled")
        messages = ({"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt})
        remaining = 120 if deadline is None else int(deadline - time.monotonic())
        response = self._routing.execute_step(
            request=ModelRequest(
                request_id=f"text_{uuid.uuid4().hex[:12]}",
                run_id=run_id,
                role=role,
                model_id="",
                messages=messages,
                max_output_tokens=STEP_MAX_OUTPUT_TOKENS,
                timeout_seconds=max(30, min(120, remaining)),
            ),
            policy=policy,
            estimated_input_tokens=estimate_input_tokens(messages),
            on_delta=on_delta,
            on_reset=on_reset,
            deadline=deadline,
        )
        return response.text, response.provider_id.value, response.model_id

    def set_checkpointer(self, checkpointer: Any | None) -> None:
        self._checkpointer = checkpointer

    def run_control_agent(
        self,
        *,
        role: AgentRole,
        system_prompt: str,
        user_prompt: str,
        run_id: str,
        policy: RoutingPolicy,
        toolbox: AnalyticsToolbox | None = None,
        on_tool: Callable[[dict[str, Any], dict[str, Any] | None], None] | None = None,
        deadline: float | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> tuple[str, str, str]:
        observed = {"provider": "none", "model": "setup_required"}
        trace: list[dict[str, Any]] = []
        evidence: list[dict[str, Any]] = []

        def observe(response: ModelResponse) -> None:
            observed["provider"] = response.provider_id.value
            observed["model"] = response.model_id

        def timeout_provider() -> int:
            if deadline is None:
                return 120
            remaining = int(deadline - time.monotonic())
            if remaining <= 0:
                raise TimeoutError("The investigation time budget expired")
            return min(120, remaining)

        profile = DEFAULT_HARNESS_PROFILES.get(role)
        allowed_names = set(profile.allowed_tools if profile else ())
        definitions = tuple(
            definition
            for definition in toolbox.definitions
            if definition.name in allowed_names
        ) if toolbox is not None and toolbox.available else ()
        tools = [
            _langchain_tool(
                definition,
                toolbox,
                on_tool=on_tool,
                should_cancel=should_cancel,
                trace=trace,
                evidence=evidence,
            )
            for definition in definitions
        ] if toolbox is not None else []
        harness = build_restricted_deep_agent_config(
            role=role,
            allowed_tools=definitions,
            system_prompt=system_prompt,
        )
        model = GatewayChatModel(
            routing_service=self._routing,
            policy=policy,
            run_id=run_id,
            role=role,
            model_name="analytics-gateway",
            max_output_tokens=STEP_MAX_OUTPUT_TOKENS,
            timeout_seconds=MODEL_CALL_TIMEOUT_SECONDS,
            max_tool_rounds=2 if tools else 1,
            should_cancel=should_cancel,
            timeout_provider=timeout_provider,
            response_observer=observe,
            deadline=deadline,
        )
        agent = create_deep_agent(
            model=model,
            tools=tools,
            system_prompt=harness["system_prompt"],
            subagents=[],
            name=f"analytics_{role.value}",
        )
        result = agent.invoke({"messages": [{"role": "user", "content": user_prompt}]})
        messages = result.get("messages", [])
        final_message = next(
            (
                message
                for message in reversed(messages)
                if getattr(message, "type", None) == "ai" and not getattr(message, "tool_calls", ())
            ),
            None,
        )
        text = _to_text(getattr(final_message, "content", ""))
        if observed["provider"] == "none" and final_message is not None:
            metadata = getattr(final_message, "response_metadata", {})
            observed["provider"] = str(metadata.get("provider") or "none")
            observed["model"] = str(metadata.get("model_name") or "setup_required")
        if not text.strip():
            raise RuntimeError("The model returned an empty answer")
        return text, observed["provider"], observed["model"]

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
        deadline: float | None = None,
        on_tool: Callable[[dict[str, Any], dict[str, Any] | None], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        evidence_lookup: Callable[[str], dict[str, Any] | None] | None = None,
        task_history_loader: Callable[[str], tuple[list[dict[str, Any]], list[dict[str, Any]]]] | None = None,
        token_budget: int | None = None,
        max_model_attempts: int | None = None,
        dataset: str = "",
        direct: DirectAnswer | None = None,
    ) -> SpecialistOutcome:
        role = role_for_kind(task.kind)
        profile = DEFAULT_HARNESS_PROFILES.get(role)
        allowed_names = set(profile.allowed_tools if profile else ())
        definitions = tuple(
            definition
            for definition in toolbox.definitions
            if definition.name in allowed_names
        ) if toolbox.available else ()

        clean_task_obj = clean_single_line(task.objective, limit=300)
        if direct is not None:
            template = prompts.ANALYST
        elif not definitions:
            template = prompts.SPECIALIST_NO_DATA
        elif role == AgentRole.EVIDENCE_REVIEWER:
            template = prompts.EVIDENCE_REVIEWER
        else:
            template = prompts.SPECIALIST
        harness = build_restricted_deep_agent_config(
            role=role,
            allowed_tools=definitions,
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
                acceptance_criteria="; ".join(task.acceptance_criteria) or "All numbers backed by evidence_ids",
                bounded_summary=clean_task_obj,
            ),
            gateway_bridge=None,
        )
        context = specialist_context(
            task_summary=child_ctx.bounded_summary,
            criteria=child_ctx.acceptance_criteria,
            question=clean_text(question),
            prior_findings=[(dep, str(prior_findings[dep]).strip()) for dep in task.required_inputs if prior_findings.get(dep)],
            tool_calls=remaining_tools,
        )
        if context.trimmed or context.dropped:
            logger.info("Task %s context trimmed %s, dropped %s", task.task_id, context.trimmed, context.dropped)
        # The objective is planner output shaped by data (column names, notes, earlier turns), so it travels in the
        # user message ("Assigned Step Task") and never in the system prompt, which stays fixed text.
        prompt = f"{harness['system_prompt']}\n\nTask {task.task_id}\nDataset snapshot: {task.snapshot_id}"
        message = f"{dataset}\n\n{context.text}".strip()
        if direct is not None:
            prompt, message = template.text, direct.message
        correction = direct.correction if direct is not None else None
        ask_user = _AskUser(direct.user_reply if direct is not None else None, may_ask=correction is None)

        trace: list[dict[str, Any]] = []
        restored_calls = 0
        evidence: list[dict[str, Any]] = []
        observed: dict[str, str] = {"provider": "none", "model": "setup_required"}
        stopped_early: str | None = None
        error: str | None = None
        interruption = ""
        review_verdict: ReviewVerdict | None = None

        def observe(response: ModelResponse) -> None:
            observed["provider"] = response.provider_id.value
            observed["model"] = response.model_id

        def timeout_provider() -> int:
            if deadline is None:
                return 120
            remaining = int(deadline - time.monotonic())
            if remaining <= 0:
                raise TimeoutError("The investigation time budget expired")
            return min(120, remaining)

        model = GatewayChatModel(
            routing_service=self._routing,
            policy=policy,
            run_id=run_id,
            role=role,
            model_name="analytics-gateway",
            max_output_tokens=STEP_MAX_OUTPUT_TOKENS,
            timeout_seconds=MODEL_CALL_TIMEOUT_SECONDS,
            max_tool_rounds=MAX_TOOL_ROUNDS,
            should_cancel=should_cancel,
            timeout_provider=timeout_provider,
            response_observer=observe,
            deadline=deadline,
            token_budget=token_budget,
            attempts_left=(
                (lambda: max_model_attempts - self._routing.attempts_used(run_id)) if max_model_attempts is not None else None
            ),
            seconds_left=lambda: None if deadline is None else deadline - time.monotonic(),
            on_delta=direct.on_delta if direct is not None else None,
            on_reset=direct.on_reset if direct is not None else None,
        )

        try:
            _register_restricted_profile()
            tools = [
                _langchain_tool(
                    definition,
                    toolbox,
                    on_tool=on_tool,
                    should_cancel=should_cancel,
                    trace=trace,
                    evidence=evidence,
                    calls_left=lambda: remaining_tools + restored_calls - len(trace),
                )
                for definition in definitions
            ]
            if direct is not None and tools:
                tools.append(ask_user.as_tool())
            agent = create_deep_agent(
                model=model,
                tools=tools,
                system_prompt=prompt,
                subagents=[],
                checkpointer=self._checkpointer,
                name=f"analytics_{role.value}",
            )
            thread_id = f"{run_id}:{generation}:{task.task_id}"
            agent_config: RunnableConfig = {
                "configurable": {"thread_id": thread_id},
                "recursion_limit": MAX_TOOL_ROUNDS * 2 + 10,
            }
            prior_state = agent.get_state(agent_config) if self._checkpointer is not None else None
            durability: Literal["sync"] | None = "sync" if self._checkpointer is not None else None
            prior_values = getattr(prior_state, "values", {}) or {}
            prior_messages = prior_values.get("messages", []) if isinstance(prior_values, dict) else []
            interrupted = bool(getattr(prior_state, "next", None))
            if correction is not None and not prior_messages:
                raise RuntimeError("The conversation to correct is no longer available")
            if prior_messages:
                model._tool_rounds = min(_rounds_since_reply(prior_messages), MAX_TOOL_ROUNDS) if correction is None or interrupted else 0
                if task_history_loader is not None:
                    restored_trace, restored_evidence = task_history_loader(task.task_id)
                    trace.extend(restored_trace)
                    restored_calls = len(restored_trace)
                    evidence.extend(restored_evidence)
                    toolbox.restore(restored_evidence)
            if not prior_messages or any(getattr(m, "name", None) == ASK_USER_TOOL.name for m in prior_messages):
                ask_user.waiting_reply = None
            with using_prompt(template):
                if interrupted:
                    result = agent.invoke(None, config=agent_config, durability=durability)
                elif prior_messages and correction is None:
                    result = prior_values
                else:
                    result = agent.invoke(
                        {"messages": [{"role": "user", "content": correction or message}]},
                        config=agent_config,
                        durability=durability,
                    )
            messages = result.get("messages", [])
            final_message = next(
                (
                    message
                    for message in reversed(messages)
                    if getattr(message, "type", None) == "ai" and not getattr(message, "tool_calls", ())
                ),
                None,
            )
            text = _to_text(getattr(final_message, "content", ""))
            if getattr(final_message, "additional_kwargs", {}).get("refusal"):
                raise ProviderError("The AI model declined to answer this request", code="model_refused", retryable=False)
            if role == AgentRole.EVIDENCE_REVIEWER:
                try:
                    review_verdict, text = _review_verdict(_parse_json_object(text))
                except (TypeError, ValueError, json.JSONDecodeError):
                    try:
                        with using_prompt(prompts.REVIEW_REPAIR):
                            repaired, _, _ = self.run_structured(
                                role=role,
                                system_prompt=prompts.REVIEW_REPAIR.text,
                                user_prompt=fit_text(text, REPAIR_INPUT_TOKENS),
                                schema=REVIEW_SCHEMA,
                                run_id=run_id,
                                policy=policy,
                                deadline=deadline,
                                should_cancel=should_cancel,
                            )
                        review_verdict, text = _review_verdict(repaired)
                    except Exception:  # noqa: BLE001
                        logger.warning("Review verdict repair failed for task %s", task.task_id, exc_info=True)
                        review_verdict = ReviewVerdict(
                            approved=False,
                            gaps=("The evidence reviewer did not return a valid structured verdict; review the findings again.",),
                        )
                        text = "The evidence reviewer did not return a valid structured verdict."
            if observed["provider"] == "none" and final_message is not None:
                metadata = getattr(final_message, "response_metadata", {})
                observed["provider"] = str(metadata.get("provider") or "none")
                observed["model"] = str(metadata.get("model_name") or "setup_required")
            if evidence_lookup is not None:
                candidate_ids = set(_EVIDENCE_ID_RE.findall(text))
                for item in evidence:
                    if item.get("evidence_id"):
                        candidate_ids.add(str(item["evidence_id"]))
                for evidence_id in candidate_ids:
                    saved = evidence_lookup(evidence_id)
                    if saved is not None and evidence_id not in {str(item.get("evidence_id")) for item in evidence}:
                        evidence.append(saved)
            known_ids = {str(entry["evidence_id"]) for entry in evidence if entry.get("evidence_id")}
            for finding in prior_findings.values():
                known_ids.update(_EVIDENCE_ID_RE.findall(finding))
            text = _strip_unknown_citations(text, known_ids)
            if not text.strip():
                raise RuntimeError("The model returned an empty answer")
        except ClarificationRequired:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Task %s failed", task.task_id, exc_info=True)
            error = public_message(exc)
            if should_cancel is not None and should_cancel():
                stopped_early = "cancelled"
            elif deadline is not None and time.monotonic() >= deadline:
                stopped_early = "deadline_exceeded"
            elif evidence:
                stopped_early = "interrupted"
            text = ""
            if evidence and stopped_early != "cancelled":
                # The queries that already ran are real results. Keep them as an unfinished step
                # instead of failing it, which would also fail every step that depends on it.
                interruption, error = error, None

        if stopped_early:
            unfinished = "This step" if direct is None else "This answer"
            reason = {
                "cancelled": "the run was cancelled",
                "deadline_exceeded": "the time budget expired",
            }.get(stopped_early, f"a model call failed: {interruption}")
            if text.strip():
                note = f"_{unfinished} stopped early ({reason}) after {len(trace)} queries; the figures below are partial._"
                text = f"{note}\n\n{text}".strip()
            else:
                gathered = [
                    f"- {clip_statement(str(item.get('purpose') or item.get('operation') or 'Query'), CLAIM_STATEMENT_CHARS)} [{item['evidence_id']}]"
                    for item in evidence
                    if item.get("evidence_id")
                ]
                text = (
                    f"_{unfinished} stopped early ({reason}) after {len(trace)} queries and did not write a conclusion._"
                    + ("\n\nEvidence it gathered before stopping:\n" + "\n".join(gathered) if gathered else "")
                )

        evidence_ids = tuple(dict.fromkeys(str(e["evidence_id"]) for e in evidence if e.get("evidence_id")))
        payload = {
            "text": text,
            "evidence_id": evidence_ids[0] if evidence_ids else None,
            "stopped_early": stopped_early,
            "evidence": evidence,
            "tool_calls": len(trace),
            "harness_profile": harness["harness_profile_id"],
            "error": error,
        }
        result_hash = hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        attempt = TaskAttemptResult(
            task_id=task.task_id,
            attempt=1,
            generation=generation,
            result_hash=result_hash,
            payload=payload,
            evidence_ids=evidence_ids,
        )
        claim = None if error else Claim(
            claim_id=f"clm_{task.task_id}",
            label="observation" if evidence and not stopped_early else "unverified_observation",
            statement=clip_statement(text, CLAIM_STATEMENT_CHARS) or "Completed bounded step",
            value=None,
            unit=None,
            currency=None,
            evidence_ids=evidence_ids,
        )
        return SpecialistOutcome(
            attempt,
            claim,
            observed["provider"],
            observed["model"],
            error,
            trace,
            review_verdict,
        )

