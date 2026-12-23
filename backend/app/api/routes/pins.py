import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError

from app.api.schemas import (
    CreatePinRequest,
    RefreshPinRequest,
    RefreshPinsRequest,
    UpdatePinRequest,
    CreateRunRequest,
)
from app.domain.dashboards import DEFAULT_DASHBOARD, pins_on_tab
from app.domain.errors import DomainError, public_message
from app.domain.models import RunMode, RunStatus

from app.api.card_service import ShownAnswer, shown_answer
from app.api.context import ApiContext
from app.api.responses import PinListOut, PinOut, PinRefreshBatchOut, PinRefreshOut
from app.api.routes.cards import public_card
from app.api.support import RUN_LIST_ANSWER_KEYS
from app.application.services.card_spec import as_moment
from app.application.services.orchestration_service import PRIOR_TURNS
from app.application.services.verification import headline_value

logger = logging.getLogger(__name__)

SCHEDULE_INTERVALS = {"daily": timedelta(days=1), "weekly": timedelta(days=7)}

ACTIVE_STATUSES = {RunStatus.QUEUED.value, RunStatus.RUNNING.value, RunStatus.AWAITING_INPUT.value}
CARDS_AT_ONCE = 4


def newer_approved_version(snapshots: list[dict[str, Any]], snapshot: dict[str, Any] | None) -> int | None:
    """Highest approved version of the same source that is newer than `snapshot`, if there is one."""
    if not snapshot:
        return None
    versions = [
        int(s["version"])
        for s in snapshots
        if s["source_id"] == snapshot["source_id"] and s.get("approved") and int(s["version"]) > int(snapshot["version"])
    ]
    return max(versions, default=None)


