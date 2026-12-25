import asyncio
from decimal import Decimal
from datetime import datetime, timezone
import hashlib
import json
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from app.application.runtime_settings import ExecutionMode, metric_runs_enabled, uses_celery
from app.application.services.metric_plan import MetricSelection, plan_metric
from app.application.runtime_settings import execution_mode as execution_mode_setting
from app.domain.events import RunEvent
from app.api.schemas import (
    AddRunMessageRequest,
    ClarifyRunRequest,
    CreateRunRequest,
    MetricRunRequest,
)
from app.domain.errors import (
    BudgetExhaustedError,
    IdempotencyKeyTaken,
    VersionConflictError,
    ValidationError,
)
from app.domain.limits import (
    DEFAULT_GLOBAL_LIMITS,
    MAX_ADDED_MESSAGES,
)
from app.domain.models import RunStatus
from app.domain.run_slots import RunSlots
from app.application.services.run_access import RunActor

from app.api import support
from app.api.support import all_workspaces_daily_quota, start_of_business_day, workspace_daily_quota
from app.api.support import TERMINAL_RUN_STATUSES, SSE_HEARTBEAT_SECONDS, SSE_WORKER_POLL_SECONDS, RUN_PAGE_DEFAULT, RUN_PAGE_MAX, RUN_LIST_ANSWER_KEYS
from app.api.context import ApiContext
from app.api.run_visibility import require_shareable, visible, visible_run
from app.jobs.outbox import dispatch_pending
from app.api.responses import AddedRunMessageOut, CreateRunOut, RunOut, RunPageOut
from app.api.run_context import changed_assumption, on_screen

logger = logging.getLogger(__name__)


def _run_cursor(run: dict[str, Any]) -> str:
    return f"{run['created_at']}|{run['run_id']}"


def _parse_run_cursor(cursor: str) -> tuple[datetime, str | None]:
    stamp, _, run_id = cursor.partition("|")
    try:
        return datetime.fromisoformat(stamp), run_id or None
    except ValueError as exc:
        raise ValidationError(
            "The 'before' cursor is not valid", field_errors={"query.before": "Pass next_before from the previous page."}
        ) from exc


