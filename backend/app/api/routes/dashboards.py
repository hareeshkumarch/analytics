import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.api.context import ApiContext
from app.api.responses import DashboardListOut, DashboardOut, DashboardVersionListOut
from app.api.schemas import CreateDashboardRequest, DashboardFromAnswerRequest, RestoreVersionRequest, SaveLayoutRequest, UpdateDashboardRequest
from app.domain.cards import PART_SEPARATOR
from app.domain.dashboards import MAX_DASHBOARDS
from app.domain.models import RunStatus

logger = logging.getLogger(__name__)

B = "/api/v1/workspaces/{workspace_id}/dashboards"


def register(ctx: ApiContext) -> APIRouter:
    router = APIRouter()
    app = ctx.app

    @contextmanager
    def _saving(action: str) -> Iterator[None]:
        try:
            yield
        except SQLAlchemyError as exc:
            logger.exception("Could not %s", action)
            raise ctx.db_unavailable(action) from exc

    def _found(dashboard: dict[str, Any] | None, what: str = "Dashboard") -> dict[str, Any]:
        if dashboard is None:
            raise HTTPException(status_code=404, detail=f"{what} not found")
        return dashboard

    def _check_name(workspace_id: str, name: str, *, except_id: str | None = None) -> list[dict[str, Any]]:
        dashboards: list[dict[str, Any]] = app.state.repo_dashboards.list_dashboards(workspace_id)
        if any(d["name"].casefold() == name.casefold() and d["dashboard_id"] != except_id for d in dashboards):
            raise HTTPException(status_code=409, detail=f"There is already a dashboard called “{name}”. Choose another name.")
        return dashboards

    def _answer_pins(workspace_id: str, chosen: DashboardFromAnswerRequest) -> list[dict[str, Any]]:
        run = app.state.repo_runs.get_run(chosen.run_id)
        if not run or run.get("workspace_id") != workspace_id:
            raise HTTPException(status_code=404, detail="Run not found in this workspace")
        if run.get("status") != RunStatus.COMPLETED.value:
            raise HTTPException(status_code=409, detail="Only a finished answer can become a dashboard")
        pins: list[dict[str, Any]] = []
        for card in chosen.cards:
            evidence_id, _, column = card.part.partition(PART_SEPARATOR)
            item = app.state.repo_evidence.get(chosen.run_id, evidence_id)
            rows = (item or {}).get("rows") or []
            fits = item is not None and bool(rows) and (not column or (len(rows) == 1 and column in (item.get("columns") or [])))
            if not fits:
                raise HTTPException(status_code=422, detail=f"“{card.title}” doesn't name a result of this answer")
            if card.part in {pin["part"] for pin in pins}:
                raise HTTPException(status_code=422, detail=f"“{card.title}” is in the list twice")
            pins.append(
                {"pin_id": f"pin_{uuid.uuid4().hex[:10]}", "title": card.title.strip(), "question_text": str(run.get("question") or ""), "run_id": chosen.run_id, "part": card.part}
            )
        return pins

    @router.get(B, response_model=DashboardListOut)
    def list_dashboards(workspace_id: str) -> dict[str, Any]:
        with _saving("load the dashboards"):
            return {"dashboards": app.state.repo_dashboards.list_dashboards(workspace_id)}

    @router.post(B, status_code=201, response_model=DashboardOut, response_model_exclude_unset=True)
    def create_dashboard(workspace_id: str, payload: CreateDashboardRequest) -> dict[str, Any]:
        with _saving("create the dashboard"):
            if len(_check_name(workspace_id, payload.name)) >= MAX_DASHBOARDS:
                raise HTTPException(status_code=409, detail=f"A workspace can have up to {MAX_DASHBOARDS} dashboards. Delete one first.")
            if payload.copy_of:
                return _found(app.state.repo_dashboards.duplicate_dashboard(workspace_id, payload.copy_of, payload.name))
            pins = _answer_pins(workspace_id, payload.from_answer) if payload.from_answer else []
            created: dict[str, Any] = app.state.repo_dashboards.create_dashboard(workspace_id, payload.name, payload.description.strip(), pins)
            return created

    @router.get(f"{B}/{{dashboard_id}}", response_model=DashboardOut, response_model_exclude_unset=True)
    def get_dashboard(workspace_id: str, dashboard_id: str) -> dict[str, Any]:
        with _saving("load the dashboard"):
            return _found(app.state.repo_dashboards.get_dashboard(workspace_id, dashboard_id))

    @router.patch(f"{B}/{{dashboard_id}}", response_model=DashboardOut, response_model_exclude_unset=True)
    def update_dashboard(workspace_id: str, dashboard_id: str, payload: UpdateDashboardRequest) -> dict[str, Any]:
        with _saving("change the dashboard"):
            current = _found(app.state.repo_dashboards.get_dashboard(workspace_id, dashboard_id))
            if payload.name:
                _check_name(workspace_id, payload.name, except_id=current["dashboard_id"])
            changes = payload.model_dump(exclude_none=True)
            return _found(app.state.repo_dashboards.update_dashboard(workspace_id, dashboard_id, changes))

    @router.delete(f"{B}/{{dashboard_id}}")
    def delete_dashboard(workspace_id: str, dashboard_id: str) -> dict[str, Any]:
        with _saving("delete the dashboard"):
            if _found(app.state.repo_dashboards.get_dashboard(workspace_id, dashboard_id))["is_default"]:
                raise HTTPException(status_code=409, detail="This is the default dashboard. Make another one the default first.")
            if not app.state.repo_dashboards.delete_dashboard(workspace_id, dashboard_id):
                raise HTTPException(status_code=404, detail="Dashboard not found")
        return {"dashboard_id": dashboard_id, "deleted": True}

    @router.put(f"{B}/{{dashboard_id}}/layout", response_model=DashboardOut, response_model_exclude_unset=True)
    def save_layout(workspace_id: str, dashboard_id: str, payload: SaveLayoutRequest) -> dict[str, Any]:
        with _saving("save the dashboard"):
            return _found(
                app.state.repo_dashboards.save_layout(
                    workspace_id, dashboard_id, payload.layout_version, payload.layout.to_domain(), payload.removed_pin_ids
                )
            )

    @router.get(f"{B}/{{dashboard_id}}/versions", response_model=DashboardVersionListOut)
    def list_versions(workspace_id: str, dashboard_id: str) -> dict[str, Any]:
        with _saving("load the dashboard's history"):
            versions = app.state.repo_dashboards.list_versions(workspace_id, dashboard_id)
        if versions is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        return {"versions": versions}

    @router.post(f"{B}/{{dashboard_id}}/versions/{{version}}/restore", response_model=DashboardOut, response_model_exclude_unset=True)
    def restore_version(workspace_id: str, dashboard_id: str, version: int, payload: RestoreVersionRequest) -> dict[str, Any]:
        with _saving("restore the dashboard"):
            restored = app.state.repo_dashboards.restore_version(workspace_id, dashboard_id, version, payload.layout_version)
            return _found(restored, "Dashboard version")

    return router
