import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api import support
from app.api.context import ApiContext
from app.api.run_visibility import require_shareable
from app.api.responses import DashboardDocumentStateOut, DashboardListOut, DashboardOut, DashboardVersionListOut
from app.api.schemas import (
    CreateDashboardRequest,
    DashboardFromAnswerRequest,
    EditDashboardRequest,
    RestoreVersionRequest,
    SaveLayoutRequest,
    StepDashboardRequest,
    UpdateDashboardRequest,
    checked_document,
)
from app.domain.cards import PART_SEPARATOR
from app.domain.dashboards import MAX_DASHBOARDS
from app.domain.models import RunStatus

logger = logging.getLogger(__name__)

B = "/api/v1/workspaces/{workspace_id}/dashboards"
STREAM_RETRY_MS = 3000
SETTLE_SECONDS = 0.15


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
        require_shareable(run)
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
                {"pin_id": f"pin_{uuid.uuid4().hex[:10]}", "title": card.title.strip(), "question_text": str((item or {}).get("purpose") or run.get("question") or ""), "run_id": chosen.run_id, "part": card.part}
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
        layout = payload.layout.to_domain()
        return _document_state(
            workspace_id,
            dashboard_id,
            "save the dashboard",
            lambda: app.state.repo_dashboards.save_layout(workspace_id, dashboard_id, payload.layout_version, layout, payload.removed_pin_ids),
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
            restored = _found(app.state.repo_dashboards.restore_version(workspace_id, dashboard_id, version, payload.layout_version), "Dashboard version")
        ctx.dashboard_changes.notify(workspace_id)
        return restored

    def _document_state(workspace_id: str, dashboard_id: str, change: str, write: Callable[[], dict[str, Any] | None]) -> dict[str, Any]:
        with _saving(change):
            state = _found(write())
        ctx.dashboard_changes.notify(workspace_id)
        return state

    @router.get(f"{B}/{{dashboard_id}}/document", response_model=DashboardDocumentStateOut)
    def get_document(workspace_id: str, dashboard_id: str) -> dict[str, Any]:
        with _saving("load the dashboard"):
            return _found(app.state.repo_dashboards.document(workspace_id, dashboard_id))

    @router.patch(f"{B}/{{dashboard_id}}/document", response_model=DashboardDocumentStateOut)
    def edit_document(workspace_id: str, dashboard_id: str, payload: EditDashboardRequest) -> dict[str, Any]:
        operations = [operation.to_domain() for operation in payload.operations]
        summary = " ".join(payload.summary.split()) or "Dashboard changed"
        return _document_state(
            workspace_id,
            dashboard_id,
            "change the dashboard",
            lambda: app.state.repo_dashboards.edit_document(workspace_id, dashboard_id, payload.version, operations, summary, "person", checked_document),
        )

    @router.post(f"{B}/{{dashboard_id}}/undo", response_model=DashboardDocumentStateOut)
    def undo(workspace_id: str, dashboard_id: str, payload: StepDashboardRequest) -> dict[str, Any]:
        return _document_state(
            workspace_id,
            dashboard_id,
            "undo the change",
            lambda: app.state.repo_dashboards.step(workspace_id, dashboard_id, payload.version, back=True, checked=checked_document),
        )

    @router.post(f"{B}/{{dashboard_id}}/redo", response_model=DashboardDocumentStateOut)
    def redo(workspace_id: str, dashboard_id: str, payload: StepDashboardRequest) -> dict[str, Any]:
        return _document_state(
            workspace_id,
            dashboard_id,
            "redo the change",
            lambda: app.state.repo_dashboards.step(workspace_id, dashboard_id, payload.version, back=False, checked=checked_document),
        )

    def _marks(workspace_id: str, dashboard_id: str) -> dict[str, Any] | None:
        marks: dict[str, Any] | None = app.state.repo_dashboards.marks(workspace_id, dashboard_id)
        if marks is not None:
            working = ctx.card_warmer.working()
            marks["pins"] = {pin_id: (mark, pin_id in working) for pin_id, mark in marks["pins"].items()}
        return marks

    def _news(before: dict[str, Any], now: dict[str, Any]) -> Iterator[str]:
        if (before["layout_version"], before["dashboard"]) != (now["layout_version"], now["dashboard"]):
            yield _frame("dashboard", {"layout_version": now["layout_version"]})
        changed = sorted(pin_id for pin_id, mark in now["pins"].items() if before["pins"].get(pin_id) != mark)
        removed = sorted(set(before["pins"]) - set(now["pins"]))
        if changed or removed:
            yield _frame("pins", {"changed": changed, "removed": removed})

    @router.get(f"{B}/{{dashboard_id}}/events")
    async def follow_dashboard(workspace_id: str, dashboard_id: str) -> StreamingResponse:
        with _saving("follow the dashboard"):
            followed = str(_found(await asyncio.to_thread(app.state.repo_dashboards.get_dashboard, workspace_id, dashboard_id))["dashboard_id"])

        async def stream() -> AsyncIterator[str]:
            with ctx.dashboard_changes.watching(workspace_id) as woken:
                seen = await asyncio.to_thread(_marks, workspace_id, followed)
                yield f"retry: {STREAM_RETRY_MS}\n\n"
                ends = time.monotonic() + support.SSE_MAX_STREAM_SECONDS
                while seen is not None and time.monotonic() < ends:
                    try:
                        await asyncio.wait_for(woken.wait(), min(support.SSE_HEARTBEAT_SECONDS, max(ends - time.monotonic(), 0)))
                        await asyncio.sleep(SETTLE_SECONDS)
                    except TimeoutError:
                        yield ": heartbeat\n\n"
                    woken.clear()
                    try:
                        now = await asyncio.to_thread(_marks, workspace_id, followed)
                    except SQLAlchemyError:
                        logger.exception("Stopped following dashboard %s", followed)
                        return
                    if now is None:
                        yield _frame("gone", {})
                        return
                    for frame in _news(seen, now):
                        yield frame
                    seen = now

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})

    return router


def _frame(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
