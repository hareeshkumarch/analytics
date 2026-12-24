import json
from dataclasses import dataclass
from typing import Any

from app.adapters.orchestration.tool_manifest import (
    ALLOWED_ANALYTICAL_TOOLS,
    FORBIDDEN_DEFAULT_TOOLS,
    verify_restricted_tool_manifest,
)
from app.application.ports.providers import ToolDefinition
from app.domain.providers import AgentRole
from app.domain.limits import CHARS_PER_TOKEN


@dataclass(frozen=True, slots=True)
class HarnessProfileSpec:
    profile_id: str
    role: AgentRole
    system_prompt_suffix: str
    allowed_tools: tuple[str, ...]
    excluded_tools: tuple[str, ...] = tuple(sorted(FORBIDDEN_DEFAULT_TOOLS))


DEFAULT_HARNESS_PROFILES: dict[AgentRole, HarnessProfileSpec] = {
    AgentRole.PLANNER: HarnessProfileSpec(
        profile_id="analytics_planner_v1",
        role=AgentRole.PLANNER,
        system_prompt_suffix="Propose a typed, acyclic PlanDAG with minimal sufficient tasks.",
        allowed_tools=("inspect_schema", "remember"),
    ),
    AgentRole.DATA_SPECIALIST: HarnessProfileSpec(
        profile_id="data_specialist_v1",
        role=AgentRole.DATA_SPECIALIST,
        system_prompt_suffix="Use typed QueryIR via run_query_ir; never emit raw SQL or guess missing values.",
        allowed_tools=("inspect_schema", "run_query_ir", "calculate", "explain_change", "remember", "propose_dashboard", "state_assumptions", "read_dashboard", "edit_dashboard"),
    ),
    AgentRole.RECONCILIATION_SPECIALIST: HarnessProfileSpec(
        profile_id="reconciliation_specialist_v1",
        role=AgentRole.RECONCILIATION_SPECIALIST,
        system_prompt_suffix="Verify Decimal totals, duplicates, timing differences, and conflicting evidence.",
        allowed_tools=("inspect_schema", "run_query_ir", "calculate"),
    ),
    AgentRole.EVIDENCE_REVIEWER: HarnessProfileSpec(
        profile_id="evidence_reviewer_v1",
        role=AgentRole.EVIDENCE_REVIEWER,
        system_prompt_suffix="Audit every quantitative claim against evidence_ids, units, and time windows.",
        allowed_tools=("inspect_schema", "run_query_ir", "calculate"),
    ),
    AgentRole.ANSWER_COMPOSER: HarnessProfileSpec(
        profile_id="answer_composer_v1",
        role=AgentRole.ANSWER_COMPOSER,
        system_prompt_suffix="Render final numbers strictly from validated claims; label limitations explicitly.",
        allowed_tools=(),
    ),
}


MIN_ESTIMATED_INPUT_TOKENS = 256


def estimate_input_tokens(
    messages: tuple[dict[str, Any], ...], tools: tuple[ToolDefinition, ...] = ()
) -> int:
    chars = len(json.dumps(list(messages), default=str))
    chars += sum(len(t.name) + len(t.description) + len(json.dumps(t.parameters_schema, default=str)) for t in tools)
    return max(MIN_ESTIMATED_INPUT_TOKENS, chars // CHARS_PER_TOKEN)


def build_restricted_deep_agent_config(
    *,
    role: AgentRole,
    allowed_tools: tuple[ToolDefinition, ...],
    system_prompt: str,
) -> dict[str, Any]:
    tool_names = [t.name for t in allowed_tools]
    verify_restricted_tool_manifest(tool_names)
    profile = DEFAULT_HARNESS_PROFILES.get(role)
    return {
        "role": role.value,
        "harness_profile_id": profile.profile_id if profile else "custom_v1",
        "system_prompt": f"{system_prompt}\n{profile.system_prompt_suffix if profile else ''}".strip(),
        "tools": tool_names,
        "subagents": [],
        "disable_general_purpose_subagent": True,
        "disable_default_filesystem_tools": True,
        "disable_shell_and_interpreter": True,
        "excluded_tools": list(profile.excluded_tools if profile else sorted(FORBIDDEN_DEFAULT_TOOLS)),
        "allowed_tool_set": sorted(ALLOWED_ANALYTICAL_TOOLS),
    }
