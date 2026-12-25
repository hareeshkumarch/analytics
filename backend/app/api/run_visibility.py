from typing import Any

from fastapi import HTTPException, Request

from app.api.context import ApiContext
from app.application.services.metric_plan import authorize_metric
from app.domain.errors import DomainError
from app.domain.models import ExecutionRoute, RunStatus


def is_metric(run: dict[str, Any]) -> bool:
    return (run.get("answer") or {}).get("route") == ExecutionRoute.METRIC.value


def require_shareable(run: dict[str, Any]) -> None:
    if is_metric(run):
        raise HTTPException(
            status_code=409, detail="This metric is private to the original selection."
        )


def visible(ctx: ApiContext, request: Request, run: dict[str, Any]) -> bool:
    if not is_metric(run):
        return True
    app = ctx.app
    state = app.state.repo_runs.get_orchestration_state(run["run_id"])
    actor = getattr(request.state, "run_actor", None)
    actor_id = actor.user_id if actor else None
    if "metric" not in state or actor_id != state.get("actor_id"):
        return False
    if run["status"] != RunStatus.COMPLETED.value:
        return True
    try:
        snapshot, semantics = ctx.run_datasets.load(
            run["workspace_id"], run["snapshot_id"], run["semantic_version_id"], include_notes=False
        )
        authorize_metric(state, snapshot, semantics, app.state.container.current_metric_scope)
        return True
    except (DomainError, ValueError):
        return False


def visible_run(
    ctx: ApiContext, request: Request, workspace_id: str, run_id: str
) -> dict[str, Any]:
    state = ctx.app.state
    run: dict[str, Any] | None = state.repo_runs.get_run(run_id) or state.runs.get(run_id)
    if not run or run["workspace_id"] != workspace_id or not visible(ctx, request, run):
        raise HTTPException(status_code=404, detail="Run not found")
    state.runs[run_id] = run
    return run
