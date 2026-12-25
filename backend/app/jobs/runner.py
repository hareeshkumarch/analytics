from __future__ import annotations

from datetime import datetime, timezone
import logging
import threading
import uuid
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.crypto import CredentialCipher
from app.adapters.persistence.database import create_session_factory, run_error
from app.bootstrap.logging_setup import run_context
from app.adapters.persistence.repositories.accounts import PgAccountRepository
from app.adapters.persistence.repositories.budgets import PgBudgetLedger
from app.adapters.persistence.repositories.credentials import PgCredentialRepository
from app.adapters.persistence.repositories.dashboards import PgDashboardRepository
from app.adapters.persistence.repositories.ops import PgOpsSwitches
from app.adapters.persistence.repositories.pins import PgPinRepository
from app.adapters.persistence.repositories.routing import PgRoutingRepository
from app.adapters.persistence.repositories.runs import RUN_LEASE_SECONDS, PgEventLog, PgEvidenceRepository, PgRunRepository
from app.adapters.persistence.repositories.snapshots import PgSnapshotRepository
from app.adapters.persistence.repositories.tasks import PgTaskRepository
from app.adapters.persistence.repositories.tool_executions import PgToolExecutionLedger
from app.adapters.persistence.repositories.workspace_settings import PgWorkspaceSettings
from app.adapters.live.connections import StoredConnections
from app.adapters.live.engine import LiveQueryEngine
from app.adapters.query.dataset_engine import DatasetQueryEngine
from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.services.ops_controls import OpsSwitches
from app.api.schemas import checked_document
from app.application.services.dashboard_desk import DashboardDesk
from app.application.services.conversation import conversation_for
from app.application.services.dataset_notes import note_keeper
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.application.services.routing_service import routing_policy_from_saved
from app.application.services.run_datasets import RunDatasets
from app.application.services.metric_run import compute_metric
from app.application.services.run_preparation import prepare_run
from app.bootstrap.container import AppContainer, build_container
from app.domain.events import EventType, RunEvent
from app.domain.errors import ClarificationRequired
from app.domain.models import RunMode, RunStatus
from app.domain.providers import ProviderId, RoutingPolicy
from app.domain.run_errors import RunError

logger = logging.getLogger(__name__)
_worker_session_factory: sessionmaker[Session] | None = None
_worker_session_factory_lock = threading.Lock()
_worker_container: AppContainer | None = None
_worker_container_factory: sessionmaker[Session] | None = None
_worker_container_lock = threading.Lock()


def get_worker_session_factory() -> sessionmaker[Session]:
    global _worker_session_factory
    with _worker_session_factory_lock:
        if _worker_session_factory is None:
            _worker_session_factory = create_session_factory()
        return _worker_session_factory


def get_worker_container(session_factory: sessionmaker[Session]) -> AppContainer:
    global _worker_container, _worker_container_factory
    with _worker_container_lock:
        if _worker_container is None or _worker_container_factory is not session_factory:
            container = build_container()
            container.budget_ledger = PgBudgetLedger(session_factory)
            container.routing_service.set_budget_ledger(container.budget_ledger)
            container.tool_executions = PgToolExecutionLedger(session_factory)
            container.task_store = PgTaskRepository(session_factory)
            container.routing_service.set_paused_providers(OpsSwitches(PgOpsSwitches(session_factory)).paused_providers)
            _worker_container, _worker_container_factory = container, session_factory
        return _worker_container


def reset_worker_container() -> None:
    global _worker_container, _worker_container_factory
    with _worker_container_lock:
        _worker_container = _worker_container_factory = None


def dispose_worker_session_factory() -> None:
    global _worker_session_factory
    reset_worker_container()
    with _worker_session_factory_lock:
        if _worker_session_factory is not None:
            engine = _worker_session_factory.kw.get("bind")
            if engine is not None:
                engine.dispose()
            _worker_session_factory = None


def _policy_for_run(repo: PgRoutingRepository, container: Any, workspace_id: str) -> RoutingPolicy:
    return routing_policy_from_saved(repo.get_policy(workspace_id), container.default_routing_policy, workspace_id)


def _load_saved_credentials(container: Any, repo: PgCredentialRepository, workspace_id: str) -> None:
    try:
        cipher = CredentialCipher()
        credentials = repo.list_active_credentials(workspace_id)
    except Exception:
        logger.exception("Could not load saved provider credentials in worker")
        return
    keys: dict[ProviderId, str] = {}
    for credential in credentials:
        provider = credential.get("provider")
        if provider not in ProviderId._value2member_map_:
            continue
        try:
            keys[ProviderId(provider)] = cipher.decrypt(credential["encrypted_payload"])
        except Exception:
            logger.exception("Could not decrypt a saved provider credential in worker")
    container.routing_service.replace_workspace_keys(workspace_id, keys)


