import asyncio
from datetime import datetime, timezone
import logging
import time
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.adapters.persistence.database import run_error
from app.application.runtime_settings import uses_celery
from app.api.schemas import checked_document
from app.application.services.dashboard_desk import DashboardDesk
from app.application.services.conversation import conversation_for
from app.application.services.dataset_notes import note_keeper
from app.application.services.artifact_lifecycle import SWEEP_INTERVAL_SECONDS, sweep_artifacts
from app.application.services.metric_run import compute_metric
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.application.services.run_preparation import PreparedRun, prepare_run
from app.bootstrap.logging_setup import run_id_var
from app.domain.errors import ClarificationRequired
from app.domain.models import RunMode, RunStatus
from app.domain.run_errors import RunError

from app.api.context import ApiContext
from app.jobs.outbox import dispatch_pending, requeue_stranded

logger = logging.getLogger(__name__)

OUTBOX_POLL_SECONDS = 5.0
STRANDED_RUN_SWEEP_SECONDS = 30.0
PIN_SCHEDULE_POLL_SECONDS = 60.0


def register(ctx: ApiContext) -> None:
    app = ctx.app
    _store_evidence = ctx.store_evidence
    _prior_tool_usage = ctx.prior_tool_usage
    _load_task_history = ctx.load_task_history
    _get_query_engine = ctx.get_query_engine
    _publish_event = ctx.publish_event
    _publish_api_event = ctx.publish_api_event
    _broadcast_persisted_event = ctx.broadcast_persisted_event
    _policy_for_workspace = ctx.policy_for_workspace

    def _prepare_run(run: dict[str, Any]) -> PreparedRun:
        app.state.repo_runs.update_status(run["run_id"], RunStatus.RUNNING)
        return prepare_run(
            run,
            history=app.state.repo_runs,
            engine=_get_query_engine(),
            scope=app.state.container.current_metric_scope,
            datasets=ctx.run_datasets,
            current_role=app.state.repo_accounts.role,
            business_timezone=app.state.repo_workspace_settings.get_business_timezone,
        )

    async def _execute_run_record(run_rec: dict[str, Any]) -> None:
        current_task = asyncio.current_task()
        run_id = str(run_rec["run_id"])
        workspace_id = str(run_rec["workspace_id"])
        snapshot_id = str(run_rec.get("snapshot_id") or "")
        semantic_version_id = str(run_rec.get("semantic_version_id") or "")

        def _is_cancelled() -> bool:
            current = app.state.runs.get(run_id) or run_rec
            cancelled = RunStatus.CANCELLED.value
            return run_rec.get("status") == cancelled or current.get("status") == cancelled

        run_token = run_id_var.set(run_id)
        try:
            async with app.state.active_run_semaphore:
                if _is_cancelled():
                    return
                run_rec["status"] = RunStatus.RUNNING.value
                ready = await asyncio.to_thread(_prepare_run, run_rec)
                snapshot, orchestration_state = ready.snapshot, ready.state
                if "metric" in orchestration_state:
                    fence = await asyncio.to_thread(app.state.repo_runs.claim_run, run_id)
                    if fence is None:
                        return
                    container = app.state.container
                    metric = await asyncio.to_thread(
                        compute_metric, run_id, ready, container.clock
                    )
                    committed = await asyncio.to_thread(app.state.repo_runs.release_metric, metric.answer, metric.evidence, fence)
                    if committed:
                        app.state.answers[run_id] = metric.answer
                        run_rec.update(status=RunStatus.COMPLETED.value, outcome=metric.answer.outcome, answer_id=metric.answer.answer_id)
                        for event in committed:
                            _broadcast_persisted_event(event)
                    else:
                        latest = await asyncio.to_thread(app.state.repo_runs.get_run, run_id)
                        if latest:
                            run_rec.update(latest)
                    return

                orch = InvestigationOrchestrator(app.state.container, query_engine=ready.gate)
                policy = _policy_for_workspace(workspace_id)
                final: dict[str, Any] = {}
                held_finish: list[dict[str, Any]] = []

                def _emit(evt: Any) -> None:
                    evt_dict = evt.to_sse_dict()
                    if evt_dict["type"] == "run.finished":
                        final.update(evt_dict["payload"])
                        held_finish.append(evt_dict)
                        return
                    _publish_event(run_id, evt_dict, skip_if_cancelled=True)

                prior_tool_invocations, prior_analytical_calls = await asyncio.to_thread(_prior_tool_usage, run_id)
                answer = await asyncio.to_thread(
                    orch.execute_local,
                    run_id=run_id,
                    workspace_id=workspace_id,
                    question=str(run_rec.get("question") or ""),
                    mode=RunMode(str(run_rec.get("mode") or RunMode.QUICK.value)),
                    snapshot_id=snapshot_id,
                    semantic_version_id=semantic_version_id,
                    snapshot=snapshot,
                    semantics=ready.semantics,
                    policy_override=policy,
                    emit_event=_emit,
                    should_cancel=_is_cancelled,
                    on_evidence=lambda ev: _store_evidence(run_id, ev),
                    business_timezone=ready.business_timezone,
                    initial_tool_invocations=prior_tool_invocations,
                    initial_analytical_calls=prior_analytical_calls,
                    evidence_lookup=lambda evidence_id: app.state.repo_evidence.get(run_id, evidence_id),
                    task_history_loader=lambda task_id: _load_task_history(run_id, task_id),
                    clarification_answer=orchestration_state.get("clarification_answer"),
                    clarification_question=orchestration_state.get("last_clarification_prompt"),
                    prior_turns=ready.prior_turns,
                    initial_plan=orchestration_state.get("plan"),
                    on_plan=lambda plan: app.state.repo_runs.save_plan(run_id, plan),
                    keep_note=note_keeper(app.state.repo_snapshots, workspace_id, str(snapshot.get("source_id") or ""))
                    if snapshot is not None and not ready.read_only
                    else None,
                    dashboards=None
                    if ready.read_only
                    else DashboardDesk(workspace_id, app.state.repo_dashboards, app.state.repo_pins, checked_document, ctx.dashboard_changes.notify),
                    conversation=conversation_for(app.state.repo_runs, run_id, orchestration_state),
                )
                if _is_cancelled():
                    return
                await asyncio.to_thread(ready.gate.check_access)
                app.state.answers[run_id] = answer
                final_status = str(final.get("status") or RunStatus.COMPLETED.value)
                run_rec["status"] = final_status
                run_rec["outcome"] = answer.outcome if final_status == RunStatus.COMPLETED.value else final_status
                run_rec["answer_id"] = answer.answer_id
                failure = RunError.read(final)
                if failure is not None:
                    run_rec.update(failure.payload())
                if await asyncio.to_thread(app.state.repo_runs.save_answer, answer, final_status=final_status, mark_finished=False):
                    for evt_dict in held_finish:
                        _publish_event(run_id, evt_dict, skip_if_cancelled=True)
                    await asyncio.to_thread(
                        app.state.repo_runs.update_status,
                        run_id,
                        final_status,
                        outcome=run_rec["outcome"],
                        error=failure,
                        unless_cancelled=True,
                    )
        except ClarificationRequired as exc:
            if not _is_cancelled():
                pending_events = await asyncio.to_thread(app.state.repo_runs.pause_for_clarification, run_id, exc.prompt)
                latest = await asyncio.to_thread(app.state.repo_runs.get_run, run_id)
                if latest is not None:
                    run_rec.update(latest)
                    app.state.runs[run_id] = run_rec
                for event in pending_events:
                    _broadcast_persisted_event(event)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Run %s failed", run_id)
            if not _is_cancelled():
                failure = run_error(exc)
                run_rec["status"] = RunStatus.FAILED.value
                run_rec["outcome"] = "failed"
                run_rec.update(failure.payload())
                try:
                    await asyncio.to_thread(app.state.repo_runs.update_status, run_id, RunStatus.FAILED, outcome="failed", error=failure)
                except SQLAlchemyError:
                    logger.exception("Could not record failure of run %s", run_id)
                _publish_api_event(run_id, "run.finished", {"status": RunStatus.FAILED.value, **failure.payload()})
        finally:
            run_id_var.reset(run_token)
            if app.state.bg_tasks.get(run_id) is current_task:
                app.state.bg_tasks.pop(run_id, None)
            with app.state.event_lock:
                app.state.events.pop(run_id, None)

    async def _dispatch_outbox_forever() -> None:
        swept_at = 0.0
        while True:
            try:
                if time.monotonic() - swept_at >= STRANDED_RUN_SWEEP_SECONDS:
                    swept_at = time.monotonic()
                    await asyncio.to_thread(requeue_stranded, app.state.repo_runs)
                await asyncio.to_thread(dispatch_pending, app.state.repo_runs)
            except Exception:
                logger.exception("Outbox dispatch failed")
            await asyncio.sleep(OUTBOX_POLL_SECONDS)

    async def _sweep_artifacts_forever() -> None:
        while True:
            try:
                result = await asyncio.to_thread(
                    sweep_artifacts, app.state.container.artifacts, app.state.repo_artifacts, datetime.now(timezone.utc)
                )
                if result.expired_exports or result.orphans:
                    logger.info("Artifact sweep removed %s expired exports and %s orphans", result.expired_exports, result.orphans)
            except Exception:
                logger.exception("Artifact sweep failed")
            await asyncio.sleep(SWEEP_INTERVAL_SECONDS)

    async def _run_due_pins_forever() -> None:
        while True:
            try:
                started = await ctx.run_due_pins()
                if started:
                    logger.info("Scheduled re-run started for %s pinned answers", len(started))
            except Exception:
                logger.exception("Scheduled pin check failed")
            await asyncio.sleep(PIN_SCHEDULE_POLL_SECONDS)

    async def _stop_outbox_dispatcher() -> None:
        for name in ("outbox_task", "artifact_sweep_task", "pin_schedule_task"):
            task = getattr(app.state, name, None)
            if task is not None:
                task.cancel()

    async def _resume_active_runs() -> None:
        app.state.artifact_sweep_task = asyncio.create_task(_sweep_artifacts_forever())
        app.state.pin_schedule_task = asyncio.create_task(_run_due_pins_forever())
        if uses_celery():
            app.state.outbox_task = asyncio.create_task(_dispatch_outbox_forever())
            return
        try:
            active_runs = app.state.repo_runs.list_active_runs()
        except Exception:
            logger.exception("Could not load active runs for resume")
            return
        for run_rec in active_runs:
            run_id = str(run_rec["run_id"])
            app.state.runs[run_id] = run_rec
            app.state.bg_tasks[run_id] = asyncio.create_task(_execute_run_record(run_rec))

    app.state.startup_hooks.append(_resume_active_runs)
    app.state.shutdown_hooks.append(_stop_outbox_dispatcher)
    ctx.execute_run_record = _execute_run_record