def register(ctx: ApiContext) -> APIRouter:
    router = APIRouter()
    app = ctx.app
    _db_unavailable = ctx.db_unavailable
    _run_lock = ctx.run_lock
    _publish_event = ctx.publish_event
    _publish_api_event = ctx.publish_api_event
    _broadcast_persisted_event = ctx.broadcast_persisted_event
    _resolve_binding = ctx.resolve_binding

    def _replay(previous: tuple[str, int, dict[str, Any]], payload_hash: str) -> JSONResponse:
        prev_hash, prev_code, prev_resp = previous
        if prev_hash != payload_hash:
            raise HTTPException(status_code=409, detail="Idempotency-Key reused with different payload")
        return JSONResponse(status_code=prev_code, content=prev_resp)

    @router.post("/api/v1/workspaces/{workspace_id}/runs", status_code=202, response_model=CreateRunOut, response_model_exclude_unset=True)
    async def create_run(
        workspace_id: str,
        payload: CreateRunRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None),
    ) -> JSONResponse:
        return await start_run(workspace_id, payload, idempotency_key, actor=getattr(request.state, "run_actor", None))

    async def start_run(
        workspace_id: str,
        payload: CreateRunRequest,
        idempotency_key: str | None = None,
        *,
        context_turns: list[dict[str, str]] | None = None,
        actor: RunActor | None = None,
        metric: MetricSelection | None = None,
    ) -> JSONResponse:
        canonical_dict = payload.model_dump(mode="json")
        if metric:
            canonical_dict["metric"] = metric.model_dump(mode="json")
        payload_hash = hashlib.sha256(json.dumps(canonical_dict, sort_keys=True).encode("utf-8")).hexdigest()
        scope = f"{workspace_id}\0{actor.user_id}\0create_run" if actor else workspace_id
        if metric:
            scope = f"{scope}\0metric"
        idem_key = hashlib.sha256(f"{scope}\0{idempotency_key}".encode()).hexdigest() if idempotency_key else None
        previous = None
        if idem_key:
            try:
                previous = await asyncio.to_thread(
                    app.state.repo_runs.get_idempotent_response, idem_key, DEFAULT_GLOBAL_LIMITS.idempotency_key_retention_hours
                )
            except SQLAlchemyError as exc:
                logger.exception("Could not read idempotency key")
                raise _db_unavailable("check the Idempotency-Key") from exc
        if previous:
            return _replay(previous, payload_hash)

        execution_mode = execution_mode_setting()
        if execution_mode == ExecutionMode.CELERY and app.state.database_dialect != "postgresql":
            raise HTTPException(
                status_code=503,
                detail="Celery run execution requires PostgreSQL-backed persistence.",
            )
        try:
            await asyncio.to_thread(app.state.ops_switches.ensure_runs_allowed)
            queued_count = await asyncio.to_thread(app.state.repo_runs.count_queued_runs)
        except SQLAlchemyError as exc:
            logger.exception("Could not count queued runs in DB")
            raise _db_unavailable("check the run queue") from exc
        daily_runs, daily_cost = workspace_daily_quota()
        total_runs, total_cost = all_workspaces_daily_quota()
        tz = await asyncio.to_thread(app.state.repo_workspace_settings.get_business_timezone, workspace_id)
        since = start_of_business_day(tz)
        slots = RunSlots(since, daily_runs, total_runs, DEFAULT_GLOBAL_LIMITS.max_queued_runs)
        slots.check_queue(queued_count)
        if daily_cost is not None or total_cost is not None:
            try:
                today = await asyncio.to_thread(app.state.repo_runs.run_ids_since, workspace_id, since)
                everywhere = await asyncio.to_thread(app.state.repo_runs.run_ids_since, None, since)
                totals = await asyncio.to_thread(app.state.container.budget_ledger.get_runs_totals, everywhere)
            except SQLAlchemyError as exc:
                logger.exception("Could not check the workspace quota")
                raise _db_unavailable("check the workspace quota") from exc
            costs = {run: Decimal(str(t.get("total_cost_usd") or 0)) for run, t in totals.items()}
            if daily_cost is not None and sum((costs.get(run, Decimal(0)) for run in today), Decimal(0)) >= daily_cost:
                raise BudgetExhaustedError(
                    f"This workspace reached its daily spending limit of ${daily_cost}.",
                    remediation="Try again tomorrow or raise WORKSPACE_DAILY_COST_LIMIT_USD.",
                )
            if total_cost is not None and sum(costs.values(), Decimal(0)) >= total_cost:
                raise BudgetExhaustedError(
                    f"All workspaces together reached the daily spending limit of ${total_cost}.",
                    remediation="Try again tomorrow or raise GLOBAL_DAILY_COST_LIMIT_USD.",
                )

        parent = None
        if payload.follow_up_of:
            parent = await asyncio.to_thread(app.state.repo_runs.get_run, payload.follow_up_of)
            if not parent or parent["workspace_id"] != workspace_id:
                raise HTTPException(status_code=404, detail="The run to follow up on was not found")
            require_shareable(parent)
        selected_snapshot = payload.snapshot_id or (parent["snapshot_id"] if parent else None)
        selected_version = payload.semantic_version_id
        if parent and selected_snapshot == parent["snapshot_id"] and not selected_version:
            selected_version = parent["semantic_version_id"]
        snapshot_id, semantic_version_id = await asyncio.to_thread(
            _resolve_binding, workspace_id, selected_snapshot, selected_version
        )
        context: dict[str, Any] = actor.context() if actor else {}
        if metric:
            if selected_version and selected_version != semantic_version_id:
                raise VersionConflictError("Select an approved version for this metric.")
            snapshot, definitions = await asyncio.to_thread(
                ctx.run_datasets.load, workspace_id, snapshot_id, semantic_version_id, include_notes=False
            )
            plan = await asyncio.to_thread(
                plan_metric, metric, snapshot, definitions, actor.user_id if actor else None, app.state.container.metric_scope
            )
            context.update(metric=canonical_dict["metric"], metric_fingerprint=plan.fingerprint)
            payload = payload.model_copy(update={"question": plan.label})
        if payload.about is not None:
            context["on_screen"] = await asyncio.to_thread(on_screen, app.state, workspace_id, payload.about)
        if payload.flip is not None and parent is not None:
            context["changed_assumption"] = changed_assumption(parent, payload.flip)
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        conv_id = str(parent["conversation_id"]) if parent else f"conv_{run_id.removeprefix('run_')}"
        resp_body = {
            "run_id": run_id,
            "status": RunStatus.QUEUED.value,
            "status_url": f"/api/v1/workspaces/{workspace_id}/runs/{run_id}",
            "events_url": f"/api/v1/workspaces/{workspace_id}/runs/{run_id}/events",
        }
        try:
            run_rec = await asyncio.to_thread(
                app.state.repo_runs.create_run,
                run_id=run_id,
                workspace_id=workspace_id,
                conversation_id=conv_id,
                mode=payload.mode.value,
                status=RunStatus.QUEUED.value,
                question=payload.question,
                snapshot_id=snapshot_id or None,
                semantic_version_id=semantic_version_id or None,
                enqueue=execution_mode == ExecutionMode.CELERY and not payload.execute_inline,
                context_turns=context_turns,
                context=context,
                idempotency_key=idem_key,
                payload_hash=payload_hash,
                response=resp_body,
                idempotency_max_age_hours=DEFAULT_GLOBAL_LIMITS.idempotency_key_retention_hours,
                slots=slots,
            )
        except IdempotencyKeyTaken:
            try:
                previous = await asyncio.to_thread(
                    app.state.repo_runs.get_idempotent_response, idem_key, DEFAULT_GLOBAL_LIMITS.idempotency_key_retention_hours
                )
            except SQLAlchemyError as exc:
                logger.exception("Could not read idempotency key")
                raise _db_unavailable("check the Idempotency-Key") from exc
            if not previous:
                raise HTTPException(status_code=409, detail="A request with this Idempotency-Key is still being processed")
            return _replay(previous, payload_hash)
        except SQLAlchemyError as exc:
            logger.exception("Failed to create run in DB")
            raise _db_unavailable("start the run") from exc
        run_rec["clarification_revision"] = 0
        app.state.runs[run_id] = run_rec
        app.state.events[run_id] = []
        _publish_event(
            run_id,
            {
                "schema_version": 1,
                "event_id": f"evt_{uuid.uuid4().hex[:10]}",
                "sequence": 1,
                "workspace_id": workspace_id,
                "run_id": run_id,
                "type": "run.status",
                "occurred_at": now,
                "payload": {"status": RunStatus.QUEUED.value},
            },
        )

        async def _execute_bounded_run() -> None:
            await ctx.execute_run_record(run_rec)

        if payload.execute_inline:
            await _execute_bounded_run()
            resp_body["status"] = run_rec["status"]
            if idem_key:
                try:
                    await asyncio.to_thread(
                        app.state.repo_runs.save_idempotent_response,
                        idem_key,
                        payload_hash,
                        202,
                        resp_body,
                        DEFAULT_GLOBAL_LIMITS.idempotency_key_retention_hours,
                    )
                except SQLAlchemyError:
                    logger.exception("Could not save the final status for idempotency key of run %s", run_id)
        elif execution_mode == ExecutionMode.CELERY:
            await asyncio.to_thread(dispatch_pending, app.state.repo_runs)
        else:
            app.state.bg_tasks[run_id] = asyncio.create_task(_execute_bounded_run())

        return JSONResponse(status_code=202, content=resp_body)

    @router.get("/api/v1/workspaces/{workspace_id}/runs", response_model=RunPageOut, response_model_exclude_unset=True)
    def list_runs(
        request: Request,
        workspace_id: str,
        limit: int = Query(RUN_PAGE_DEFAULT, ge=1, le=RUN_PAGE_MAX),
        before: str | None = Query(None, max_length=200),
    ) -> dict[str, Any]:
        before_at, before_run_id = _parse_run_cursor(before) if before else (None, None)
        try:
            runs: list[dict[str, Any]] = []
            while len(runs) <= limit:
                batch = app.state.repo_runs.list_runs(workspace_id, limit=limit + 1, before=before_at, before_run_id=before_run_id)
                runs.extend(run for run in batch if visible(ctx, request, run))
                if len(batch) <= limit:
                    break
                before_at, before_run_id = _parse_run_cursor(_run_cursor(batch[-1]))
            page = [
                {**run, "answer": {k: run["answer"][k] for k in RUN_LIST_ANSWER_KEYS if k in run["answer"]}}
                for run in runs[:limit]
            ]
            return {"runs": page, "next_before": _run_cursor(page[-1]) if len(runs) > limit else None}
        except SQLAlchemyError as exc:
            logger.exception("Failed to query runs from DB")
            raise _db_unavailable("load the run history") from exc

    @router.get("/api/v1/workspaces/{workspace_id}/runs/{run_id}", response_model=RunOut, response_model_exclude_unset=True)
    def get_run(workspace_id: str, run_id: str, request: Request) -> dict[str, Any]:
        return visible_run(ctx, request, workspace_id, run_id)

    @router.get("/api/v1/workspaces/{workspace_id}/runs/{run_id}/evidence")
    def list_run_evidence(workspace_id: str, run_id: str, request: Request) -> dict[str, Any]:
        visible_run(ctx, request, workspace_id, run_id)
        items = app.state.repo_evidence.list_run(run_id)
        if not items:
            items = list(app.state.evidence.get(run_id, {}).values())
        return {
            "run_id": run_id,
            "items": [{k: v for k, v in e.items() if k != "rows"} for e in items],
        }

    @router.get("/api/v1/workspaces/{workspace_id}/runs/{run_id}/evidence/{evidence_id}")
    def get_run_evidence(workspace_id: str, run_id: str, evidence_id: str, request: Request) -> dict[str, Any]:
        visible_run(ctx, request, workspace_id, run_id)
        item = app.state.repo_evidence.get(run_id, evidence_id)
        if item is None:
            item = app.state.evidence.get(run_id, {}).get(evidence_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Evidence not found")
        return item

    @router.get("/api/v1/workspaces/{workspace_id}/runs/{run_id}/events")
    async def stream_run_events(
        workspace_id: str,
        run_id: str,
        request: Request,
        last_event_id: str | None = Header(default=None),
        after: int = 0,
    ) -> StreamingResponse:
        run_rec = await asyncio.to_thread(visible_run, ctx, request, workspace_id, run_id)
        cursor = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else after

        def _frame(evt: dict[str, Any]) -> str:
            return f"id: {evt['sequence']}\nevent: {evt['type']}\ndata: {json.dumps(evt)}\n\n"

        def _event_dict(event: RunEvent) -> dict[str, Any]:
            return {
                "schema_version": event.schema_version,
                "event_id": event.event_id,
                "sequence": event.sequence,
                "workspace_id": event.workspace_id,
                "run_id": event.run_id,
                "type": event.type.value if hasattr(event.type, "value") else str(event.type),
                "occurred_at": event.occurred_at.isoformat()
                if hasattr(event.occurred_at, "isoformat")
                else str(event.occurred_at),
                "payload": event.payload,
            }

        async def event_gen() -> Any:
            live = run_rec.get("status") not in TERMINAL_RUN_STATUSES
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            sub = (loop, queue)
            if live:
                with app.state.event_lock:
                    app.state.event_queues.setdefault(run_id, []).append(sub)
            try:
                yield ": heartbeat\n\n"
                last_seq = cursor
                finished = False
                past_events = []
                if hasattr(app.state, "repo_events"):
                    try:
                        db_evts = await asyncio.to_thread(app.state.repo_events.list_after, run_id, cursor)
                        past_events = [_event_dict(event) for event in db_evts]
                    except Exception:
                        logger.exception("Failed to query past events from DB")
                if not past_events:
                    past_events = [e for e in app.state.events.get(run_id, []) if e["sequence"] > cursor]

                for evt in past_events:
                    if evt["sequence"] > last_seq:
                        last_seq = evt["sequence"]
                        finished = finished or evt["type"] == "run.finished"
                        yield _frame(evt)
                last_sent = stream_started = time.monotonic()
                while live and not finished:
                    if time.monotonic() - stream_started > support.SSE_MAX_STREAM_SECONDS:
                        logger.warning("Closing SSE stream for run %s: maximum stream age reached", run_id)
                        break
                    worker_run = run_id not in app.state.bg_tasks
                    try:
                        evt = await asyncio.wait_for(
                            queue.get(), timeout=SSE_WORKER_POLL_SECONDS if worker_run else SSE_HEARTBEAT_SECONDS
                        )
                    except asyncio.TimeoutError:
                        if worker_run:
                            try:
                                new_events = await asyncio.to_thread(app.state.repo_events.list_after, run_id, last_seq)
                                for event in new_events:
                                    evt = _event_dict(event)
                                    last_seq = evt["sequence"]
                                    finished = evt["type"] == "run.finished"
                                    last_sent = time.monotonic()
                                    yield _frame(evt)
                                latest = await asyncio.to_thread(app.state.repo_runs.get_run, run_id)
                                if latest:
                                    app.state.runs[run_id] = latest
                                    if latest["status"] in TERMINAL_RUN_STATUSES and not new_events:
                                        break
                            except Exception:
                                logger.exception("Failed to poll worker events for run %s", run_id)
                            if finished:
                                break
                        if time.monotonic() - last_sent >= SSE_HEARTBEAT_SECONDS:
                            last_sent = time.monotonic()
                            yield ": heartbeat\n\n"
                        continue
                    if evt["sequence"] <= last_seq:
                        continue
                    last_seq = evt["sequence"]
                    finished = evt["type"] == "run.finished"
                    last_sent = time.monotonic()
                    yield _frame(evt)
            finally:
                if live:
                    with app.state.event_lock:
                        subs = app.state.event_queues.get(run_id, [])
                        if sub in subs:
                            subs.remove(sub)
                        if not subs:
                            app.state.event_queues.pop(run_id, None)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    @router.post("/api/v1/workspaces/{workspace_id}/runs/{run_id}/clarify")
    async def clarify_run(workspace_id: str, run_id: str, payload: ClarifyRunRequest) -> dict[str, Any]:
        run_rec = await asyncio.to_thread(app.state.repo_runs.get_run, run_id) or app.state.runs.get(run_id)
        if run_rec:
            app.state.runs[run_id] = run_rec
        if not run_rec or run_rec["workspace_id"] != workspace_id:
            raise HTTPException(status_code=404, detail="Run not found")
        if run_rec.get("status") != RunStatus.AWAITING_INPUT.value:
            raise HTTPException(status_code=409, detail="Run is not awaiting clarification")
        answer = payload.answer.strip()
        if not answer:
            raise HTTPException(status_code=422, detail="Clarification answer cannot be blank")
        try:
            queued_count = await asyncio.to_thread(app.state.repo_runs.count_queued_runs)
        except SQLAlchemyError as exc:
            logger.exception("Could not count queued runs before clarification resume")
            raise _db_unavailable("check the run queue") from exc
        if queued_count >= DEFAULT_GLOBAL_LIMITS.max_queued_runs:
            raise BudgetExhaustedError(
                f"Global queue limit ({DEFAULT_GLOBAL_LIMITS.max_queued_runs} queued runs) reached."
            )
        updated, event = await asyncio.to_thread(
            app.state.repo_runs.submit_clarification,
            run_id,
            expected_revision=payload.revision,
            answer=answer,
            enqueue=uses_celery(),
        )
        if updated is None or event is None:
            raise HTTPException(status_code=409, detail="Clarification revision conflict")
        run_rec.update(updated)
        app.state.runs[run_id] = run_rec
        _broadcast_persisted_event(event)

        if uses_celery():
            await asyncio.to_thread(dispatch_pending, app.state.repo_runs)
        else:
            app.state.bg_tasks[run_id] = asyncio.create_task(ctx.execute_run_record(run_rec))
        return {
            "run_id": run_id,
            "status": run_rec["status"],
            "revision": run_rec["clarification_revision"],
        }

    @router.post(
        "/api/v1/workspaces/{workspace_id}/runs/{run_id}/messages", status_code=202, response_model=AddedRunMessageOut
    )
    async def add_run_message(workspace_id: str, run_id: str, payload: AddRunMessageRequest) -> dict[str, Any]:
        run_rec = await asyncio.to_thread(app.state.repo_runs.get_run, run_id)
        if not run_rec or run_rec["workspace_id"] != workspace_id:
            raise HTTPException(status_code=404, detail="Run not found")
        text = " ".join(payload.text.split())
        if not text:
            raise HTTPException(status_code=422, detail="The message is blank")
        message_id = f"msg_{uuid.uuid4().hex[:12]}"
        try:
            event = await asyncio.to_thread(app.state.repo_runs.add_run_message, run_id, message_id, text, MAX_ADDED_MESSAGES)
        except SQLAlchemyError as exc:
            logger.exception("Could not add a message to run %s", run_id)
            raise _db_unavailable("add the message") from exc
        if event is None:
            raise HTTPException(status_code=409, detail="This answer is no longer taking messages; ask it as a new question.")
        _broadcast_persisted_event(event)
        return {"run_id": run_id, "message_id": message_id}

    @router.post("/api/v1/workspaces/{workspace_id}/runs/{run_id}/cancel")
    async def cancel_run(workspace_id: str, run_id: str, request: Request) -> dict[str, Any]:
        run_rec = await asyncio.to_thread(visible_run, ctx, request, workspace_id, run_id)
        status, stop_task = await asyncio.to_thread(_cancel_locked, run_id, run_rec)
        bg = app.state.bg_tasks.get(run_id)
        if stop_task and bg and not bg.done():
            bg.cancel()
        return {"run_id": run_id, "status": status}

    def _cancel_locked(run_id: str, run_rec: dict[str, Any]) -> tuple[str, bool]:
        with _run_lock(run_id):
            events = app.state.events.get(run_id, [])
            if events and events[-1]["type"] == "run.finished":
                return str(events[-1]["payload"].get("status", run_rec["status"])), False
            latest = app.state.repo_runs.get_run(run_id)
            if latest:
                run_rec = latest
                app.state.runs[run_id] = latest
                if run_rec["status"] in TERMINAL_RUN_STATUSES:
                    return run_rec["status"], False
            if run_rec["status"] in TERMINAL_RUN_STATUSES:
                return run_rec["status"], False
            cancelled = app.state.repo_runs.update_status(run_id, RunStatus.CANCELLED, outcome="cancelled", unless_finished=True)
            if latest and not cancelled:
                finished = app.state.repo_runs.get_run(run_id) or latest
                app.state.runs[run_id] = finished
                return finished["status"], False
            was_running = run_rec["status"] == RunStatus.RUNNING.value
            run_rec["status"] = RunStatus.CANCELLED.value
            run_rec["outcome"] = "cancelled"
            _publish_api_event(run_id, "run.finished", {"status": RunStatus.CANCELLED.value})
            return run_rec["status"], not was_running

    @router.delete("/api/v1/workspaces/{workspace_id}/runs/{run_id}")
    def delete_run(workspace_id: str, run_id: str) -> dict[str, Any]:
        try:
            run_rec = app.state.repo_runs.get_run(run_id)
            if not run_rec or run_rec["workspace_id"] != workspace_id:
                raise HTTPException(status_code=404, detail="Run not found")
            if run_rec["status"] not in TERMINAL_RUN_STATUSES:
                raise HTTPException(status_code=409, detail="Cancel the run before deleting it.")
            app.state.repo_runs.delete_run(workspace_id, run_id)
        except SQLAlchemyError as exc:
            logger.exception("Failed to delete run %s", run_id)
            raise _db_unavailable("delete the run") from exc
        for store in (app.state.runs, app.state.answers, app.state.events, app.state.evidence, app.state.run_event_locks):
            store.pop(run_id, None)
        return {"run_id": run_id, "deleted": True}

    if metric_runs_enabled():
        @router.post("/api/v1/workspaces/{workspace_id}/metric-runs", status_code=202, response_model=CreateRunOut)
        async def create_metric_run(
            workspace_id: str,
            payload: MetricRunRequest,
            request: Request,
            idempotency_key: str | None = Header(default=None),
        ) -> JSONResponse:
            return await start_run(
                workspace_id,
                CreateRunRequest(
                    question="Approved metric",
                    snapshot_id=payload.snapshot_id,
                    semantic_version_id=payload.semantic_version_id,
                    execute_inline=payload.execute_inline,
                ),
                idempotency_key,
                actor=getattr(request.state, "run_actor", None),
                metric=MetricSelection(metric_id=payload.metric_id, period=payload.period),
            )

    ctx.create_run = start_run
    return router