class _LeaseKeeper:

    def __init__(self) -> None:
        self._stop = threading.Event()

    def keep(self, runs: PgRunRepository, run_id: str, fence: int) -> None:
        def renew() -> None:
            while not self._stop.wait(RUN_LEASE_SECONDS / 4):
                try:
                    if not runs.renew_lease(run_id, fence):
                        return
                except Exception:
                    logger.warning("Could not renew the lease on run %s", run_id, exc_info=True)

        threading.Thread(target=renew, name=f"lease-{run_id}", daemon=True).start()

    def __enter__(self) -> "_LeaseKeeper":
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()


def execute_persisted_run(run_id: str) -> dict[str, str]:
    with run_context(run_id), _LeaseKeeper() as lease:
        return _execute_persisted_run(run_id, lease)


def _execute_persisted_run(run_id: str, lease: _LeaseKeeper) -> dict[str, str]:
    session_factory = get_worker_session_factory()
    container = get_worker_container(session_factory)

    runs = PgRunRepository(session_factory)
    events = PgEventLog(session_factory)
    evidence = PgEvidenceRepository(session_factory)
    credentials = PgCredentialRepository(session_factory)
    routing = PgRoutingRepository(session_factory)
    snapshots = PgSnapshotRepository(session_factory)
    run = runs.get_run(run_id)
    if run is None:
        raise ValueError(f"Run {run_id} does not exist")
    if run["status"] in {
        RunStatus.AWAITING_INPUT.value,
        RunStatus.COMPLETED.value,
        RunStatus.FAILED.value,
        RunStatus.CANCELLED.value,
    }:
        return {"run_id": run_id, "status": str(run["status"]), "answer_id": str(run.get("answer_id") or "")}

    workspace_id = str(run["workspace_id"])
    snapshot_id = str(run.get("snapshot_id") or "")
    semantic_version_id = str(run.get("semantic_version_id") or "")
    fence = runs.claim_run(run_id)
    if fence is None:
        latest = runs.get_run(run_id) or run
        return {"run_id": run_id, "status": str(latest.get("status") or RunStatus.CANCELLED.value), "answer_id": ""}
    lease.keep(runs, run_id, fence)

    sequence = int(run.get("last_event_sequence") or 0)
    event_lock = threading.Lock()
    held_finish: list[RunEvent] = []

    def emit(event: RunEvent) -> None:
        nonlocal sequence
        with event_lock:
            sequence += 1
            persisted = RunEvent(
                schema_version=event.schema_version,
                event_id=f"evt_{uuid.uuid4().hex[:10]}",
                sequence=sequence,
                workspace_id=workspace_id,
                run_id=run_id,
                type=event.type,
                occurred_at=datetime.now(timezone.utc),
                payload=dict(event.payload),
            )
            if persisted.type == EventType.RUN_STATUS:
                try:
                    status = RunStatus(str(persisted.payload.get("status") or RunStatus.RUNNING.value))
                except ValueError:
                    status = RunStatus.RUNNING
                stored = events.append(
                    persisted,
                    status=status,
                    only_if_not_cancelled=True,
                    fence=fence,
                )
            elif persisted.type == EventType.RUN_FINISHED:
                held_finish.append(persisted)
                return
            else:
                stored = events.append(persisted, only_if_not_cancelled=True, fence=fence)
            if stored is not None:
                sequence = stored.sequence

    def save_plan(plan: dict[str, Any]) -> None:
        runs.save_plan(run_id, plan, fence=fence)

    def is_cancelled() -> bool:
        current = runs.get_run(run_id)
        return (
            current is None
            or current.get("status") == RunStatus.CANCELLED.value
            or current.get("owner_generation") != fence
        )

    try:
        ready = prepare_run(
            run,
            history=runs,
            engine=DatasetQueryEngine(
                SnapshotQueryEngine(container.artifacts, SqlGlotQueryCompiler()),
                LiveQueryEngine(StoredConnections(credentials, container.connectors)),
            ),
            scope=container.current_metric_scope,
            datasets=RunDatasets(snapshots),
            current_role=PgAccountRepository(session_factory).role,
            business_timezone=PgWorkspaceSettings(session_factory).get_business_timezone,
        )
        snapshot, orchestration_state = ready.snapshot, ready.state
        if "metric" in orchestration_state:
            metric = compute_metric(run_id, ready, container.clock)
            if runs.release_metric(metric.answer, metric.evidence, fence):
                return {"run_id": run_id, "status": RunStatus.COMPLETED.value, "answer_id": metric.answer.answer_id}
            latest = runs.get_run(run_id) or {}
            return {"run_id": run_id, "status": str(latest.get("status") or RunStatus.CANCELLED.value), "answer_id": ""}
        policy = _policy_for_run(routing, container, workspace_id)
        _load_saved_credentials(container, credentials, workspace_id)
        prior_events = events.list_after(run_id, 0)
        tool_events = [
            event
            for event in prior_events
            if event.type == EventType.TOOL_RESULT and isinstance(event.payload.get("tool"), str)
        ]
        prior_tool_invocations = len(tool_events)
        prior_analytical_calls = sum(event.payload.get("tool") == "run_query_ir" for event in tool_events)

        def load_task_history(task_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            task_trace = [
                {key: value for key, value in event.payload.items() if key != "task_id"}
                for event in prior_events
                if event.type == EventType.TOOL_RESULT and event.payload.get("task_id") == task_id
            ]
            task_evidence = [
                item for item in evidence.list_run(run_id) if item.get("task_id") == task_id
            ]
            return task_trace, task_evidence

        orchestrator = InvestigationOrchestrator(container, query_engine=ready.gate)
        answer = orchestrator.execute_local(
            run_id=run_id,
            workspace_id=workspace_id,
            question=str(run.get("question") or ""),
            mode=RunMode(str(run.get("mode") or RunMode.QUICK.value)),
            snapshot_id=snapshot_id,
            semantic_version_id=semantic_version_id,
            snapshot=snapshot,
            semantics=ready.semantics,
            policy_override=policy,
            emit_event=emit,
            should_cancel=is_cancelled,
            on_evidence=lambda item: evidence.save(run_id, workspace_id, item),
            initial_tool_invocations=prior_tool_invocations,
            initial_analytical_calls=prior_analytical_calls,
            evidence_lookup=lambda evidence_id: evidence.get(run_id, evidence_id),
            task_history_loader=load_task_history,
            clarification_answer=orchestration_state.get("clarification_answer"),
            clarification_question=orchestration_state.get("last_clarification_prompt"),
            prior_turns=ready.prior_turns,
            initial_plan=orchestration_state.get("plan"),
            on_plan=save_plan,
            business_timezone=ready.business_timezone,
            keep_note=note_keeper(snapshots, workspace_id, str(snapshot.get("source_id") or "")) if snapshot is not None and not ready.read_only else None,
            dashboards=None
            if ready.read_only
            else DashboardDesk(
                workspace_id, PgDashboardRepository(session_factory), PgPinRepository(session_factory), checked_document, lambda _workspace_id: None
            ),
            conversation=conversation_for(runs, run_id, orchestration_state),
        )
        ready.gate.check_access()
    except ClarificationRequired as exc:
        runs.pause_for_clarification(run_id, exc.prompt, fence=fence)
        latest = runs.get_run(run_id) or run
        if latest.get("status") == RunStatus.AWAITING_INPUT.value:
            return {
                "run_id": run_id,
                "status": RunStatus.AWAITING_INPUT.value,
                "answer_id": "",
            }
        return {"run_id": run_id, "status": str(latest.get("status") or RunStatus.CANCELLED.value), "answer_id": ""}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Worker execution failed for run %s", run_id)
        if not is_cancelled():
            error = run_error(exc)
            with event_lock:
                sequence += 1
                failure = RunEvent(
                    schema_version=1,
                    event_id=f"evt_{uuid.uuid4().hex[:10]}",
                    sequence=sequence,
                    workspace_id=workspace_id,
                    run_id=run_id,
                    type=EventType.RUN_FINISHED,
                    occurred_at=datetime.now(timezone.utc),
                    payload={"status": RunStatus.FAILED.value, **error.payload()},
                )
                events.append(
                    failure,
                    status=RunStatus.FAILED,
                    outcome="failed",
                    error=error,
                    only_if_not_cancelled=True,
                    fence=fence,
                )
        latest = runs.get_run(run_id) or run
        return {"run_id": run_id, "status": str(latest.get("status") or RunStatus.FAILED.value), "answer_id": ""}

    latest = runs.get_run(run_id) or run
    if latest.get("status") == RunStatus.CANCELLED.value:
        return {"run_id": run_id, "answer_id": "", "status": RunStatus.CANCELLED.value}
    if held_finish:
        finished = held_finish[-1]
    else:
        with event_lock:
            sequence += 1
            finished = RunEvent(
                schema_version=1,
                event_id=f"evt_{uuid.uuid4().hex[:10]}",
                sequence=sequence,
                workspace_id=workspace_id,
                run_id=run_id,
                type=EventType.RUN_FINISHED,
                occurred_at=datetime.now(timezone.utc),
                payload={"status": RunStatus.COMPLETED.value},
            )
    final_status = str(finished.payload.get("status") or RunStatus.COMPLETED.value)
    if final_status not in {RunStatus.COMPLETED.value, RunStatus.FAILED.value}:
        final_status = RunStatus.COMPLETED.value
    if not runs.save_answer(answer, final_status=final_status, fence=fence, mark_finished=False):
        latest = runs.get_run(run_id) or latest
        return {
            "run_id": run_id,
            "answer_id": "",
            "status": str(latest.get("status") or RunStatus.CANCELLED.value),
        }
    with event_lock:
        events.append(
            finished,
            status=final_status,
            outcome=answer.outcome if final_status == RunStatus.COMPLETED.value else final_status,
            error=RunError.read(finished.payload),
            only_if_not_cancelled=True,
            fence=fence,
        )
    return {"run_id": run_id, "answer_id": answer.answer_id, "status": final_status}