def register(ctx: ApiContext) -> APIRouter:
    router = APIRouter()
    app = ctx.app
    _db_unavailable = ctx.db_unavailable
    _snapshot_record = ctx.snapshot_record
    _newest_approved_in_source = ctx.newest_approved_in_source
    warmer = ctx.card_warmer

    def _alert_state(pin: dict[str, Any], shown: ShownAnswer, result: dict[str, Any] | None) -> dict[str, Any]:
        """The headline figure on display, and whether it crosses the pin's threshold."""
        if result:
            value = (result["headline"] or {}).get("value")
            figure = None if value is None else Decimal(str(value))
        elif shown.part:
            figure = None
        else:
            figure = headline_value((shown.run or {}).get("answer") or {})
        alert = pin.get("alert") if isinstance(pin.get("alert"), dict) else None
        triggered: bool | None = None
        if alert and figure is not None:
            threshold = Decimal(str(alert["value"]))
            triggered = figure > threshold if alert["direction"] == "above" else figure < threshold
        return {"alert": alert, "headline_value": float(figure) if figure is not None else None, "alert_triggered": triggered}

    def _latest_status(latest: dict[str, Any] | None, result: dict[str, Any] | None) -> str | None:
        """How the newest answer is going. A failed one stops counting once the saved queries have run since."""
        if latest is None:
            return None
        failed = latest["status"] == RunStatus.FAILED.value
        if failed and result and as_moment(result["executed_at"]) > as_moment(latest["created_at"]):
            return None
        return str(latest["status"])

    def _cards_later(workspace_id: str, answers: dict[str, ShownAnswer], later: BackgroundTasks) -> dict[str, dict[str, Any]]:
        cards, unbuilt = ctx.cards.cached(workspace_id, answers)
        behind = ctx.cards.behind_the_calendar(workspace_id, {pin_id: card for pin_id, card in cards.items() if pin_id not in unbuilt})
        claimed = warmer.claim([*unbuilt, *behind])
        if claimed:
            builds = {pin_id: answers[pin_id] for pin_id in unbuilt if pin_id in claimed}
            later.add_task(warmer.warm, workspace_id, builds, {pin_id: cards[pin_id] for pin_id in behind if pin_id in claimed})
        return {pin_id: card for pin_id, card in cards.items() if pin_id not in unbuilt}

    def _describe_pins(workspace_id: str, pins: list[dict[str, Any]], later: BackgroundTasks | None = None) -> list[dict[str, Any]]:
        """Add what a dashboard card shows: the answer and figures on display, their dataset, and whether newer data exists."""
        run_ids = {p["run_id"] for p in pins} | {p["latest_run_id"] for p in pins if p.get("latest_run_id")}
        runs = app.state.repo_runs.get_runs_by_ids(sorted(run_ids)) if run_ids else {}
        snapshots = app.state.repo_snapshots.list_snapshots(workspace_id) if pins else []
        by_id = {s["snapshot_id"]: s for s in snapshots}
        answers = {p["pin_id"]: shown_answer(p, runs.get(p["run_id"]), runs.get(p.get("latest_run_id") or "")) for p in pins}
        if not pins:
            cards: dict[str, dict[str, Any]] = {}
        elif later is None:
            cards = ctx.cards.cards_for(workspace_id, answers)
        else:
            cards = _cards_later(workspace_id, answers, later)
        working = warmer.working()
        described = []
        for pin in pins:
            latest = runs.get(pin.get("latest_run_id") or "")
            shown, card = answers[pin["pin_id"]], cards.get(pin["pin_id"])
            run, result = shown.run, card["result"] if card else None
            snapshot = by_id.get((result or run or {}).get("snapshot_id") or "")
            described.append(
                {
                    **pin,
                    "part": pin["part"] or None,
                    "shown_part": shown.part or None,
                    "shown_run": (
                        {**run, "answer": {k: run["answer"][k] for k in RUN_LIST_ANSWER_KEYS if k in run["answer"]}} if run else None
                    ),
                    "latest_run_status": _latest_status(latest, result),
                    "snapshot": snapshot,
                    "newer_version": newer_approved_version(snapshots, snapshot),
                    "card": public_card(card) if card else None,
                    "card_building": pin["pin_id"] in working,
                    **_alert_state(pin, shown, result),
                }
            )
        return described

    def _dashboard(workspace_id: str, dashboard_id: str) -> dict[str, Any]:
        dashboard: dict[str, Any] | None = app.state.repo_dashboards.get_dashboard(workspace_id, dashboard_id)
        if dashboard is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        return dashboard

    def _same_pin(workspace_id: str, dashboard_id: str, run_id: str, part: str) -> dict[str, Any] | None:
        pins: list[dict[str, Any]] = app.state.repo_pins.list_pins(workspace_id, dashboard_id)
        return next((pin for pin in pins if (pin["run_id"], pin["part"]) == (run_id, part)), None)

    @router.get("/api/v1/workspaces/{workspace_id}/pins", response_model=PinListOut, response_model_exclude_unset=True)
    def list_pins(
        workspace_id: str,
        later: BackgroundTasks,
        dashboard_id: str | None = Query(None, description="Only this dashboard's cards; `default` is the workspace's default one."),
        tab_id: str | None = Query(None, description="Only the cards on this tab. The others aren't loaded or run."),
        pin_ids: list[str] | None = Query(None, description="Only these cards of the dashboard, such as those its event stream said changed."),
    ) -> dict[str, Any]:
        try:
            if dashboard_id is None:
                return {"pins": _describe_pins(workspace_id, app.state.repo_pins.list_pins(workspace_id), later)}
            dashboard = _dashboard(workspace_id, dashboard_id)
            pins = app.state.repo_pins.list_pins(workspace_id, dashboard["dashboard_id"])
            if tab_id is not None:
                on_tab = pins_on_tab(dashboard["layout"], tab_id, [pin["pin_id"] for pin in pins])
                if on_tab is None:
                    raise HTTPException(status_code=404, detail="This tab is no longer on the dashboard")
                pins = [pin for pin in pins if pin["pin_id"] in on_tab]
            if pin_ids is not None:
                pins = [pin for pin in pins if pin["pin_id"] in pin_ids]
            return {"pins": _describe_pins(workspace_id, pins, later)}
        except SQLAlchemyError as exc:
            logger.exception("Failed to query pins from DB")
            raise _db_unavailable("load pinned answers") from exc

    @router.post("/api/v1/workspaces/{workspace_id}/pins", status_code=201, response_model=PinOut, response_model_exclude_unset=True)
    def create_pin(workspace_id: str, payload: CreatePinRequest) -> dict[str, Any]:
        run_rec = app.state.repo_runs.get_run(payload.run_id)
        if run_rec:
            app.state.runs[payload.run_id] = run_rec
        else:
            run_rec = app.state.runs.get(payload.run_id)
        if not run_rec or run_rec.get("workspace_id") != workspace_id:
            raise HTTPException(status_code=404, detail="Run not found in this workspace")
        if run_rec.get("status") != RunStatus.COMPLETED.value:
            raise HTTPException(status_code=409, detail="Only completed runs can be pinned")
        part, charts = payload.part or "", (run_rec.get("answer") or {}).get("charts") or []
        if part and part not in {str(chart["evidence_id"]) for chart in charts}:
            raise HTTPException(status_code=422, detail="That chart isn't in this answer")
        try:
            dashboard = _dashboard(workspace_id, payload.dashboard_id or DEFAULT_DASHBOARD)
            existing = _same_pin(workspace_id, dashboard["dashboard_id"], payload.run_id, part)
        except SQLAlchemyError as exc:
            logger.exception("Failed to check existing pins in DB")
            raise _db_unavailable("check existing pins") from exc
        if existing:
            return _describe_pins(workspace_id, [existing])[0]
        pin_id = f"pin_{uuid.uuid4().hex[:10]}"
        try:
            res = app.state.repo_pins.create_pin(
                pin_id=pin_id,
                workspace_id=workspace_id,
                title=payload.title,
                # The question the pinned run actually answered; the client's copy is only a fallback.
                question_text=str(run_rec.get("question") or "").strip() or payload.question_text,
                run_id=payload.run_id,
                dashboard_id=dashboard["dashboard_id"],
                part=part,
            )
        except SQLAlchemyError as exc:
            logger.exception("Failed to create pin in DB")
            raise _db_unavailable("pin the answer") from exc
        return _describe_pins(workspace_id, [res])[0]

    @router.delete("/api/v1/workspaces/{workspace_id}/pins/{pin_id}")
    def delete_pin(workspace_id: str, pin_id: str) -> dict[str, Any]:
        try:
            removed = app.state.repo_pins.delete_pin(workspace_id, pin_id)
        except SQLAlchemyError as exc:
            logger.exception("Failed to delete pin in DB")
            raise _db_unavailable("remove the pin") from exc
        if not removed:
            raise HTTPException(status_code=404, detail="Pin not found")
        return {"pin_id": pin_id, "deleted": True}

    def _destination(workspace_id: str, pin_id: str, dashboard_id: str) -> str:
        dashboard = _dashboard(workspace_id, dashboard_id)
        moved = next((p for p in app.state.repo_pins.list_pins(workspace_id) if p["pin_id"] == pin_id), None)
        if moved is None:
            raise HTTPException(status_code=404, detail="Pin not found")
        there = _same_pin(workspace_id, dashboard["dashboard_id"], moved["run_id"], moved["part"])
        if there and there["pin_id"] != pin_id:
            raise HTTPException(status_code=409, detail=f"This is already on “{dashboard['name']}”.")
        return str(dashboard["dashboard_id"])

    @router.patch("/api/v1/workspaces/{workspace_id}/pins/{pin_id}", response_model=PinOut, response_model_exclude_unset=True)
    def update_pin(workspace_id: str, pin_id: str, payload: UpdatePinRequest) -> dict[str, Any]:
        changes: dict[str, Any] = {}
        if payload.title is not None:
            clean_title = " ".join(payload.title.split())
            if not clean_title:
                raise HTTPException(status_code=422, detail="Pin title cannot be blank")
            changes["title"] = clean_title
        if payload.auto_refresh is not None:
            changes["auto_refresh"] = payload.auto_refresh
        if payload.schedule is not None:
            changes["schedule"] = payload.schedule
            # The first scheduled run is one full interval away; "off" clears the slot.
            changes["next_run_at"] = (
                (datetime.now(timezone.utc) + SCHEDULE_INTERVALS[payload.schedule]).isoformat() if payload.schedule in SCHEDULE_INTERVALS else None
            )
        if payload.alert is not None:
            changes["alert"] = {"direction": payload.alert.direction, "value": payload.alert.value}
        elif payload.clear_alert:
            changes["alert"] = None
        try:
            if payload.dashboard_id is not None:
                changes["dashboard_id"] = _destination(workspace_id, pin_id, payload.dashboard_id)
            if not app.state.repo_pins.update_pin_state(workspace_id, pin_id, changes):
                raise HTTPException(status_code=404, detail="Pin not found")
            pins = [p for p in app.state.repo_pins.list_pins(workspace_id) if p["pin_id"] == pin_id]
            if not pins:
                raise HTTPException(status_code=404, detail="Pin not found")
            return _describe_pins(workspace_id, pins)[0]
        except SQLAlchemyError as exc:
            logger.exception("Failed to update pin")
            raise _db_unavailable("update the pin") from exc

    async def _start_refresh(workspace_id: str, pin: dict[str, Any], trigger: str, *, ask_again: bool = False) -> dict[str, Any]:
        """Re-run a pin's saved queries, or ask its question again when they weren't saved or a new answer is wanted."""
        pin_id = pin["pin_id"]
        latest_id = pin.get("latest_run_id")
        latest = await asyncio.to_thread(app.state.repo_runs.get_run, latest_id) if latest_id else None
        original_run = await asyncio.to_thread(app.state.repo_runs.get_run, pin["run_id"])
        if not ask_again:
            shown = {pin_id: shown_answer(pin, original_run, latest)}
            card = (await asyncio.to_thread(ctx.cards.cards_for, workspace_id, shown)).get(pin_id)
            if card is not None and card["spec"] is not None:
                await asyncio.to_thread(ctx.cards.rerun, card, trigger)
                return {"pin_id": pin_id, "refresh_run_id": None, "status": RunStatus.COMPLETED.value, "already_running": False}
        if latest and latest.get("status") in ACTIVE_STATUSES:
            # A new answer is already on its way: hand that one back instead of paying for a second.
            return {"pin_id": pin_id, "refresh_run_id": latest_id, "status": latest["status"], "already_running": True}
        try:
            mode = RunMode(str((original_run or {}).get("mode", RunMode.QUICK.value)))
        except ValueError:
            mode = RunMode.QUICK
        # A pinned follow-up ("and by region?") means nothing on its own: re-run it with the turns that came before it
        # in its conversation, the same context it was first answered in. Ask the run's own question, not the pin's
        # stored copy.
        context_turns = (
            await asyncio.to_thread(
                app.state.repo_runs.conversation_turns,
                workspace_id,
                str(original_run.get("conversation_id") or ""),
                str(original_run["run_id"]),
                PRIOR_TURNS,
            )
            if original_run
            else []
        )
        question = str((original_run or {}).get("question") or "").strip() or pin["question_text"]
        pinned_snapshot = await asyncio.to_thread(_snapshot_record, (original_run or {}).get("snapshot_id"))
        newest = (
            await asyncio.to_thread(_newest_approved_in_source, workspace_id, pinned_snapshot["source_id"])
            if pinned_snapshot
            else None
        )
        refreshed = await ctx.create_run(
            workspace_id,
            CreateRunRequest(
                question=question,
                mode=mode,
                background_async=True,
                snapshot_id=newest["snapshot_id"] if newest else None,
            ),
            idempotency_key=None,
            context_turns=context_turns,
        )
        run_data = json.loads(refreshed.body)
        await asyncio.to_thread(
            app.state.repo_pins.update_pin_state, workspace_id, pin_id, {"latest_run_id": run_data["run_id"]}
        )
        return {"pin_id": pin_id, "refresh_run_id": run_data["run_id"], "status": run_data["status"], "already_running": False}

    async def _refresh_each(workspace_id: str, pins: list[dict[str, Any]], trigger: str) -> dict[str, list[dict[str, Any]]]:
        """Re-run several described pins. One that can't be re-run is reported and never stops the rest."""
        refreshed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        slots = asyncio.Semaphore(CARDS_AT_ONCE)

        async def refresh(pin: dict[str, Any]) -> None:
            async with slots:
                try:
                    refreshed.append(await _start_refresh(workspace_id, pin, trigger))
                except HTTPException as exc:
                    failed.append({"pin_id": pin["pin_id"], "detail": str(exc.detail)})
                except Exception as exc:  # noqa: BLE001
                    if not isinstance(exc, DomainError):
                        logger.exception("Re-run of pin %s failed", pin["pin_id"])
                    failed.append({"pin_id": pin["pin_id"], "detail": public_message(exc)})

        repeatable = {p["pin_id"] for p in pins if (p["card"] or {}).get("repeatable")}
        await asyncio.gather(*(refresh(p) for p in pins if p["pin_id"] in repeatable))
        # Questions for the AI are asked one by one, so each sees what is left of the daily limits.
        for pin in pins:
            if pin["pin_id"] not in repeatable:
                await refresh(pin)
        return {"refreshed": refreshed, "failed": failed}

    @router.post("/api/v1/workspaces/{workspace_id}/pins/refresh", status_code=202, response_model=PinRefreshBatchOut)
    async def refresh_pins(workspace_id: str, payload: RefreshPinsRequest) -> dict[str, Any]:
        wanted = set(payload.pin_ids) if payload.pin_ids is not None else None
        try:
            pins = await asyncio.to_thread(app.state.repo_pins.list_pins, workspace_id)
            named = [pin for pin in pins if wanted is None or pin["pin_id"] in wanted]
            described = await asyncio.to_thread(_describe_pins, workspace_id, named)
        except SQLAlchemyError as exc:
            logger.exception("Failed to load pins for a batch refresh")
            raise _db_unavailable("re-run pinned answers") from exc
        targets = [p for p in described if wanted is not None or p["newer_version"] is not None]
        return await _refresh_each(workspace_id, targets, "manual")

    async def _refresh_pin(workspace_id: str, pin_id: str, trigger: str, *, ask_again: bool = False) -> dict[str, Any]:
        pins = await asyncio.to_thread(app.state.repo_pins.list_pins, workspace_id)
        pin = next((p for p in pins if p["pin_id"] == pin_id), None)
        if not pin:
            raise HTTPException(status_code=404, detail="Pin not found")
        return await _start_refresh(workspace_id, pin, trigger, ask_again=ask_again)

    @router.post("/api/v1/workspaces/{workspace_id}/pins/{pin_id}/refresh", status_code=202, response_model=PinRefreshOut)
    async def refresh_pin(workspace_id: str, pin_id: str, payload: RefreshPinRequest | None = None) -> dict[str, Any]:
        return await _refresh_pin(workspace_id, pin_id, "manual", ask_again=bool(payload and payload.ask_again))

    async def _auto_refresh_pins(workspace_id: str, snapshot_id: str) -> list[str]:
        approved = await asyncio.to_thread(_snapshot_record, snapshot_id)
        if not approved:
            return []
        pins = [p for p in await asyncio.to_thread(app.state.repo_pins.list_pins, workspace_id) if p.get("auto_refresh")]
        behind: list[dict[str, Any]] = []
        for pin in await asyncio.to_thread(_describe_pins, workspace_id, pins):
            bound_id = pin["snapshot"]["snapshot_id"] if pin["snapshot"] else None
            if not (pin["card"] or {}).get("repeatable"):
                # A failed re-run on the newest data is not tried again each time that data is approved.
                current = await asyncio.to_thread(app.state.repo_runs.get_run, pin.get("latest_run_id") or pin["run_id"])
                bound_id = (current or {}).get("snapshot_id")
            bound = await asyncio.to_thread(_snapshot_record, bound_id)
            if bound and bound["source_id"] == approved["source_id"] and int(bound["version"]) < int(approved["version"]):
                behind.append(pin)
        outcome = await _refresh_each(workspace_id, behind, "new_data")
        for failure in outcome["failed"]:
            logger.warning("Automatic re-run of pin %s failed: %s", failure["pin_id"], failure["detail"])
        return [item["pin_id"] for item in outcome["refreshed"]]

    async def _run_due_pins() -> list[str]:
        """Re-run every scheduled pin whose time has come. Safe to call from several processes at once."""
        now = datetime.now(timezone.utc)
        started: list[str] = []
        for due in await asyncio.to_thread(app.state.repo_pins.due_pins, now):
            following = (now + SCHEDULE_INTERVALS[due["schedule"]]).isoformat()
            # Claim the slot first: only the process that moves next_run_at forward starts the run.
            if not await asyncio.to_thread(app.state.repo_pins.claim_due_pin, due["pin_id"], due["next_run_at"], following):
                continue
            try:
                await _refresh_pin(due["workspace_id"], due["pin_id"], "schedule")
                started.append(due["pin_id"])
            except Exception:  # noqa: BLE001
                logger.exception("Scheduled re-run of pin %s failed", due["pin_id"])
        return started

    ctx.run_due_pins = _run_due_pins
    ctx.auto_refresh_pins = _auto_refresh_pins
    return router
