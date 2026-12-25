from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from app.application.ports.query import SnapshotQueryPort
from app.application.services.metric_plan import MetricScope
from app.application.services.orchestration_service import PRIOR_TURNS, context_turns_for
from app.application.services.run_data_gate import RunDataGate
from app.application.services.run_access import run_is_read_only
from app.application.services.run_datasets import RunDatasets
from app.domain.roles import Role


class RunHistory(Protocol):
    def get_orchestration_state(self, run_id: str) -> dict[str, Any]: ...

    def conversation_turns(
        self, workspace_id: str, conversation_id: str, before_run_id: str, limit: int
    ) -> list[dict[str, str]]: ...


@dataclass(frozen=True, slots=True)
class PreparedRun:
    snapshot: dict[str, Any] | None
    semantics: dict[str, Any] | None
    state: dict[str, Any]
    prior_turns: list[dict[str, str]]
    business_timezone: str
    read_only: bool
    gate: RunDataGate


def prepare_run(
    run: Mapping[str, Any],
    *,
    history: RunHistory,
    engine: SnapshotQueryPort,
    scope: MetricScope,
    datasets: RunDatasets,
    current_role: Callable[[str, str], Role | None],
    business_timezone: Callable[[str], str],
) -> PreparedRun:
    run_id, workspace_id = run["run_id"], run["workspace_id"]
    state = history.get_orchestration_state(run_id)
    read_only = run_is_read_only(state, workspace_id, current_role)
    metric = "metric" in state
    snapshot, semantics = datasets.load(
        workspace_id, run.get("snapshot_id") or "", run.get("semantic_version_id") or "", include_notes=not metric
    )
    timezone = business_timezone(workspace_id)
    gate = RunDataGate(
        engine, workspace_id=workspace_id, state=state, snapshot=snapshot, semantics=semantics,
        datasets=datasets, current_role=current_role, scope=scope, read_only=read_only, business_timezone=timezone,
    )
    turns = [] if metric else context_turns_for(state) or history.conversation_turns(
        workspace_id, run.get("conversation_id") or "", run_id, PRIOR_TURNS
    )
    return PreparedRun(
        snapshot, semantics, state, turns, timezone, read_only, gate
    )
