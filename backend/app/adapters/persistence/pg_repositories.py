from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import uuid
from typing import Any, cast

from sqlalchemy import and_, case, delete, func, inspect, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer, sessionmaker

from app.adapters.persistence.database import (
    ensure_conversation,
    ensure_default_dashboard,
    ensure_workspace,
    new_dashboard_id,
)
from app.adapters.persistence.orm_models import (
    Base,
    DatasetNoteRow,
    BudgetReservationRow,
    CardResultRow,
    CredentialRefRow,
    DashboardCardRow,
    DashboardEditRow,
    DashboardRow,
    DashboardVersionRow,
    ExportArtifactRow,
    IdempotencyKeyRow,
    InstallationRow,
    OpsSwitchChangeRow,
    OpsSwitchRow,
    OutboxJobRow,
    PinRow,
    RoutingPolicyRow,
    RunEventRow,
    RunEvidenceRow,
    RunRow,
    RunTaskRow,
    SemanticVersionRow,
    SnapshotManifestRow,
    SourceRow,
    ToolExecutionRow,
    WorkspaceRow,
)
from app.application.ports.tools import ToolExecution
from app.domain.dashboards import DEFAULT_DASHBOARD, CardLook, DashboardDocument, EditSource, Layout, keep_cards, placed_pins, rename_pins
from app.domain.json_patch import Operation, PatchFailed, apply_patch, diff, guarded
from app.domain.budget import ensure_within_budget
from app.domain.errors import (
    IdempotencyKeyTaken,
    LimitExceededError,
    NotFoundError,
    ValidationError,
    VersionConflictError,
)
from app.domain.events import EventType, RunEvent
from app.application.services.task_store import apply_transition
from app.domain.models import Answer, ExecutionRoute, RunStatus, TaskBudget, TaskRecord
from app.domain.limits import DEEP_BUDGET_LIMITS, DEFAULT_DATA_LIMITS, PREVIEW_CHARS, PUBLIC_ERROR_CHARS, STORED_TEXT_CHARS, DataLimits, RunBudgetLimits, limits_for
from app.domain.providers import AgentRole, BudgetReservation
from app.domain.run_errors import RunError, RunErrorCode
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE, normalize_timezone
from app.domain.usage import summarize_model_usage


def _append_run_event(
    db: Session,
    row: RunRow,
    event_type: EventType,
    payload: dict[str, Any],
) -> RunEvent:
    sequence = int(row.last_event_sequence or 0) + 1
    event = RunEvent(
        schema_version=1,
        event_id=f"evt_{uuid.uuid4().hex[:10]}",
        sequence=sequence,
        workspace_id=row.workspace_id,
        run_id=row.run_id,
        type=event_type,
        occurred_at=datetime.now(timezone.utc),
        payload=payload,
    )
    db.add(
        RunEventRow(
            event_id=event.event_id,
            run_id=event.run_id,
            workspace_id=event.workspace_id,
            sequence=event.sequence,
            type=event.type.value,
            payload_json=dict(event.payload),
            occurred_at=event.occurred_at,
        )
    )
    row.last_event_sequence = sequence
    return event


RUN_JOB = "run_investigation"
OUTBOX_STALE_SECONDS = 60
RUN_LEASE_SECONDS = 120
QUEUED_RUN_GRACE_SECONDS = 600
MAX_RUN_REQUEUES = 3
FINISHED_RUN_STATUSES = frozenset(
    {RunStatus.COMPLETED.value, RunStatus.FAILED.value, RunStatus.CANCELLED.value, RunStatus.DELETED.value}
)
STRANDED_RUN_ERROR = RunError(
    RunErrorCode.INTERRUPTED, "The worker answering this question stopped several times, so the app gave up on it."
)


def _stored_error(answer: dict[str, Any]) -> dict[str, str | None]:
    error = RunError.read(answer)
    return {**error.payload()} if error else {"error": None, "error_code": None}


def _asked(answer: dict[str, Any], state: dict[str, Any]) -> str:
    parts = [str(answer.get("question", ""))]
    change = state.get("changed_assumption") or {}
    if change:
        parts.append(f"(asked again with {change.get('instead')!r} instead of {change.get('assumed')!r})")
    shown = state.get("on_screen") or {}
    if shown:
        parts.append(f"(asked about {shown.get('title')!r} [{shown.get('evidence_id')}])")
    parts += [f"(added while answered: {text!r})" for text in answer.get("added_messages") or ()]
    return " ".join(parts)


def _conversation_context(state: dict[str, Any]) -> dict[str, Any]:
    shown = state.get("on_screen") or {}
    return {
        "added_messages": [{"message_id": m["message_id"], "text": m["text"]} for m in state.get("added_messages") or ()],
        "on_screen": {key: shown[key] for key in ("kind", "title", "source_id", "evidence_id") if key in shown} or None,
        "changed_assumption": state.get("changed_assumption"),
    }


def _add_run_job(db: Session, run_id: str) -> None:
    db.add(OutboxJobRow(job_id=f"job_{uuid.uuid4().hex[:12]}", job_type=RUN_JOB, payload_json={"run_id": run_id}, status="pending"))

class PgEventLog:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def append(
        self,
        event: RunEvent,
        *,
        status: RunStatus | str | None = None,
        outcome: str | None = None,
        error: RunError | None = None,
        only_if_not_cancelled: bool = False,
        fence: int | None = None,
    ) -> RunEvent | None:
        with self._sf() as db:
            with db.begin():
                run = db.get(RunRow, event.run_id, with_for_update=True)
                if run is not None and fence is not None and run.owner_generation != fence:
                    return None
                if run is None:
                    raise ValueError(f"Run {event.run_id} does not exist")
                if only_if_not_cancelled and run.status == RunStatus.CANCELLED.value:
                    return None
                event = replace(event, sequence=(run.last_event_sequence or 0) + 1)
                row = RunEventRow(
                    event_id=event.event_id,
                    run_id=event.run_id,
                    workspace_id=event.workspace_id,
                    sequence=event.sequence,
                    type=event.type.value if hasattr(event.type, "value") else str(event.type),
                    payload_json=dict(event.payload),
                    occurred_at=event.occurred_at,
                )
                db.add(row)
                run.last_event_sequence = event.sequence
                if status is not None:
                    run.status = status.value if hasattr(status, "value") else str(status)
                if outcome is not None:
                    run.outcome = outcome
                if error is not None:
                    run.answer_json = {**(run.answer_json or {}), **error.payload()}
        return event

    def list_after(self, run_id: str, after_sequence: int) -> tuple[RunEvent, ...]:
        with self._sf() as db:
            rows = db.scalars(
                select(RunEventRow)
                .where(RunEventRow.run_id == run_id, RunEventRow.sequence > after_sequence)
                .order_by(RunEventRow.sequence.asc())
            ).all()
            return tuple(
                RunEvent(
                    schema_version=1,
                    event_id=r.event_id,
                    sequence=r.sequence,
                    workspace_id=r.workspace_id,
                    run_id=r.run_id,
                    type=EventType(r.type) if r.type in EventType._value2member_map_ else EventType.RUN_STATUS,
                    occurred_at=r.occurred_at,
                    payload=r.payload_json,
                )
                for r in rows
            )


class PgEvidenceRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def save(self, run_id: str, workspace_id: str, evidence: dict[str, Any]) -> None:
        evidence_id = str(evidence.get("evidence_id") or "")
        if not evidence_id:
            return
        task_id = str(evidence.get("task_id") or "unknown")
        with self._sf() as db:
            with db.begin():
                row = db.scalars(
                    select(RunEvidenceRow)
                    .where(
                        RunEvidenceRow.run_id == run_id,
                        RunEvidenceRow.evidence_id == evidence_id,
                        RunEvidenceRow.task_id == task_id,
                    )
                    .with_for_update()
                ).first()
                if row is None:
                    row = RunEvidenceRow(
                        evidence_record_id=f"evr_{uuid.uuid4().hex[:20]}",
                        run_id=run_id,
                        evidence_id=evidence_id,
                        workspace_id=workspace_id,
                        task_id=task_id,
                        evidence_json=dict(evidence),
                    )
                    db.add(row)
                else:
                    row.task_id = task_id
                    row.evidence_json = dict(evidence)

    def get(self, run_id: str, evidence_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            row = db.scalars(
                select(RunEvidenceRow).where(
                    RunEvidenceRow.run_id == run_id,
                    RunEvidenceRow.evidence_id == evidence_id,
                )
            ).first()
            return dict(row.evidence_json) if row else None

    def list_run(self, run_id: str) -> list[dict[str, Any]]:
        with self._sf() as db:
            rows = db.scalars(
                select(RunEvidenceRow)
                .where(RunEvidenceRow.run_id == run_id)
                .order_by(RunEvidenceRow.created_at.asc())
            ).all()
            return [dict(row.evidence_json) for row in rows]


class PgRunRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def create_run(
        self,
        run_id: str,
        workspace_id: str,
        conversation_id: str,
        mode: str,
        status: str,
        question: str,
        snapshot_id: str | None = None,
        semantic_version_id: str | None = None,
        policy_hash: str = "default",
        enqueue: bool = False,
        context_turns: list[dict[str, str]] | None = None,
        context: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        payload_hash: str = "",
        response: dict[str, Any] | None = None,
        idempotency_max_age_hours: int = 24,
    ) -> dict[str, Any]:
        orchestration: dict[str, Any] = {"clarification_revision": 0, **(context or {})}
        if context_turns:
            # Earlier turns a re-run must see although it has a conversation of its own (a pinned follow-up).
            orchestration["context_turns"] = [
                {"question": str(t.get("question", "")), "answer": str(t.get("answer", ""))} for t in context_turns
            ]
        with self._sf() as db:
            with db.begin():
                now = datetime.now(timezone.utc)
                if idempotency_key:
                    cutoff = now - timedelta(hours=idempotency_max_age_hours)
                    db.execute(delete(IdempotencyKeyRow).where(IdempotencyKeyRow.created_at < cutoff))
                    db.add(
                        IdempotencyKeyRow(
                            key=idempotency_key, payload_hash=payload_hash, status_code=202, response_json=response or {}
                        )
                    )
                    try:
                        db.flush()
                    except IntegrityError as exc:
                        raise IdempotencyKeyTaken(idempotency_key) from exc
                ensure_conversation(db, workspace_id, conversation_id, title=question[:PREVIEW_CHARS])
                row = RunRow(
                    run_id=run_id,
                    workspace_id=workspace_id,
                    conversation_id=conversation_id,
                    mode=mode,
                    status=status,
                    outcome=None,
                    snapshot_id=snapshot_id,
                    semantic_version_id=semantic_version_id,
                    policy_hash=policy_hash,
                    last_event_sequence=1,
                    owner_generation=1,
                    answer_json={"question": question},
                    question=question,
                    orchestration_json=orchestration,
                    created_at=now,
                )
                db.add(row)
                if enqueue:
                    db.flush()
                    _add_run_job(db, run_id)
            return {
                "run_id": run_id,
                "workspace_id": workspace_id,
                "conversation_id": conversation_id,
                "mode": mode,
                "status": status,
                "outcome": None,
                "snapshot_id": snapshot_id,
                "semantic_version_id": semantic_version_id,
                "question": question,
                "last_event_sequence": 1,
                "created_at": now.isoformat(),
                "clarification_revision": 0,
                "clarification_prompt": None,
                "clarification_answer": None,
            }

    def get_idempotent_response(self, key: str, max_age_hours: int) -> tuple[str, int, dict[str, Any]] | None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
        with self._sf() as db:
            row = db.scalar(
                select(IdempotencyKeyRow).where(IdempotencyKeyRow.key == key, IdempotencyKeyRow.created_at >= cutoff)
            )
            return (row.payload_hash, row.status_code, row.response_json) if row else None

    def save_idempotent_response(
        self, key: str, payload_hash: str, status_code: int, response: dict[str, Any], max_age_hours: int
    ) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
        try:
            with self._sf() as db:
                with db.begin():
                    db.execute(delete(IdempotencyKeyRow).where(IdempotencyKeyRow.created_at < cutoff))
                    db.merge(
                        IdempotencyKeyRow(
                            key=key, payload_hash=payload_hash, status_code=status_code, response_json=response
                        )
                    )
        except IntegrityError:
            pass

    def list_active_runs(self) -> list[dict[str, Any]]:
        with self._sf() as db:
            run_ids = db.scalars(
                select(RunRow.run_id).where(RunRow.status.in_(("queued", "running")))
            ).all()
        return [run for run_id in run_ids if (run := self.get_run(run_id)) is not None]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            row = db.get(RunRow, run_id)
            if not row or row.status == RunStatus.DELETED.value:
                return None
            ans = row.answer_json or {}
            state = row.orchestration_json or {}
            return {
                "run_id": row.run_id,
                "workspace_id": row.workspace_id,
                "conversation_id": row.conversation_id,
                "mode": row.mode,
                "status": row.status,
                "outcome": row.outcome,
                "snapshot_id": row.snapshot_id,
                "semantic_version_id": row.semantic_version_id,
                "last_event_sequence": row.last_event_sequence,
                "owner_generation": row.owner_generation,
                "question": ans.get("question", ""),
                "answer": ans,
                "clarification_revision": int(state.get("clarification_revision", 0)),
                "clarification_prompt": state.get("clarification_prompt"),
                "clarification_answer": state.get("clarification_answer"),
                "answer_id": ans.get("answer_id"),
                "context": _conversation_context(state),
                **_stored_error(ans),
                "created_at": row.created_at.isoformat(),
            }

    def list_runs(
        self,
        workspace_id: str,
        limit: int | None = None,
        before: datetime | None = None,
        since: datetime | None = None,
        before_run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._sf() as db:
            stmt = select(RunRow).where(RunRow.workspace_id == workspace_id, RunRow.status != RunStatus.DELETED.value)
            if before is not None and before_run_id is not None:
                stmt = stmt.where(
                    or_(RunRow.created_at < before, and_(RunRow.created_at == before, RunRow.run_id < before_run_id))
                )
            elif before is not None:
                stmt = stmt.where(RunRow.created_at < before)
            if since is not None:
                stmt = stmt.where(RunRow.created_at >= since)
            stmt = stmt.order_by(RunRow.created_at.desc(), RunRow.run_id.desc())
            if limit is not None:
                stmt = stmt.limit(limit)
            rows = db.scalars(stmt).all()
            res = []
            for r in rows:
                ans = r.answer_json or {}
                state = r.orchestration_json or {}
                res.append(
                    {
                        "run_id": r.run_id,
                        "workspace_id": r.workspace_id,
                        "conversation_id": r.conversation_id,
                        "mode": r.mode,
                        "status": r.status,
                        "outcome": r.outcome,
                        "snapshot_id": r.snapshot_id,
                        "semantic_version_id": r.semantic_version_id,
                        "last_event_sequence": r.last_event_sequence,
                        "question": ans.get("question", ""),
                        "answer": ans,
                        "clarification_revision": int(state.get("clarification_revision", 0)),
                        "clarification_prompt": state.get("clarification_prompt"),
                        "clarification_answer": state.get("clarification_answer"),
                        "answer_id": ans.get("answer_id"),
                        "context": _conversation_context(state),
                        **_stored_error(ans),
                        "created_at": r.created_at.isoformat(),
                    }
                )
            return res

    def delete_run(self, workspace_id: str, run_id: str) -> bool:
        with self._sf() as db:
            with db.begin():
                run = db.get(RunRow, run_id, with_for_update=True)
                if run is None or run.workspace_id != workspace_id or run.status == RunStatus.DELETED.value:
                    return False
                for model in (RunEventRow, RunEvidenceRow, RunTaskRow):
                    db.execute(delete(model).where(model.run_id == run_id))
                _delete_pins(db, and_(PinRow.workspace_id == workspace_id, PinRow.run_id == run_id))
                checkpoint_tables = {"checkpoint_writes", "checkpoint_blobs", "checkpoints"} & set(
                    inspect(db.connection()).get_table_names()
                )
                for table in sorted(checkpoint_tables):
                    db.execute(
                        text(f"DELETE FROM {table} WHERE thread_id = :graph OR thread_id LIKE :tasks"),
                        {"graph": f"run:{run_id}", "tasks": f"{run_id}:%"},
                    )
                # The run stays as a tombstone with its budget rows, so its spend still counts toward caps and usage.
                run.status = RunStatus.DELETED.value
                run.question = None
                run.answer_json = None
                run.orchestration_json = {}
                return True

    def conversation_turns(
        self, workspace_id: str, conversation_id: str, before_run_id: str, limit: int
    ) -> list[dict[str, str]]:
        with self._sf() as db:
            current = db.get(RunRow, before_run_id)
            if current is None:
                return []
            rows = db.scalars(
                select(RunRow)
                .where(
                    RunRow.workspace_id == workspace_id,
                    RunRow.conversation_id == conversation_id,
                    RunRow.status == RunStatus.COMPLETED.value,
                    RunRow.created_at < current.created_at,
                )
                .order_by(RunRow.created_at.desc())
                # Read a few extra rows so skipped fixed replies don't shrink the context.
                .limit(limit * 3)
            ).all()
            turns = [row for row in rows if (row.answer_json or {}).get("route") != ExecutionRoute.SMALL_TALK.value][:limit]
            return [
                {
                    "question": _asked(row.answer_json or {}, row.orchestration_json or {}),
                    "answer": str((row.answer_json or {}).get("sealed_markdown") or (row.answer_json or {}).get("summary_markdown", "")),
                }
                for row in reversed(turns)
            ]

    def get_orchestration_state(self, run_id: str) -> dict[str, Any]:
        with self._sf() as db:
            row = db.get(RunRow, run_id)
            return dict(row.orchestration_json or {}) if row else {}

    def claim_run(self, run_id: str) -> int | None:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, run_id, with_for_update=True)
                if not row or row.status not in {RunStatus.QUEUED.value, RunStatus.RUNNING.value}:
                    return None
                row.status = RunStatus.RUNNING.value
                row.owner_generation = (row.owner_generation or 0) + 1
                row.lease_expires_at = datetime.now(timezone.utc) + timedelta(seconds=RUN_LEASE_SECONDS)
                return int(row.owner_generation)

    def renew_lease(self, run_id: str, fence: int) -> bool:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, run_id, with_for_update=True)
                if not row or row.status != RunStatus.RUNNING.value or row.owner_generation != fence:
                    return False
                row.lease_expires_at = datetime.now(timezone.utc) + timedelta(seconds=RUN_LEASE_SECONDS)
                return True

    def requeue_stranded_runs(self) -> tuple[list[str], list[str]]:
        """Runs a worker took but stopped renewing, or whose published job never reached a worker: queue them again,
        or fail them once they have been queued again MAX_RUN_REQUEUES times. Runs that never had a lease (answered
        in the API process) are left alone."""
        requeued: list[str] = []
        failed: list[str] = []
        with self._sf() as db:
            with db.begin():
                rows = db.scalars(
                    select(RunRow)
                    .where(
                        RunRow.status.in_((RunStatus.QUEUED.value, RunStatus.RUNNING.value)),
                        RunRow.lease_expires_at < datetime.now(timezone.utc),
                    )
                    .with_for_update(skip_locked=True)
                ).all()
                if not rows:
                    return requeued, failed
                # Read after the rows are locked, so a job another process just added for one of them is seen.
                pending = {str((payload or {}).get("run_id")) for payload in db.scalars(select(OutboxJobRow.payload_json)).all()}
                for row in rows:
                    if row.run_id in pending:
                        continue
                    row.lease_expires_at = None
                    state = dict(row.orchestration_json or {})
                    requeues = int(state.get("requeues", 0)) + 1
                    if requeues > MAX_RUN_REQUEUES:
                        row.status = RunStatus.FAILED.value
                        row.outcome = "failed"
                        row.answer_json = {**(row.answer_json or {}), **STRANDED_RUN_ERROR.payload()}
                        _append_run_event(
                            db, row, EventType.RUN_FINISHED, {"status": RunStatus.FAILED.value, **STRANDED_RUN_ERROR.payload()}
                        )
                        failed.append(row.run_id)
                        continue
                    row.orchestration_json = {**state, "requeues": requeues}
                    if row.status == RunStatus.RUNNING.value:
                        row.status = RunStatus.QUEUED.value
                        _append_run_event(db, row, EventType.RUN_STATUS, {"status": RunStatus.QUEUED.value})
                    _add_run_job(db, row.run_id)
                    requeued.append(row.run_id)
        return requeued, failed

    def save_plan(self, run_id: str, plan: dict[str, Any], fence: int | None = None) -> bool:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, run_id, with_for_update=True)
                if not row or row.status == RunStatus.CANCELLED.value:
                    return False
                if fence is not None and row.owner_generation != fence:
                    return False
                state = dict(row.orchestration_json or {})
                state["plan"] = plan
                row.orchestration_json = state
        return True

    def pause_for_clarification(self, run_id: str, prompt: str, fence: int | None = None) -> tuple[RunEvent, ...]:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, run_id, with_for_update=True)
                if not row or row.status not in {RunStatus.QUEUED.value, RunStatus.RUNNING.value}:
                    return ()
                if fence is not None and row.owner_generation != fence:
                    return ()
                state = dict(row.orchestration_json or {})
                revision = int(state.get("clarification_revision", 0))
                state["clarification_prompt"] = prompt
                row.orchestration_json = state
                row.status = RunStatus.AWAITING_INPUT.value
                status_event = _append_run_event(
                    db,
                    row,
                    EventType.RUN_STATUS,
                    {"status": RunStatus.AWAITING_INPUT.value},
                )
                clarification_event = _append_run_event(
                    db,
                    row,
                    EventType.CLARIFICATION_REQUIRED,
                    {"prompt": prompt, "revision": revision},
                )
                return status_event, clarification_event

    def submit_clarification(
        self,
        run_id: str,
        expected_revision: int,
        answer: str,
        enqueue: bool = False,
    ) -> tuple[dict[str, Any] | None, RunEvent | None]:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, run_id, with_for_update=True)
                if not row or row.status != RunStatus.AWAITING_INPUT.value:
                    return None, None
                state = dict(row.orchestration_json or {})
                revision = int(state.get("clarification_revision", 0))
                if revision != expected_revision:
                    return None, None
                state["clarification_answer"] = answer
                state["last_clarification_prompt"] = state.get("clarification_prompt")
                state["clarification_prompt"] = None
                state["clarification_revision"] = revision + 1
                row.orchestration_json = state
                row.status = RunStatus.QUEUED.value
                row.outcome = None
                event = _append_run_event(
                    db,
                    row,
                    EventType.RUN_STATUS,
                    {"status": RunStatus.QUEUED.value, "revision": revision + 1},
                )
                if enqueue:
                    _add_run_job(db, run_id)
        return self.get_run(run_id), event

    def add_run_message(self, run_id: str, message_id: str, text: str, limit: int) -> RunEvent | None:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, run_id, with_for_update=True)
                if not row or row.status not in (RunStatus.QUEUED.value, RunStatus.RUNNING.value):
                    return None
                state = dict(row.orchestration_json or {})
                added = list(state.get("added_messages") or [])
                if state.get("inbox_closed") or len(added) >= limit:
                    return None
                state["added_messages"] = [*added, {"message_id": message_id, "text": text}]
                row.orchestration_json = state
                return _append_run_event(db, row, EventType.MESSAGE_ADDED, {"message_id": message_id, "text": text})

    def take_run_messages(self, run_id: str, *, close: bool = False) -> list[dict[str, str]]:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, run_id, with_for_update=True)
                if not row:
                    return []
                state = dict(row.orchestration_json or {})
                delivered = set(state.get("delivered_messages") or ())
                new = [dict(m) for m in state.get("added_messages") or () if m.get("message_id") not in delivered]
                if not new and not close:
                    return []
                state["delivered_messages"] = [*delivered, *(m["message_id"] for m in new)]
                if close:
                    state["inbox_closed"] = True
                row.orchestration_json = state
                return new

    def window_runs(self, workspace_id: str, since: datetime | None = None) -> list[tuple[str, str, str]]:
        with self._sf() as db:
            stmt = select(RunRow.run_id, RunRow.mode, RunRow.status).where(RunRow.workspace_id == workspace_id)
            if since is not None:
                stmt = stmt.where(RunRow.created_at >= since)
            return [(str(r), str(m), str(s)) for r, m, s in db.execute(stmt).all()]

    def usage_rows(self, workspace_id: str, since: datetime | None = None) -> list[dict[str, Any]]:
        """One light row per run in the window: enough to filter, sort and bucket usage without loading answers."""
        with self._sf() as db:
            stmt = select(
                RunRow.run_id,
                RunRow.mode,
                RunRow.status,
                RunRow.created_at,
                # Rows written before the column existed still carry the question only in the JSON.
                func.coalesce(RunRow.question, RunRow.answer_json["question"].as_string()),
                RunRow.answer_json["error"].as_string(),
            ).where(RunRow.workspace_id == workspace_id)
            if since is not None:
                stmt = stmt.where(RunRow.created_at >= since)
            return [
                {
                    "run_id": str(run_id),
                    "mode": str(mode),
                    "status": str(status),
                    "created_at": created_at.isoformat(),
                    "question": str(question or ""),
                    "error": error or None,
                }
                for run_id, mode, status, created_at, question, error in db.execute(stmt).all()
            ]

    def get_runs_by_ids(self, run_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Several runs in one query, keyed by id. Missing ids are simply absent."""
        if not run_ids:
            return {}
        with self._sf() as db:
            rows = db.scalars(select(RunRow).where(RunRow.run_id.in_(run_ids), RunRow.status != RunStatus.DELETED.value)).all()
            return {
                row.run_id: {
                    "run_id": row.run_id,
                    "workspace_id": row.workspace_id,
                    "conversation_id": row.conversation_id,
                    "mode": row.mode,
                    "status": row.status,
                    "outcome": row.outcome,
                    "snapshot_id": row.snapshot_id,
                    "question": (row.answer_json or {}).get("question", ""),
                    "answer": row.answer_json or {},
                    **_stored_error(row.answer_json or {}),
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            }

    def run_ids_since(self, workspace_id: str | None, since: datetime) -> list[str]:
        query = select(RunRow.run_id).where(RunRow.created_at >= since)
        if workspace_id is not None:
            query = query.where(RunRow.workspace_id == workspace_id)
        with self._sf() as db:
            return list(db.scalars(query).all())

    def count_queued_runs(self) -> int:
        with self._sf() as db:
            return int(
                db.scalar(select(func.count()).select_from(RunRow).where(RunRow.status == RunStatus.QUEUED.value))
                or 0
            )

    def update_status(
        self,
        run_id: str,
        status: RunStatus | str,
        outcome: str | None = None,
        event: RunEvent | None = None,
        error: RunError | None = None,
        unless_cancelled: bool = False,
        unless_finished: bool = False,
    ) -> bool:
        st_val = status.value if hasattr(status, "value") else str(status)
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, run_id, with_for_update=True)
                if not row:
                    return False
                if unless_cancelled and row.status == RunStatus.CANCELLED.value:
                    return False
                if unless_finished and row.status in FINISHED_RUN_STATUSES:
                    return False
                row.status = st_val
                if outcome is not None:
                    row.outcome = outcome
                if error is not None:
                    row.answer_json = {**(row.answer_json or {}), **error.payload()}
                if event is not None:
                    db.add(
                        RunEventRow(
                            event_id=event.event_id,
                            run_id=event.run_id,
                            workspace_id=event.workspace_id,
                            sequence=event.sequence,
                            type=event.type.value if hasattr(event.type, "value") else str(event.type),
                            payload_json=dict(event.payload),
                            occurred_at=event.occurred_at,
                        )
                    )
                    row.last_event_sequence = event.sequence
        return True

    def claim_outbox_jobs(self, limit: int = 20, stale_after_seconds: int = OUTBOX_STALE_SECONDS) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        stale = now - timedelta(seconds=stale_after_seconds)
        with self._sf() as db:
            with db.begin():
                rows = db.scalars(
                    select(OutboxJobRow)
                    .where(
                        (OutboxJobRow.status == "pending")
                        | ((OutboxJobRow.status == "publishing") & (OutboxJobRow.claimed_at < stale))
                    )
                    .order_by(OutboxJobRow.created_at)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                ).all()
                for row in rows:
                    row.status = "publishing"
                    row.claimed_at = now
                    row.attempts += 1
                return [{"job_id": r.job_id, "job_type": r.job_type, "payload": dict(r.payload_json)} for r in rows]

    def finish_outbox_job(self, job_id: str, published: bool) -> None:
        with self._sf() as db:
            with db.begin():
                row = db.get(OutboxJobRow, job_id, with_for_update=True)
                if row is None:
                    return
                if published:
                    run = db.get(RunRow, str((row.payload_json or {}).get("run_id")), with_for_update=True)
                    if run is not None and run.status == RunStatus.QUEUED.value:
                        run.lease_expires_at = datetime.now(timezone.utc) + timedelta(seconds=QUEUED_RUN_GRACE_SECONDS)
                    db.delete(row)
                else:
                    row.status = "pending"
                    row.claimed_at = None

    def save_answer(
        self, answer: Answer, final_status: str = "completed", fence: int | None = None, mark_finished: bool = True
    ) -> bool:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunRow, answer.run_id, with_for_update=True)
                if not row or row.status == RunStatus.CANCELLED.value:
                    return False
                if fence is not None and row.owner_generation != fence:
                    return False
                existing_ans = dict(row.answer_json or {})
                existing_ans.update(
                    {
                        "answer_id": answer.answer_id,
                        "summary_markdown": answer.summary_markdown,
                        "sealed_markdown": answer.sealed_markdown,
                        "figures": [asdict(figure) for figure in answer.figures],
                        "limitations": list(answer.limitations),
                        "snapshot_id": answer.snapshot_id,
                        "semantic_version_id": answer.semantic_version_id,
                        "claims": [
                            {
                                "claim_id": c.claim_id,
                                "label": c.label,
                                "statement": c.statement,
                                "value": str(c.value) if c.value is not None else None,
                                "unit": c.unit,
                                "currency": c.currency,
                                "evidence_ids": list(c.evidence_ids),
                            }
                            for c in answer.claims
                        ],
                        "charts": [asdict(chart) for chart in answer.charts],
                        "follow_ups": list(answer.follow_ups),
                        "assumptions": [asdict(assumption) for assumption in answer.assumptions],
                        "added_messages": list(answer.added_messages),
                        "outcome": answer.outcome,
                        "route": answer.route,
                        "criteria": [
                            {**asdict(criterion), "evidence_ids": list(criterion.evidence_ids)} for criterion in answer.criteria
                        ],
                    }
                )
                row.answer_json = existing_ans
                if mark_finished:
                    row.status = final_status
                    row.outcome = answer.outcome if final_status == "completed" else final_status
        return True


class PgCredentialRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def save_credential(self, workspace_id: str, provider: str, encrypted_payload: str) -> None:
        with self._sf() as db:
            with db.begin():
                ensure_workspace(db, workspace_id)
                stmt = select(CredentialRefRow).where(
                    CredentialRefRow.workspace_id == workspace_id,
                    CredentialRefRow.provider_or_source == provider,
                )
                existing = db.scalars(stmt).first()
                if existing:
                    existing.encrypted_payload = encrypted_payload
                    existing.revoked = False
                    existing.generation += 1
                else:
                    cred_id = f"cred_{uuid.uuid4().hex[:12]}"
                    db.add(
                        CredentialRefRow(
                            credential_id=cred_id,
                            workspace_id=workspace_id,
                            provider_or_source=provider,
                            generation=1,
                            encrypted_payload=encrypted_payload,
                            revoked=False,
                        )
                    )

    def rotate_credential(self, credential_id: str, generation: int, encrypted_payload: str) -> bool:
        with self._sf() as db:
            with db.begin():
                res = db.execute(
                    update(CredentialRefRow)
                    .where(
                        CredentialRefRow.credential_id == credential_id,
                        CredentialRefRow.generation == generation,
                        CredentialRefRow.revoked.is_(False),
                    )
                    .values(encrypted_payload=encrypted_payload, generation=generation + 1)
                )
                return bool(res.rowcount)

    def revoke_credential(self, workspace_id: str, provider: str) -> bool:
        with self._sf() as db:
            with db.begin():
                res = db.execute(
                    update(CredentialRefRow)
                    .where(
                        CredentialRefRow.workspace_id == workspace_id,
                        CredentialRefRow.provider_or_source == provider,
                        CredentialRefRow.revoked.is_(False),
                    )
                    .values(revoked=True)
                )
                return bool(res.rowcount)

    def list_active_credentials(self, workspace_id: str | None = None) -> list[dict[str, Any]]:
        with self._sf() as db:
            stmt = select(CredentialRefRow).where(CredentialRefRow.revoked.is_(False))
            if workspace_id:
                stmt = stmt.where(CredentialRefRow.workspace_id == workspace_id)
            rows = db.scalars(stmt).all()
            return [
                {
                    "credential_id": r.credential_id,
                    "workspace_id": r.workspace_id,
                    "provider": r.provider_or_source,
                    "generation": r.generation,
                    "encrypted_payload": r.encrypted_payload,
                }
                for r in rows
            ]


class PgRoutingRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def get_policy(self, workspace_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            stmt = (
                select(RoutingPolicyRow)
                .where(RoutingPolicyRow.workspace_id == workspace_id)
                .order_by(RoutingPolicyRow.policy_version.desc())
            )
            row = db.scalars(stmt).first()
            if not row:
                return None
            return {
                "policy_version": row.policy_version,
                "workspace_id": row.workspace_id,
                **row.policy_json,
            }

    def save_policy(
        self,
        workspace_id: str,
        policy_dict: dict[str, Any],
        expected_version: int | None = None,
    ) -> dict[str, Any]:
        try:
            with self._sf() as db:
                with db.begin():
                    ensure_workspace(db, workspace_id)
                    stmt = (
                        select(RoutingPolicyRow)
                        .where(RoutingPolicyRow.workspace_id == workspace_id)
                        .order_by(RoutingPolicyRow.policy_version.desc())
                    )
                    current = db.scalars(stmt).first()
                    if current and expected_version is not None and current.policy_version != expected_version:
                        raise VersionConflictError("Routing policy version conflict")

                    next_ver = (current.policy_version + 1) if current else ((expected_version or 1) + 1)
                    row = RoutingPolicyRow(
                        policy_version=next_ver,
                        workspace_id=workspace_id,
                        policy_json=policy_dict,
                    )
                    db.add(row)
                    db.flush()
                    return {
                        "policy_version": row.policy_version,
                        "workspace_id": row.workspace_id,
                        **row.policy_json,
                    }
        except IntegrityError as exc:
            # A concurrent save took the same (workspace_id, policy_version); report it as a version conflict.
            raise VersionConflictError("Routing policy version conflict") from exc


class PgSnapshotRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def reserve_snapshot_version(
        self,
        workspace_id: str,
        source_id: str,
        source_family: str,
        source_name: str,
        source_config: dict[str, Any],
    ) -> int:
        try:
            return self._increment_source_version(workspace_id, source_id, source_family, source_name, source_config)
        except IntegrityError:
            return self._increment_source_version(workspace_id, source_id, source_family, source_name, source_config)

    def _increment_source_version(
        self,
        workspace_id: str,
        source_id: str,
        source_family: str,
        source_name: str,
        source_config: dict[str, Any],
    ) -> int:
        with self._sf() as db:
            with db.begin():
                version = db.execute(
                    update(SourceRow)
                    .where(SourceRow.source_id == source_id, SourceRow.workspace_id == workspace_id)
                    .values(last_version=SourceRow.last_version + 1)
                    .returning(SourceRow.last_version)
                ).scalar_one_or_none()
                if version is not None:
                    return int(version)
                if db.get(SourceRow, source_id) is not None:
                    raise ValidationError("Source belongs to a different workspace.")
                ensure_workspace(db, workspace_id)
                db.add(
                    SourceRow(
                        source_id=source_id,
                        workspace_id=workspace_id,
                        family=source_family,
                        name=source_name,
                        config_json=source_config,
                        last_version=1,
                    )
                )
                db.flush()
                return 1

    def save_snapshot(
        self,
        workspace_id: str,
        source_id: str,
        snapshot_id: str,
        version: int,
        schema_fingerprint: str,
        manifest_json: dict[str, Any],
        artifact_id: str,
        sha256: str,
        source_config: dict[str, Any] | None = None,
        semantics_json: dict[str, Any] | None = None,
    ) -> None:
        with self._sf() as db:
            with db.begin():
                src = db.get(SourceRow, source_id)
                if src is None or src.workspace_id != workspace_id:
                    raise ValidationError("Reserve a snapshot version for this source before saving it.")
                src.current_snapshot_id = snapshot_id
                src.config_json = source_config or src.config_json
                db.flush()

                manifest_row = db.get(SnapshotManifestRow, snapshot_id)
                if not manifest_row:
                    manifest_row = SnapshotManifestRow(
                        snapshot_id=snapshot_id,
                        workspace_id=workspace_id,
                        source_id=source_id,
                        version=version,
                        schema_fingerprint=schema_fingerprint,
                        manifest_json=manifest_json,
                        artifact_id=artifact_id,
                        sha256=sha256,
                    )
                    db.add(manifest_row)
                    db.flush()

                if semantics_json:
                    sem_id = semantics_json.get("semantic_version_id") or f"sem_{uuid.uuid4().hex[:10]}"
                    sem_row = db.get(SemanticVersionRow, sem_id)
                    if not sem_row:
                        sem_row = SemanticVersionRow(
                            semantic_version_id=sem_id,
                            workspace_id=workspace_id,
                            snapshot_id=snapshot_id,
                            version=int(semantics_json.get("version", 1)),
                            approved=bool(semantics_json.get("approved", False)),
                            definitions_json=semantics_json,
                        )
                        db.add(sem_row)
                        db.flush()

    def current_snapshot_id_for_source(self, workspace_id: str, source_id: str) -> str | None:
        """The source's latest saved snapshot, read before a re-import replaces it (definitions carry over)."""
        with self._sf() as db:
            src = db.get(SourceRow, source_id)
            if src is None or src.workspace_id != workspace_id:
                return None
            return src.current_snapshot_id

    def get_snapshot(self, snapshot_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            snap = db.get(SnapshotManifestRow, snapshot_id)
            if not snap:
                return None
            res = dict(snap.manifest_json)
            res.update(
                {
                    "snapshot_id": snap.snapshot_id,
                    "workspace_id": snap.workspace_id,
                    "source_id": snap.source_id,
                    "version": snap.version,
                    "schema_fingerprint": snap.schema_fingerprint,
                    "artifact_id": snap.artifact_id,
                    "sha256": snap.sha256,
                    "created_at": snap.created_at.isoformat(),
                }
            )
            return res

    def list_dataset_notes(self, workspace_id: str, source_id: str) -> list[dict[str, Any]]:
        with self._sf() as db:
            rows = db.scalars(
                select(DatasetNoteRow)
                .where(DatasetNoteRow.workspace_id == workspace_id, DatasetNoteRow.source_id == source_id)
                .order_by(DatasetNoteRow.created_at, DatasetNoteRow.note_id)
            ).all()
            return [{"note_id": r.note_id, "text": r.text, "created_at": r.created_at.isoformat()} for r in rows]

    def add_dataset_note(self, workspace_id: str, source_id: str, note_id: str, text: str, limit: int) -> dict[str, Any] | None:
        """Save a note, or return None when the source already has `limit` of them."""
        with self._sf() as db:
            with db.begin():
                ensure_workspace(db, workspace_id)
                count = db.scalar(
                    select(func.count())
                    .select_from(DatasetNoteRow)
                    .where(DatasetNoteRow.workspace_id == workspace_id, DatasetNoteRow.source_id == source_id)
                )
                if int(count or 0) >= limit:
                    return None
                row = DatasetNoteRow(note_id=note_id, workspace_id=workspace_id, source_id=source_id, text=text, created_at=datetime.now(timezone.utc))
                db.add(row)
                db.flush()
                return {"note_id": row.note_id, "text": row.text, "created_at": row.created_at.isoformat()}

    def delete_dataset_note(self, workspace_id: str, source_id: str, note_id: str) -> bool:
        with self._sf() as db:
            with db.begin():
                res = db.execute(
                    delete(DatasetNoteRow).where(
                        DatasetNoteRow.workspace_id == workspace_id, DatasetNoteRow.source_id == source_id, DatasetNoteRow.note_id == note_id
                    )
                )
                return bool(res.rowcount)

    def list_snapshots(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._sf() as db:
            snaps = db.scalars(
                select(SnapshotManifestRow)
                .where(SnapshotManifestRow.workspace_id == workspace_id)
                .order_by(SnapshotManifestRow.created_at.desc())
            ).all()
            latest_semantics: dict[str, SemanticVersionRow] = {}
            for sem_row in db.scalars(
                select(SemanticVersionRow)
                .where(SemanticVersionRow.snapshot_id.in_([s.snapshot_id for s in snaps]))
                .order_by(SemanticVersionRow.version.desc())
            ):
                latest_semantics.setdefault(sem_row.snapshot_id, sem_row)
            res = []
            for s in snaps:
                item = dict(s.manifest_json)
                item.update(
                    {
                        "snapshot_id": s.snapshot_id,
                        "workspace_id": s.workspace_id,
                        "source_id": s.source_id,
                        "version": s.version,
                        "schema_fingerprint": s.schema_fingerprint,
                        "artifact_id": s.artifact_id,
                        "sha256": s.sha256,
                        "created_at": s.created_at.isoformat(),
                    }
                )
                sem = latest_semantics.get(s.snapshot_id)
                if sem:
                    item["semantic_version_id"] = sem.semantic_version_id
                    item["approved"] = sem.approved
                res.append(item)
            return res

    def delete_snapshot(self, workspace_id: str, snapshot_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                snap = db.get(SnapshotManifestRow, snapshot_id, with_for_update=True)
                if snap is None or snap.workspace_id != workspace_id:
                    return None
                removed = dict(snap.manifest_json)
                db.execute(delete(SemanticVersionRow).where(SemanticVersionRow.snapshot_id == snapshot_id))
                source = db.get(SourceRow, snap.source_id)
                if source is not None and source.current_snapshot_id == snapshot_id:
                    source.current_snapshot_id = None
                db.delete(snap)
                return removed

    def pinned_runs_for_snapshot(self, workspace_id: str, snapshot_id: str) -> list[str]:
        with self._sf() as db:
            return list(
                db.scalars(
                    select(PinRow.run_id)
                    .join(RunRow, RunRow.run_id == PinRow.run_id)
                    .outerjoin(DashboardCardRow, DashboardCardRow.pin_id == PinRow.pin_id)
                    .outerjoin(CardResultRow, CardResultRow.result_id == DashboardCardRow.result_id)
                    .where(
                        PinRow.workspace_id == workspace_id,
                        PinRow.dashboard_id.is_not(None),
                        or_(RunRow.snapshot_id == snapshot_id, CardResultRow.snapshot_id == snapshot_id),
                    )
                )
            )

    def get_semantics(self, snapshot_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            sem = db.scalars(
                select(SemanticVersionRow)
                .where(SemanticVersionRow.snapshot_id == snapshot_id)
                .order_by(SemanticVersionRow.version.desc())
            ).first()
            if not sem:
                return None
            res = dict(sem.definitions_json)
            res["semantic_version_id"] = sem.semantic_version_id
            res["snapshot_id"] = sem.snapshot_id
            res["version"] = sem.version
            res["approved"] = sem.approved
            return res

    def approve_semantics(self, snapshot_id: str, expected_version: int) -> dict[str, Any]:
        try:
            with self._sf() as db:
                with db.begin():
                    current = db.scalars(
                        select(SemanticVersionRow)
                        .where(SemanticVersionRow.snapshot_id == snapshot_id)
                        .order_by(SemanticVersionRow.version.desc())
                    ).first()
                    if not current:
                        raise NotFoundError("Semantic version not found")
                    if current.version != expected_version:
                        raise VersionConflictError("Semantic version conflict")
                    approved = SemanticVersionRow(
                        semantic_version_id=f"sem_{uuid.uuid4().hex[:10]}",
                        workspace_id=current.workspace_id,
                        snapshot_id=snapshot_id,
                        version=current.version + 1,
                        approved=True,
                        definitions_json={**current.definitions_json, "approved": True, "version": current.version + 1},
                    )
                    db.add(approved)
                    db.flush()
                    return {
                        **approved.definitions_json,
                        "semantic_version_id": approved.semantic_version_id,
                        "snapshot_id": snapshot_id,
                        "version": approved.version,
                        "approved": True,
                    }
        except IntegrityError as exc:
            raise VersionConflictError("Semantic version conflict") from exc

    def update_semantics(
        self,
        snapshot_id: str,
        expected_version: int,
        metric_edits: list[dict[str, Any]],
        *,
        remove_metric_ids: list[str] | None = None,
        add_metrics: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Record an edited semantic version while preserving prior versions as history. `add_metrics` are complete,
        already-validated user definitions appended after the existing ones."""
        edits_by_id = {str(e["metric_id"]): e for e in metric_edits}
        removed = set(remove_metric_ids or ())
        try:
            with self._sf() as db:
                with db.begin():
                    current = db.scalars(
                        select(SemanticVersionRow)
                        .where(SemanticVersionRow.snapshot_id == snapshot_id)
                        .order_by(SemanticVersionRow.version.desc())
                    ).first()
                    if not current:
                        raise NotFoundError("Semantic version not found")
                    if current.version != expected_version:
                        raise VersionConflictError("Semantic version conflict")
                    next_metrics: list[dict[str, Any]] = []
                    for metric in current.definitions_json.get("metrics") or []:
                        mid = str(metric.get("metric_id") or "")
                        if mid in removed:
                            continue
                        updated = dict(metric)
                        edit = edits_by_id.get(mid)
                        if edit is not None:
                            updated["display_name"] = edit["display_name"]
                            if "unit" in edit and edit["unit"] is not None:
                                updated["unit"] = edit["unit"]
                            if "currency" in edit:
                                updated["currency"] = edit["currency"]
                            if edit.get("polarity"):
                                updated["polarity"] = edit["polarity"]
                        next_metrics.append(updated)
                    next_metrics.extend(dict(m) for m in add_metrics or ())
                    next_version = current.version + 1
                    next_defs = {
                        **current.definitions_json,
                        "metrics": next_metrics,
                        "approved": False,
                        "version": next_version,
                    }
                    edited = SemanticVersionRow(
                        semantic_version_id=f"sem_{uuid.uuid4().hex[:10]}",
                        workspace_id=current.workspace_id,
                        snapshot_id=snapshot_id,
                        version=next_version,
                        approved=False,
                        definitions_json=next_defs,
                    )
                    db.add(edited)
                    db.flush()
                    return {
                        **next_defs,
                        "semantic_version_id": edited.semantic_version_id,
                        "snapshot_id": snapshot_id,
                        "version": edited.version,
                        "approved": False,
                    }
        except IntegrityError as exc:
            raise VersionConflictError("Semantic version conflict") from exc


def _pin_from_row(p: PinRow) -> dict[str, Any]:
    state = p.artifact_json or {}
    return {
        "pin_id": p.pin_id,
        "workspace_id": p.workspace_id,
        "dashboard_id": p.dashboard_id,
        "title": p.title,
        "question_text": p.question_text,
        "run_id": p.run_id,
        "part": p.part,
        "version": p.version,
        "created_at": _aware(p.created_at).isoformat(),
        "auto_refresh": bool(state.get("auto_refresh")),
        "latest_run_id": state.get("latest_run_id"),
        "schedule": state.get("schedule") or "off",
        "next_run_at": state.get("next_run_at"),
        "alert": state.get("alert"),
        "chart": state.get("chart") or "auto",
    }


class PgPinRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def create_pin(
        self,
        pin_id: str,
        workspace_id: str,
        title: str,
        question_text: str,
        run_id: str,
        artifact_json: dict[str, Any] | None = None,
        *,
        dashboard_id: str = DEFAULT_DASHBOARD,
        part: str = "",
    ) -> dict[str, Any]:
        try:
            with self._sf() as db:
                with db.begin():
                    if dashboard_id == DEFAULT_DASHBOARD:
                        dashboard_id = ensure_default_dashboard(db, workspace_id)
                    pin = PinRow(
                        pin_id=pin_id,
                        workspace_id=workspace_id,
                        dashboard_id=dashboard_id,
                        title=title,
                        question_text=question_text,
                        run_id=run_id,
                        part=part,
                        version=1,
                        artifact_json=artifact_json or {},
                        created_at=datetime.now(timezone.utc),
                    )
                    db.add(pin)
                    db.flush()
                    return _pin_from_row(pin)
        except IntegrityError:
            # uq_pins_dashboard_run_part: a concurrent request already pinned this to the same dashboard; return that pin.
            pinned = self.list_pins(workspace_id, dashboard_id)
            existing = next((p for p in pinned if (p["run_id"], p["part"]) == (run_id, part)), None)
            if existing is None:
                raise
            return existing

    def list_pins(self, workspace_id: str, dashboard_id: str | None = None) -> list[dict[str, Any]]:
        where = PinRow.dashboard_id == dashboard_id if dashboard_id else PinRow.dashboard_id.is_not(None)
        with self._sf() as db:
            pins = db.scalars(select(PinRow).where(PinRow.workspace_id == workspace_id, where).order_by(PinRow.created_at.desc())).all()
            return [_pin_from_row(p) for p in pins]

    def due_pins(self, now: datetime) -> list[dict[str, Any]]:
        """Pins on a schedule whose next run time has passed, across every workspace."""
        with self._sf() as db:
            rows = db.scalars(select(PinRow).where(PinRow.dashboard_id.is_not(None))).all()
            due = []
            for p in rows:
                state = p.artifact_json or {}
                if state.get("schedule") in ("daily", "weekly") and state.get("next_run_at") and str(state["next_run_at"]) <= now.isoformat():
                    due.append({"pin_id": p.pin_id, "workspace_id": p.workspace_id, "schedule": state["schedule"], "next_run_at": state["next_run_at"]})
            return due

    def claim_due_pin(self, pin_id: str, expected_next_run_at: str, new_next_run_at: str) -> bool:
        """Move a due pin to its next slot. False when another process already took this slot."""
        with self._sf() as db:
            with db.begin():
                pin = db.get(PinRow, pin_id, with_for_update=True)
                if pin is None or (pin.artifact_json or {}).get("next_run_at") != expected_next_run_at:
                    return False
                pin.artifact_json = {**(pin.artifact_json or {}), "next_run_at": new_next_run_at}
                return True

    def update_pin_state(self, workspace_id: str, pin_id: str, changes: dict[str, Any]) -> bool:
        updates = dict(changes)
        new_title, new_dashboard = updates.pop("title", None), updates.pop("dashboard_id", None)
        with self._sf() as db:
            with db.begin():
                pin = db.get(PinRow, pin_id, with_for_update=True)
                if pin is None or pin.workspace_id != workspace_id:
                    return False
                if new_title is not None:
                    pin.title = str(new_title)
                if new_dashboard is not None:
                    pin.dashboard_id = str(new_dashboard)
                if updates:
                    pin.artifact_json = {**(pin.artifact_json or {}), **updates}
                return True

    def delete_pin(self, workspace_id: str, pin_id: str) -> bool:
        with self._sf() as db:
            with db.begin():
                return _delete_pins(db, and_(PinRow.workspace_id == workspace_id, PinRow.pin_id == pin_id)) > 0


MAX_RESULTS_PER_CARD = 400
MAX_RESULTS_WITH_EVIDENCE = 30


def _delete_pins(db: Session, pins: Any) -> int:
    ids = db.scalars(select(PinRow.pin_id).where(pins)).all()
    cards = db.scalars(select(DashboardCardRow.card_id).where(DashboardCardRow.pin_id.in_(ids))).all()
    db.execute(delete(CardResultRow).where(CardResultRow.card_id.in_(cards)))
    db.execute(delete(DashboardCardRow).where(DashboardCardRow.card_id.in_(cards)))
    db.execute(delete(PinRow).where(PinRow.pin_id.in_(ids)))
    return len(ids)


def _card_from_row(row: DashboardCardRow, part: str, result: CardResultRow | None) -> dict[str, Any]:
    return {
        "card_id": row.card_id,
        "workspace_id": row.workspace_id,
        "pin_id": row.pin_id,
        "part": part,
        "run_id": row.run_id,
        "source_id": row.source_id,
        "spec_version": row.spec_version,
        "spec": row.spec_json,
        "error": row.error_text,
        "result": _card_result_from_row(result) if result is not None else None,
    }


def _card_result_from_row(row: CardResultRow) -> dict[str, Any]:
    return {
        **row.result_json,
        "result_id": row.result_id,
        "card_id": row.card_id,
        "snapshot_id": row.snapshot_id,
        "spec_version": row.spec_version,
        "trigger": row.trigger,
        "result_hash": row.result_hash,
        "duration_ms": row.duration_ms,
        "executed_at": _aware(row.executed_at).isoformat(),
    }


class PgCardRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def _load(self, *conditions: Any) -> list[dict[str, Any]]:
        with self._sf() as db:
            rows = db.execute(
                select(DashboardCardRow, PinRow.part, CardResultRow)
                .join(PinRow, PinRow.pin_id == DashboardCardRow.pin_id)
                .outerjoin(CardResultRow, CardResultRow.result_id == DashboardCardRow.result_id)
                .where(*conditions)
            ).all()
            return [_card_from_row(card, part, result) for card, part, result in rows]

    def cards_by_pin(self, workspace_id: str, pin_ids: list[str]) -> dict[str, dict[str, Any]]:
        found = self._load(DashboardCardRow.workspace_id == workspace_id, DashboardCardRow.pin_id.in_(pin_ids))
        return {card["pin_id"]: card for card in found}

    def get_card(self, workspace_id: str, card_id: str) -> dict[str, Any] | None:
        found = self._load(DashboardCardRow.workspace_id == workspace_id, DashboardCardRow.card_id == card_id)
        return found[0] if found else None

    def save_card(
        self, *, workspace_id: str, pin_id: str, run_id: str, source_id: str, spec: dict[str, Any] | None
    ) -> dict[str, Any]:
        """Define a pin's card from an answer, dropping the result of an earlier one. The first call for an answer wins."""
        try:
            with self._sf() as db:
                with db.begin():
                    row = db.scalars(select(DashboardCardRow).where(DashboardCardRow.pin_id == pin_id).with_for_update()).first()
                    if row is None:
                        row = DashboardCardRow(
                            card_id=f"card_{uuid.uuid4().hex[:10]}", workspace_id=workspace_id, pin_id=pin_id, spec_version=0
                        )
                        db.add(row)
                    if row.run_id != run_id:
                        row.run_id, row.source_id, row.spec_json = run_id, source_id, spec
                        row.spec_version += 1
                        row.result_id = row.error_text = None
                        row.updated_at = datetime.now(timezone.utc)
        except IntegrityError:
            pass
        return self.cards_by_pin(workspace_id, [pin_id])[pin_id]

    def update_spec(self, card_id: str, expected_version: int, spec: dict[str, Any]) -> bool:
        with self._sf() as db:
            with db.begin():
                row = db.get(DashboardCardRow, card_id, with_for_update=True)
                if row is None or row.spec_version != expected_version:
                    return False
                row.spec_json = spec
                row.spec_version += 1
                row.updated_at = datetime.now(timezone.utc)
                return True

    def add_result(
        self,
        card: dict[str, Any],
        *,
        snapshot_id: str,
        trigger: str,
        result: dict[str, Any],
        evidence: list[dict[str, Any]],
        result_hash: str,
        duration_ms: int,
    ) -> dict[str, Any] | None:
        """Keep a re-run's result. None when the card was deleted or given another definition meanwhile."""
        with self._sf() as db:
            with db.begin():
                row = db.get(DashboardCardRow, card["card_id"], with_for_update=True)
                if row is None or row.spec_version != card["spec_version"]:
                    return None
                stored = CardResultRow(
                    result_id=f"cres_{uuid.uuid4().hex[:12]}",
                    card_id=row.card_id,
                    workspace_id=row.workspace_id,
                    snapshot_id=snapshot_id,
                    spec_version=row.spec_version,
                    trigger=trigger,
                    result_json=result,
                    evidence_json=evidence,
                    result_hash=result_hash,
                    duration_ms=duration_ms,
                    executed_at=datetime.now(timezone.utc),
                )
                db.add(stored)
                db.flush()
                row.result_id, row.error_text, row.updated_at = stored.result_id, None, stored.executed_at
                newest_first = (
                    select(CardResultRow.result_id)
                    .where(CardResultRow.card_id == row.card_id)
                    .order_by(CardResultRow.executed_at.desc(), CardResultRow.result_id.desc())
                )
                expired = db.scalars(newest_first.offset(MAX_RESULTS_PER_CARD).limit(MAX_RESULTS_PER_CARD)).all()
                db.execute(delete(CardResultRow).where(CardResultRow.result_id.in_(expired)))
                old = db.scalars(
                    newest_first.where(CardResultRow.evidence_json.is_not(None)).offset(MAX_RESULTS_WITH_EVIDENCE).limit(MAX_RESULTS_PER_CARD)
                ).all()
                db.execute(update(CardResultRow).where(CardResultRow.result_id.in_(old)).values(evidence_json=None))
                return _card_result_from_row(stored)

    def record_error(self, card_id: str, message: str) -> None:
        with self._sf() as db:
            with db.begin():
                db.execute(
                    update(DashboardCardRow)
                    .where(DashboardCardRow.card_id == card_id)
                    .values(error_text=message, updated_at=datetime.now(timezone.utc))
                )

    def list_results(self, workspace_id: str, card_id: str, limit: int) -> list[dict[str, Any]]:
        with self._sf() as db:
            rows = db.scalars(
                select(CardResultRow)
                .where(CardResultRow.workspace_id == workspace_id, CardResultRow.card_id == card_id)
                .order_by(CardResultRow.executed_at.desc(), CardResultRow.result_id.desc())
                .limit(limit)
            ).all()
            return [_card_result_from_row(row) for row in rows]

    def get_evidence(self, workspace_id: str, card_id: str, result_id: str) -> list[dict[str, Any]] | None:
        with self._sf() as db:
            row = db.execute(
                select(CardResultRow.evidence_json).where(
                    CardResultRow.workspace_id == workspace_id, CardResultRow.card_id == card_id, CardResultRow.result_id == result_id
                )
            ).first()
            return (row[0] or []) if row is not None else None


MAX_DASHBOARD_VERSIONS = 20
MAX_DASHBOARD_EDITS = 50
_COSTS_AI_CALLS = ("schedule", "next_run_at", "auto_refresh")


class PgDashboardRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    @staticmethod
    def _find(db: Session, workspace_id: str, dashboard_id: str, *, lock: bool = False) -> DashboardRow | None:
        if dashboard_id == DEFAULT_DASHBOARD:
            dashboard_id = ensure_default_dashboard(db, workspace_id)
        row = db.get(DashboardRow, dashboard_id, with_for_update=lock)
        return row if row is not None and row.workspace_id == workspace_id else None

    @staticmethod
    def _pin_ids(db: Session, dashboard_id: str) -> list[str]:
        return list(db.scalars(select(PinRow.pin_id).where(PinRow.dashboard_id == dashboard_id).order_by(PinRow.created_at.desc())))

    @staticmethod
    def _summary(row: DashboardRow, card_count: int) -> dict[str, Any]:
        return {
            "dashboard_id": row.dashboard_id,
            "workspace_id": row.workspace_id,
            "name": row.name,
            "description": row.description,
            "is_default": row.is_default,
            "card_count": card_count,
            "created_at": _aware(row.created_at).isoformat(),
            "updated_at": _aware(row.updated_at).isoformat(),
        }

    def _described(self, db: Session, row: DashboardRow) -> dict[str, Any]:
        pin_ids = self._pin_ids(db, row.dashboard_id)
        layout = keep_cards(cast(Layout, row.layout_json), pin_ids) if row.layout_json else None
        return {**self._summary(row, len(pin_ids)), "layout": layout, "layout_version": row.layout_version}

    def list_dashboards(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._sf() as db:
            with db.begin():
                ensure_default_dashboard(db, workspace_id)
                counted = select(PinRow.dashboard_id, func.count()).where(PinRow.workspace_id == workspace_id).group_by(PinRow.dashboard_id)
                counts = {dashboard_id: int(count) for dashboard_id, count in db.execute(counted)}
                rows = db.scalars(
                    select(DashboardRow)
                    .options(defer(DashboardRow.layout_json))
                    .where(DashboardRow.workspace_id == workspace_id)
                    .order_by(DashboardRow.is_default.desc(), DashboardRow.created_at, DashboardRow.dashboard_id)
                ).all()
                return [self._summary(row, counts.get(row.dashboard_id, 0)) for row in rows]

    def get_dashboard(self, workspace_id: str, dashboard_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = self._find(db, workspace_id, dashboard_id)
                return self._described(db, row) if row is not None else None

    def create_dashboard(
        self,
        workspace_id: str,
        name: str,
        description: str = "",
        pins: Sequence[dict[str, Any]] = (),
        layout: Layout | None = None,
    ) -> dict[str, Any]:
        with self._sf() as db:
            with db.begin():
                ensure_workspace(db, workspace_id)
                row = DashboardRow(
                    dashboard_id=new_dashboard_id(), workspace_id=workspace_id, name=name, description=description, layout_version=1
                )
                row.layout_json = dict(layout) if layout else None
                db.add(row)
                db.flush()
                now = datetime.now(timezone.utc)
                for index, pin in enumerate(pins):
                    made = now - timedelta(milliseconds=index)
                    db.add(PinRow(**pin, workspace_id=workspace_id, dashboard_id=row.dashboard_id, version=1, artifact_json={}, created_at=made))
                db.flush()
                return self._described(db, row)

    def update_dashboard(self, workspace_id: str, dashboard_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = self._find(db, workspace_id, dashboard_id, lock=True)
                if row is None:
                    return None
                if changes.get("is_default"):
                    others = and_(DashboardRow.workspace_id == workspace_id, DashboardRow.is_default, DashboardRow.dashboard_id != row.dashboard_id)
                    db.execute(update(DashboardRow).where(others).values(is_default=False))
                for column, value in changes.items():
                    setattr(row, column, value)
                row.updated_at = datetime.now(timezone.utc)
                db.flush()
                return self._described(db, row)

    def _document(self, db: Session, row: DashboardRow) -> DashboardDocument:
        pins = db.scalars(select(PinRow).where(PinRow.dashboard_id == row.dashboard_id).order_by(PinRow.created_at.desc())).all()
        layout = keep_cards(cast(Layout, row.layout_json), [pin.pin_id for pin in pins]) if row.layout_json else None
        cards: dict[str, CardLook] = {pin.pin_id: {"title": pin.title, "chart": (pin.artifact_json or {}).get("chart") or "auto"} for pin in pins}
        return {"name": row.name, "description": row.description, "layout": layout, "cards": cards}

    @staticmethod
    def _edits(db: Session, dashboard_id: str) -> list[DashboardEditRow]:
        return list(db.scalars(select(DashboardEditRow).where(DashboardEditRow.dashboard_id == dashboard_id).order_by(DashboardEditRow.seq)))

    def _documented(self, db: Session, row: DashboardRow) -> dict[str, Any]:
        edits = self._edits(db, row.dashboard_id)
        done = [edit for edit in edits if not edit.undone]
        undone = [edit for edit in edits if edit.undone]

        def told(edit: DashboardEditRow | None) -> dict[str, Any] | None:
            return {"summary": edit.summary, "source": edit.source, "made_at": _aware(edit.created_at).isoformat()} if edit else None

        return {
            "dashboard_id": row.dashboard_id,
            "version": row.layout_version,
            "document": self._document(db, row),
            "undo": told(done[-1] if done else None),
            "redo": told(undone[0] if undone else None),
        }

    def document(self, workspace_id: str, dashboard_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = self._find(db, workspace_id, dashboard_id)
                return self._documented(db, row) if row is not None else None

    def _write(self, db: Session, row: DashboardRow, before: DashboardDocument, after: DashboardDocument) -> None:
        shown, wanted = set(before["cards"]), set(after["cards"])
        if not set(placed_pins(after["layout"])) <= wanted:
            raise ValidationError("The layout places a card that isn't on this dashboard.", remediation="Place only the cards under cards.")
        if after["name"].casefold() != before["name"].casefold():
            others = db.scalars(select(DashboardRow.name).where(DashboardRow.workspace_id == row.workspace_id, DashboardRow.dashboard_id != row.dashboard_id))
            if any(name.casefold() == after["name"].casefold() for name in others):
                raise ValidationError(f"There is already a dashboard called “{after['name']}”.", remediation="Choose another name.")
        returning = wanted - shown
        if returning:
            was_here = {pin_id for version in db.scalars(select(DashboardVersionRow).where(DashboardVersionRow.dashboard_id == row.dashboard_id)) for pin_id in version.pin_ids}
            on_show = {(pin.run_id, pin.part) for pin in db.scalars(select(PinRow).where(PinRow.pin_id.in_(shown & wanted)))}
            back = {pin.pin_id: pin for pin in db.scalars(select(PinRow).where(PinRow.pin_id.in_(returning), PinRow.workspace_id == row.workspace_id, PinRow.dashboard_id.is_(None)))}
            for pin_id in sorted(returning):
                pin = back.get(pin_id)
                if pin is None or pin_id not in was_here or (pin.run_id, pin.part) in on_show:
                    raise ValidationError(f"Card {pin_id} wasn't taken off this dashboard, so it can't come back.", remediation="Add cards by pinning answers.")
        rearranged = before["layout"] != after["layout"] or shown != wanted
        if rearranged:
            self._keep_version(db, row)
        db.execute(update(PinRow).where(PinRow.dashboard_id == row.dashboard_id, PinRow.pin_id.in_(shown - wanted)).values(dashboard_id=None))
        for pin in db.scalars(select(PinRow).where(PinRow.pin_id.in_(wanted), PinRow.workspace_id == row.workspace_id)):
            look = after["cards"][pin.pin_id]
            state = {key: value for key, value in (pin.artifact_json or {}).items() if key != "chart"}
            pin.title, pin.dashboard_id = look["title"], row.dashboard_id
            pin.artifact_json = {**state, "chart": look["chart"]} if look["chart"] != "auto" else state
        row.name, row.description = after["name"], after["description"]
        db.flush()
        if rearranged:
            self._set_layout(db, row, after["layout"])
        else:
            row.layout_version += 1
            row.updated_at = datetime.now(timezone.utc)
            db.flush()

    def _record(self, db: Session, row: DashboardRow, before: DashboardDocument, after: DashboardDocument, summary: str, source: EditSource) -> None:
        forward = diff(before, after)
        if not forward:
            return
        db.execute(delete(DashboardEditRow).where(DashboardEditRow.dashboard_id == row.dashboard_id, DashboardEditRow.undone.is_(True)))
        seq = (db.scalar(select(func.max(DashboardEditRow.seq)).where(DashboardEditRow.dashboard_id == row.dashboard_id)) or 0) + 1
        db.add(
            DashboardEditRow(
                dashboard_id=row.dashboard_id,
                seq=seq,
                summary=summary[:200],
                source=source,
                forward_json=guarded(forward, before),
                backward_json=guarded(diff(after, before), after),
                undone=False,
                created_at=datetime.now(timezone.utc),
            )
        )
        db.execute(delete(DashboardEditRow).where(DashboardEditRow.dashboard_id == row.dashboard_id, DashboardEditRow.seq <= seq - MAX_DASHBOARD_EDITS))
        db.flush()

    def edit_document(
        self,
        workspace_id: str,
        dashboard_id: str,
        expected_version: int,
        operations: Sequence[Operation],
        summary: str,
        source: EditSource,
        checked: Callable[[Any], DashboardDocument],
    ) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = self._editable(db, workspace_id, dashboard_id, expected_version)
                if row is None:
                    return None
                before = self._document(db, row)
                after = checked(apply_patch(before, operations))
                if after != before:
                    self._write(db, row, before, after)
                    self._record(db, row, before, after, summary, source)
                return self._documented(db, row)

    def step(
        self, workspace_id: str, dashboard_id: str, expected_version: int, *, back: bool, checked: Callable[[Any], DashboardDocument]
    ) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = self._editable(db, workspace_id, dashboard_id, expected_version)
                if row is None:
                    return None
                edits = self._edits(db, row.dashboard_id)
                waiting = [edit for edit in edits if edit.undone != back]
                if not waiting:
                    raise VersionConflictError(f"There is nothing to {'undo' if back else 'redo'} on this dashboard.")
                edit = waiting[-1] if back else waiting[0]
                before = self._document(db, row)
                try:
                    after = checked(apply_patch(before, edit.backward_json if back else edit.forward_json))
                except PatchFailed as exc:
                    raise VersionConflictError(
                        f"“{edit.summary}” can't be {'undone' if back else 'redone'}: the dashboard changed in the same place since.",
                        remediation="Make the change by hand instead.",
                    ) from exc
                self._write(db, row, before, after)
                edit.undone = back
                db.flush()
                return self._documented(db, row)

    def delete_dashboard(self, workspace_id: str, dashboard_id: str) -> bool:
        with self._sf() as db:
            with db.begin():
                row = self._find(db, workspace_id, dashboard_id, lock=True)
                if row is None or row.is_default:
                    return False
                versions = db.scalars(select(DashboardVersionRow).where(DashboardVersionRow.dashboard_id == row.dashboard_id)).all()
                taken_off = and_(PinRow.dashboard_id.is_(None), PinRow.pin_id.in_({pin_id for v in versions for pin_id in v.pin_ids}))
                _delete_pins(db, and_(PinRow.workspace_id == workspace_id, or_(PinRow.dashboard_id == row.dashboard_id, taken_off)))
                db.execute(delete(DashboardVersionRow).where(DashboardVersionRow.dashboard_id == row.dashboard_id))
                db.execute(delete(DashboardEditRow).where(DashboardEditRow.dashboard_id == row.dashboard_id))
                db.delete(row)
                return True

    def _editable(self, db: Session, workspace_id: str, dashboard_id: str, expected_version: int) -> DashboardRow | None:
        row = self._find(db, workspace_id, dashboard_id, lock=True)
        if row is not None and row.layout_version != expected_version:
            raise VersionConflictError(
                "This dashboard changed in another tab. Reload to see it.", remediation="Reload the dashboard, then make your changes again."
            )
        return row

    def _keep_version(self, db: Session, row: DashboardRow) -> None:
        db.add(
            DashboardVersionRow(
                dashboard_id=row.dashboard_id,
                version=row.layout_version,
                layout_json=row.layout_json,
                pin_ids=self._pin_ids(db, row.dashboard_id),
                saved_at=row.layout_saved_at,
            )
        )

    def _set_layout(self, db: Session, row: DashboardRow, layout: Layout | None) -> dict[str, Any]:
        row.layout_json = dict(keep_cards(layout, self._pin_ids(db, row.dashboard_id))) if layout else None
        row.layout_version += 1
        row.layout_saved_at = row.updated_at = datetime.now(timezone.utc)
        db.flush()
        newest_first = select(DashboardVersionRow).where(DashboardVersionRow.dashboard_id == row.dashboard_id).order_by(DashboardVersionRow.version.desc())
        versions = db.scalars(newest_first).all()
        expired = versions[MAX_DASHBOARD_VERSIONS:]
        if expired:
            kept = {pin_id for version in versions[:MAX_DASHBOARD_VERSIONS] for pin_id in version.pin_ids}
            lost = {pin_id for version in expired for pin_id in version.pin_ids} - kept
            _delete_pins(db, and_(PinRow.workspace_id == row.workspace_id, PinRow.dashboard_id.is_(None), PinRow.pin_id.in_(lost)))
            for version in expired:
                db.delete(version)
        return self._described(db, row)

    def save_layout(
        self, workspace_id: str, dashboard_id: str, expected_version: int, layout: Layout, removed_pin_ids: Sequence[str] = ()
    ) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = self._editable(db, workspace_id, dashboard_id, expected_version)
                if row is None:
                    return None
                before = self._document(db, row)
                self._keep_version(db, row)
                db.execute(
                    update(PinRow).where(PinRow.dashboard_id == row.dashboard_id, PinRow.pin_id.in_(removed_pin_ids)).values(dashboard_id=None)
                )
                saved = self._set_layout(db, row, layout)
                self._record(db, row, before, self._document(db, row), "Arrangement saved", "layout")
                return saved

    def list_versions(self, workspace_id: str, dashboard_id: str) -> list[dict[str, Any]] | None:
        with self._sf() as db:
            with db.begin():
                row = self._find(db, workspace_id, dashboard_id)
                if row is None:
                    return None
                newest_first = select(DashboardVersionRow).where(DashboardVersionRow.dashboard_id == row.dashboard_id).order_by(DashboardVersionRow.version.desc())
                return [
                    {"version": v.version, "saved_at": _aware(v.saved_at).isoformat(), "card_count": len(v.pin_ids)} for v in db.scalars(newest_first)
                ]

    def restore_version(self, workspace_id: str, dashboard_id: str, version: int, expected_version: int) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = self._editable(db, workspace_id, dashboard_id, expected_version)
                earlier = db.get(DashboardVersionRow, (row.dashboard_id, version)) if row is not None else None
                if row is None or earlier is None:
                    return None
                before = self._document(db, row)
                self._keep_version(db, row)
                shown = {(run_id, part) for run_id, part in db.execute(select(PinRow.run_id, PinRow.part).where(PinRow.dashboard_id == row.dashboard_id))}
                taken_off = and_(PinRow.workspace_id == workspace_id, PinRow.dashboard_id.is_(None), PinRow.pin_id.in_(earlier.pin_ids))
                for pin in db.scalars(select(PinRow).where(taken_off)).all():
                    if (pin.run_id, pin.part) not in shown:
                        pin.dashboard_id = row.dashboard_id
                db.flush()
                restored = self._set_layout(db, row, cast(Layout | None, earlier.layout_json))
                self._record(db, row, before, self._document(db, row), f"Arrangement of version {version} restored", "restore")
                return restored

    def marks(self, workspace_id: str, dashboard_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = self._find(db, workspace_id, dashboard_id)
                if row is None:
                    return None
                latest_run = RunRow.run_id == PinRow.artifact_json["latest_run_id"].as_string()
                shown = db.execute(
                    select(
                        PinRow.pin_id,
                        PinRow.title,
                        PinRow.artifact_json,
                        DashboardCardRow.run_id,
                        DashboardCardRow.spec_version,
                        DashboardCardRow.result_id,
                        DashboardCardRow.error_text,
                        RunRow.status,
                    )
                    .outerjoin(DashboardCardRow, DashboardCardRow.pin_id == PinRow.pin_id)
                    .outerjoin(RunRow, latest_run)
                    .where(PinRow.dashboard_id == row.dashboard_id)
                ).all()
                return {
                    "layout_version": row.layout_version,
                    "dashboard": json.dumps([row.name, row.description, row.is_default, _aware(row.updated_at).isoformat()]),
                    "pins": {pin_id: json.dumps(marks, sort_keys=True, default=str) for pin_id, *marks in shown},
                }

    def duplicate_dashboard(self, workspace_id: str, dashboard_id: str, name: str) -> dict[str, Any] | None:
        """A copy with its own cards, showing the same figures. Re-runs that would ask the AI aren't scheduled twice."""
        with self._sf() as db:
            with db.begin():
                source = self._find(db, workspace_id, dashboard_id)
                if source is None:
                    return None
                copy = DashboardRow(
                    dashboard_id=new_dashboard_id(), workspace_id=workspace_id, name=name, description=source.description, layout_version=1
                )
                db.add(copy)
                db.flush()
                new_ids: dict[str, str] = {}
                pins = db.scalars(select(PinRow).where(PinRow.dashboard_id == source.dashboard_id)).all()
                cards = {c.pin_id: c for c in db.scalars(select(DashboardCardRow).where(DashboardCardRow.pin_id.in_([p.pin_id for p in pins])))}
                for pin in pins:
                    card = cards.get(pin.pin_id)
                    free = card is not None and card.spec_json is not None
                    state = {key: value for key, value in (pin.artifact_json or {}).items() if free or key not in _COSTS_AI_CALLS}
                    new_ids[pin.pin_id] = pin_id = f"pin_{uuid.uuid4().hex[:10]}"
                    db.add(_copied(pin, pin_id=pin_id, dashboard_id=copy.dashboard_id, artifact_json=state))
                    db.flush()
                    if card is not None:
                        card_id = f"card_{uuid.uuid4().hex[:10]}"
                        result = db.get(CardResultRow, card.result_id) if card.result_id else None
                        result_id = f"cres_{uuid.uuid4().hex[:12]}" if result is not None else None
                        db.add(_copied(card, card_id=card_id, pin_id=pin_id, result_id=result_id))
                        db.flush()
                        if result is not None:
                            db.add(_copied(result, result_id=result_id, card_id=card_id))
                copy.layout_json = dict(rename_pins(keep_cards(cast(Layout, source.layout_json), new_ids), new_ids)) if source.layout_json else None
                db.flush()
                return self._described(db, copy)


def _copied(row: Base, **changes: Any) -> Any:
    values = {column.key: getattr(row, column.key) for column in inspect(type(row)).column_attrs}
    return type(row)(**{**values, **changes})


class PgWorkspaceQuota:
    def __init__(self, session_factory: sessionmaker[Session], limits: DataLimits = DEFAULT_DATA_LIMITS) -> None:
        self._sf = session_factory
        self._limit = limits.max_workspace_retained_raw_bytes

    def reserve_workspace_bytes(self, workspace_id: str, byte_count: int) -> None:
        if byte_count < 0:
            raise ValueError("byte_count must be non-negative")
        for _ in range(2):
            with self._sf() as db:
                with db.begin():
                    reserved = db.execute(
                        update(WorkspaceRow)
                        .where(
                            WorkspaceRow.workspace_id == workspace_id,
                            WorkspaceRow.retained_raw_bytes + byte_count <= self._limit,
                        )
                        .values(retained_raw_bytes=WorkspaceRow.retained_raw_bytes + byte_count)
                        .returning(WorkspaceRow.retained_raw_bytes)
                    ).scalar_one_or_none()
                    exists = reserved is not None or db.get(WorkspaceRow, workspace_id) is not None
            if reserved is not None:
                return
            if exists:
                break
            try:
                with self._sf() as db:
                    with db.begin():
                        ensure_workspace(db, workspace_id)
            except IntegrityError:
                pass
        raise LimitExceededError(
            f"Workspace raw data retention limit exceeded ({self._limit} bytes)",
            remediation="Remove unused datasets or snapshots before uploading more data.",
        )

    def release_workspace_bytes(self, workspace_id: str, byte_count: int) -> None:
        amount = max(0, byte_count)
        with self._sf() as db:
            with db.begin():
                db.execute(
                    update(WorkspaceRow)
                    .where(WorkspaceRow.workspace_id == workspace_id)
                    .values(
                        retained_raw_bytes=case(
                            (WorkspaceRow.retained_raw_bytes > amount, WorkspaceRow.retained_raw_bytes - amount),
                            else_=0,
                        )
                    )
                )



def _reservation_from_row(row: BudgetReservationRow) -> BudgetReservation:
    return BudgetReservation(
        reservation_id=row.reservation_id,
        run_id=row.run_id,
        operation_id=row.operation_id,
        attempt_id=row.attempt_id,
        reserved_tokens=row.reserved_tokens,
        reserved_cost_usd=row.reserved_cost_usd,
        cost_is_unknown=row.cost_is_unknown,
        settled=bool(row.settled),
        actual_tokens=row.actual_tokens,
        actual_cost_usd=row.actual_cost_usd,
        provider_id=row.provider_id or "",
        model_id=row.model_id or "",
        role=row.role or "",
        latency_ms=row.latency_ms,
        prompt_id=row.prompt_id or "",
        prompt_version=row.prompt_version or "",
        cached_input_tokens=row.cached_input_tokens,
    )


def _run_limits(mode: str, orchestration: dict[str, Any] | None) -> RunBudgetLimits:
    return limits_for(mode, clarified=bool((orchestration or {}).get("clarification_revision")))


class PgBudgetLedger:
    def __init__(self, session_factory: sessionmaker[Session], max_attempts_default: int = 24) -> None:
        self._sf = session_factory
        self._max_attempts_default = max_attempts_default

    def configure_run(
        self,
        run_id: str,
        *,
        max_attempts: int,
        max_tokens: int = 500_000,
        max_cost_usd: Decimal | None = None,
        finalization_reserve_tokens: int = 0,
    ) -> None:
        # Mode limits are read from the durable run row in reserve(); per-call cost ceilings
        # are passed through RoutingService and enforced transactionally there.
        del run_id, max_attempts, max_tokens, max_cost_usd, finalization_reserve_tokens

    def reserve(
        self,
        run_id: str,
        operation_id: str,
        attempt_id: str,
        estimated_tokens: int,
        estimated_cost_usd: Decimal | None,
        cost_is_unknown: bool,
        hard_cost_ceiling_usd: Decimal | None,
        *,
        provider_id: str = "",
        model_id: str = "",
        role: str = "",
        prompt_id: str = "",
        prompt_version: str = "",
    ) -> BudgetReservation:
        with self._sf() as db:
            with db.begin():
                run_row = db.get(RunRow, run_id, with_for_update=True)
                if not run_row:
                    raise NotFoundError(f"Run {run_id} not found")

                existing = db.scalars(
                    select(BudgetReservationRow).where(BudgetReservationRow.run_id == run_id)
                ).all()
                limits = _run_limits(run_row.mode, run_row.orchestration_json)
                cur_cost = sum(
                    (
                        r.actual_cost_usd if r.actual_cost_usd is not None else (r.reserved_cost_usd or Decimal("0"))
                        for r in existing
                    ),
                    Decimal("0"),
                )
                cur_tokens = sum(
                    (r.actual_tokens if r.actual_tokens is not None else r.reserved_tokens) for r in existing
                )
                ensure_within_budget(
                    model_calls=len(existing) + 1,
                    max_model_calls=min(limits.total_model_attempts, self._max_attempts_default),
                    tokens=cur_tokens + estimated_tokens,
                    max_tokens=limits.total_tokens
                    - (0 if role == AgentRole.ANSWER_COMPOSER.value else limits.finalization_reserve_tokens),
                    cost_usd=cur_cost + (estimated_cost_usd or Decimal("0")),
                    ceiling_usd=hard_cost_ceiling_usd,
                    cost_is_unknown=cost_is_unknown,
                )

                res_id = f"res_{uuid.uuid4().hex[:12]}"
                row = BudgetReservationRow(
                    reservation_id=res_id,
                    run_id=run_id,
                    operation_id=operation_id,
                    attempt_id=attempt_id,
                    reserved_tokens=estimated_tokens,
                    reserved_cost_usd=estimated_cost_usd,
                    cost_is_unknown=cost_is_unknown,
                    settled=False,
                    provider_id=provider_id or None,
                    model_id=model_id or None,
                    role=role or None,
                    prompt_id=prompt_id or None,
                    prompt_version=prompt_version or None,
                )
                db.add(row)
                return _reservation_from_row(row)

    def settle(
        self,
        reservation_id: str,
        actual_tokens: int,
        actual_cost_usd: Decimal | None,
        *,
        latency_ms: int | None = None,
        cached_input_tokens: int | None = None,
    ) -> BudgetReservation:
        with self._sf() as db:
            with db.begin():
                row = db.get(BudgetReservationRow, reservation_id, with_for_update=True)
                if not row:
                    raise NotFoundError(f"Reservation {reservation_id} not found")
                if not row.settled and row.unresolved_reason is None:
                    row.settled = True
                    row.actual_tokens = actual_tokens
                    row.actual_cost_usd = actual_cost_usd
                    row.latency_ms = latency_ms
                    row.cached_input_tokens = cached_input_tokens
                return _reservation_from_row(row)

    def list_run_attempts(self, run_id: str) -> list[BudgetReservation]:
        with self._sf() as db:
            rows = db.scalars(
                select(BudgetReservationRow).where(BudgetReservationRow.run_id == run_id).order_by(BudgetReservationRow.reservation_id)
            ).all()
            return [_reservation_from_row(row) for row in rows]

    def release_unresolved(self, reservation_id: str, reason: str) -> None:
        with self._sf() as db:
            with db.begin():
                row = db.get(BudgetReservationRow, reservation_id, with_for_update=True)
                if row and not row.settled:
                    row.unresolved_reason = reason[:PUBLIC_ERROR_CHARS]
                    row.actual_tokens = 0
                    row.actual_cost_usd = Decimal("0")

    def get_runs_totals(self, run_ids: list[str]) -> dict[str, dict[str, object]]:
        with self._sf() as db:
            rows = db.execute(
                select(
                    BudgetReservationRow.run_id,
                    func.count(),
                    func.sum(func.coalesce(BudgetReservationRow.actual_tokens, BudgetReservationRow.reserved_tokens)),
                    func.sum(func.coalesce(BudgetReservationRow.actual_cost_usd, BudgetReservationRow.reserved_cost_usd, 0)),
                    func.max(case((BudgetReservationRow.settled.is_(False), 1), else_=0)),
                )
                .where(BudgetReservationRow.run_id.in_(run_ids))
                .group_by(BudgetReservationRow.run_id)
            ).all()
        found = {
            run_id: {
                "run_id": run_id,
                "used_attempts": int(count),
                "total_tokens": int(tokens or 0),
                "total_cost_usd": str(cost or Decimal("0")),
                "incomplete": bool(incomplete),
            }
            for run_id, count, tokens, cost, incomplete in rows
        }
        return {
            run_id: found.get(run_id)
            or {"run_id": run_id, "used_attempts": 0, "total_tokens": 0, "total_cost_usd": "0", "incomplete": False}
            for run_id in run_ids
        }

    @staticmethod
    def _in_window(stmt: Any, workspace_id: str, since: datetime | None) -> Any:
        """Restrict a budget query to one workspace's runs in a time window, by joining instead of listing run ids."""
        stmt = stmt.join(RunRow, RunRow.run_id == BudgetReservationRow.run_id).where(RunRow.workspace_id == workspace_id)
        return stmt.where(RunRow.created_at >= since) if since is not None else stmt

    def usage_totals(self, workspace_id: str, since: datetime | None = None) -> dict[str, dict[str, object]]:
        """Per-run attempts, tokens and cost for every run in the window, totalled by the database."""
        stmt = self._in_window(
            select(
                BudgetReservationRow.run_id,
                func.count(),
                func.sum(func.coalesce(BudgetReservationRow.actual_tokens, BudgetReservationRow.reserved_tokens)),
                func.sum(func.coalesce(BudgetReservationRow.actual_cost_usd, BudgetReservationRow.reserved_cost_usd, 0)),
                func.max(case((BudgetReservationRow.settled.is_(False), 1), else_=0)),
            ),
            workspace_id,
            since,
        ).group_by(BudgetReservationRow.run_id)
        with self._sf() as db:
            rows = db.execute(stmt).all()
        return {
            run_id: {
                "run_id": run_id,
                "used_attempts": int(count),
                "total_tokens": int(tokens or 0),
                "total_cost_usd": str(cost or Decimal("0")),
                "incomplete": bool(incomplete),
            }
            for run_id, count, tokens, cost, incomplete in rows
        }

    def usage_by_model(self, workspace_id: str, since: datetime | None = None) -> list[dict[str, object]]:
        """Calls, tokens, cost and latency per model for the window, grouped by the database."""
        provider = func.coalesce(BudgetReservationRow.provider_id, "unknown")
        model = func.coalesce(BudgetReservationRow.model_id, "unknown")
        stmt = self._in_window(
            select(
                provider,
                model,
                func.count(),
                func.sum(case((BudgetReservationRow.settled.is_(False), 1), else_=0)),
                func.sum(func.coalesce(BudgetReservationRow.actual_tokens, BudgetReservationRow.reserved_tokens, 0)),
                func.sum(func.coalesce(BudgetReservationRow.actual_cost_usd, BudgetReservationRow.reserved_cost_usd, 0)),
                func.max(case((BudgetReservationRow.cost_is_unknown.is_(True), 1), else_=0)),
                func.avg(BudgetReservationRow.latency_ms),
            ),
            workspace_id,
            since,
        ).group_by(provider, model)
        with self._sf() as db:
            rows = db.execute(stmt).all()
        usage = [
            {
                "provider_id": str(p),
                "model_id": str(m),
                "calls": int(calls),
                "unsettled_calls": int(unsettled or 0),
                "total_tokens": int(tokens or 0),
                "total_cost_usd": str(Decimal(str(cost or 0))),
                "cost_unknown": bool(unknown),
                "avg_latency_ms": round(float(latency)) if latency is not None else None,
            }
            for p, m, calls, unsettled, tokens, cost, unknown, latency in rows
        ]
        return sorted(usage, key=lambda item: (-Decimal(str(item["total_cost_usd"])), -int(str(item["total_tokens"]))))

    def get_model_usage(self, run_ids: list[str]) -> list[dict[str, object]]:
        with self._sf() as db:
            rows = db.execute(
                select(
                    BudgetReservationRow.provider_id,
                    BudgetReservationRow.model_id,
                    func.coalesce(BudgetReservationRow.actual_tokens, BudgetReservationRow.reserved_tokens),
                    func.coalesce(BudgetReservationRow.actual_cost_usd, BudgetReservationRow.reserved_cost_usd),
                    BudgetReservationRow.cost_is_unknown,
                    BudgetReservationRow.settled,
                    BudgetReservationRow.latency_ms,
                ).where(BudgetReservationRow.run_id.in_(run_ids))
            ).all()
        return summarize_model_usage(
            (p or "", m or "", int(t or 0), c, bool(u), bool(s), lat) for p, m, t, c, u, s, lat in rows
        )

    def get_run_totals(self, run_id: str) -> dict[str, object]:
        with self._sf() as db:
            rows = db.scalars(
                select(BudgetReservationRow).where(BudgetReservationRow.run_id == run_id)
            ).all()
        tokens = sum(
            row.actual_tokens if row.actual_tokens is not None else row.reserved_tokens
            for row in rows
        )
        cost = sum(
            (
                row.actual_cost_usd
                if row.actual_cost_usd is not None
                else row.reserved_cost_usd or Decimal("0")
            )
            for row in rows
        )
        return {
            "run_id": run_id,
            "used_attempts": len(rows),
            "total_tokens": tokens,
            "total_cost_usd": str(cost),
            "incomplete": any(not row.settled for row in rows),
        }

    def token_limit(self, run_id: str) -> int:
        with self._sf() as db:
            row = db.execute(select(RunRow.mode, RunRow.orchestration_json).where(RunRow.run_id == run_id)).first()
        limits = _run_limits(row.mode, row.orchestration_json) if row else DEEP_BUDGET_LIMITS
        return int(limits.total_tokens - limits.finalization_reserve_tokens)


class PgToolExecutionLedger:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def record(self, execution: ToolExecution) -> None:
        with self._sf() as db:
            with db.begin():
                db.add(ToolExecutionRow(**asdict(execution)))

    def usage_by_tool(self, workspace_id: str, since: datetime | None = None) -> list[dict[str, Any]]:
        """Per-tool call counts and timings for the window, grouped by the database."""
        row = ToolExecutionRow
        stmt = (
            select(
                row.tool,
                func.count(),
                func.sum(case((row.status.in_(("failed", "denied")), 1), else_=0)),
                func.sum(case((row.error_code == "INVALID_ARGUMENT", 1), else_=0)),
                func.sum(case((row.error_code == "DUPLICATE_FAILED_CALL", 1), else_=0)),
                func.sum(case((row.error_code == "TIMEOUT", 1), else_=0)),
                func.sum(case((row.cache_hit.is_(True), 1), else_=0)),
                func.avg(row.duration_ms),
                func.count(func.distinct(row.run_id + ":" + row.task_id)),
            )
            .join(RunRow, RunRow.run_id == row.run_id)
            .where(RunRow.workspace_id == workspace_id)
            .group_by(row.tool)
            .order_by(row.tool)
        )
        if since is not None:
            stmt = stmt.where(RunRow.created_at >= since)
        with self._sf() as db:
            rows = db.execute(stmt).all()
        return [
            {
                "tool": tool,
                "calls": int(calls),
                "failed_calls": int(failed or 0),
                "invalid_calls": int(invalid or 0),
                "duplicate_calls": int(duplicate or 0),
                "timeouts": int(timeouts or 0),
                "cache_hits": int(cache_hits or 0),
                "avg_duration_ms": round(float(duration or 0)),
                "calls_per_task": round(int(calls) / max(1, int(tasks)), 2),
            }
            for tool, calls, failed, invalid, duplicate, timeouts, cache_hits, duration, tasks in rows
        ]

    def list_for_runs(self, run_ids: list[str]) -> list[ToolExecution]:
        if not run_ids:
            return []
        with self._sf() as db:
            rows = db.scalars(
                select(ToolExecutionRow)
                .where(ToolExecutionRow.run_id.in_(run_ids))
                .order_by(ToolExecutionRow.created_at, ToolExecutionRow.execution_id)
            ).all()
        return [
            ToolExecution(
                execution_id=r.execution_id,
                run_id=r.run_id,
                task_id=r.task_id,
                tool=r.tool,
                tool_version=r.tool_version,
                args_fingerprint=r.args_fingerprint,
                status=r.status,
                error_code=r.error_code,
                duration_ms=r.duration_ms,
                evidence_id=r.evidence_id,
                created_at=r.created_at,
                cache_hit=r.cache_hit,
            )
            for r in rows
        ]


class PgWorkspaceSettings:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def get_business_timezone(self, workspace_id: str) -> str:
        with self._sf() as db:
            value = db.scalar(select(WorkspaceRow.business_timezone).where(WorkspaceRow.workspace_id == workspace_id))
        return value or DEFAULT_BUSINESS_TIMEZONE

    def set_business_timezone(self, workspace_id: str, timezone_name: str) -> str:
        name = normalize_timezone(timezone_name)
        with self._sf() as db:
            with db.begin():
                ensure_workspace(db, workspace_id).business_timezone = name
        return name


ARTIFACT_STORE_INSTALLATION = "artifact_store"


class PgArtifactRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def record_export(
        self, *, artifact_id: str, workspace_id: str, run_id: str | None, fmt: str, byte_size: int, sha256: str, expires_at: datetime
    ) -> None:
        with self._sf() as db:
            with db.begin():
                db.add(
                    ExportArtifactRow(
                        artifact_id=artifact_id,
                        workspace_id=workspace_id,
                        run_id=run_id,
                        format=fmt,
                        byte_size=byte_size,
                        sha256=sha256,
                        expires_at=expires_at,
                    )
                )

    def get_export(self, artifact_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            row = db.get(ExportArtifactRow, artifact_id)
            if row is None:
                return None
            return {
                "artifact_id": row.artifact_id,
                "workspace_id": row.workspace_id,
                "run_id": row.run_id,
                "format": row.format,
                "byte_size": row.byte_size,
                "sha256": row.sha256,
                "created_at": row.created_at,
                "expires_at": row.expires_at,
            }

    def expired_exports(self, now: datetime) -> list[str]:
        with self._sf() as db:
            return list(db.scalars(select(ExportArtifactRow.artifact_id).where(ExportArtifactRow.expires_at <= now)).all())

    def delete_exports(self, artifact_ids: list[str]) -> None:
        if not artifact_ids:
            return
        with self._sf() as db:
            with db.begin():
                db.execute(delete(ExportArtifactRow).where(ExportArtifactRow.artifact_id.in_(artifact_ids)))

    def referenced_artifact_ids(self) -> set[str]:
        with self._sf() as db:
            exports = set(db.scalars(select(ExportArtifactRow.artifact_id)).all())
            manifests = db.scalars(select(SnapshotManifestRow.manifest_json)).all()
        tables = {str(a) for m in manifests for a in ((m or {}).get("table_artifacts") or {}).values()}
        return exports | tables

    def installation_id(self) -> str | None:
        with self._sf() as db:
            row = db.get(InstallationRow, ARTIFACT_STORE_INSTALLATION)
            return row.value if row is not None else None

    def claim_installation(self, installation_id: str) -> str:
        try:
            with self._sf() as db:
                with db.begin():
                    db.add(InstallationRow(name=ARTIFACT_STORE_INSTALLATION, value=installation_id))
        except IntegrityError:
            pass
        return self.installation_id() or installation_id


class PgOpsSwitches:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def list_all(self) -> list[dict[str, Any]]:
        with self._sf() as db:
            rows = db.scalars(select(OpsSwitchRow).order_by(OpsSwitchRow.switch_id)).all()
            return [{"switch_id": r.switch_id, "paused": r.paused, "reason": r.reason, "changed_at": r.changed_at.isoformat()} for r in rows]

    def set(self, switch_id: str, paused: bool, reason: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with self._sf() as db:
            with db.begin():
                row = db.get(OpsSwitchRow, switch_id, with_for_update=True)
                if row is None:
                    row = OpsSwitchRow(switch_id=switch_id, paused=paused, reason=reason, changed_at=now)
                    db.add(row)
                else:
                    row.paused, row.reason, row.changed_at = paused, reason, now
                db.add(OpsSwitchChangeRow(switch_id=switch_id, paused=paused, reason=reason, changed_at=now))
        return {"switch_id": switch_id, "paused": paused, "reason": reason, "changed_at": now.isoformat()}

    def history(self, limit: int) -> list[dict[str, Any]]:
        with self._sf() as db:
            rows = db.scalars(select(OpsSwitchChangeRow).order_by(OpsSwitchChangeRow.change_id.desc()).limit(limit)).all()
            return [{"switch_id": r.switch_id, "paused": r.paused, "reason": r.reason, "changed_at": r.changed_at.isoformat()} for r in rows]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class PgOpsMetrics:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def ping(self) -> None:
        with self._sf() as db:
            db.execute(text("SELECT 1"))

    def snapshot(self, *, now: datetime, latency_window_seconds: int, stuck_after_seconds: int) -> dict[str, Any]:
        since = now - timedelta(seconds=latency_window_seconds)
        with self._sf() as db:
            by_status = db.execute(select(RunRow.status, RunRow.mode, RunRow.outcome, func.count()).group_by(RunRow.status, RunRow.mode, RunRow.outcome)).all()
            oldest_queued = db.scalar(select(func.min(RunRow.created_at)).where(RunRow.status == RunStatus.QUEUED.value))
            finished = db.execute(
                select(RunRow.mode, RunRow.outcome, RunRow.created_at, RunEventRow.occurred_at)
                .join(RunEventRow, RunEventRow.run_id == RunRow.run_id)
                .where(RunEventRow.type == EventType.RUN_FINISHED.value, RunEventRow.occurred_at >= since)
            ).all()
            running = db.execute(
                select(RunRow.created_at, func.max(RunEventRow.occurred_at))
                .outerjoin(RunEventRow, RunEventRow.run_id == RunRow.run_id)
                .where(RunRow.status == RunStatus.RUNNING.value)
                .group_by(RunRow.run_id, RunRow.created_at)
            ).all()
            calls = db.execute(
                select(
                    BudgetReservationRow.provider_id,
                    case((BudgetReservationRow.unresolved_reason.is_(None), "ok"), else_="error"),
                    func.count(),
                ).group_by(BudgetReservationRow.provider_id, BudgetReservationRow.unresolved_reason.is_(None))
            ).all()
            outbox = db.scalar(select(func.count()).select_from(OutboxJobRow))
        durations: dict[str, list[float]] = {}
        for mode, _outcome, created_at, finished_at in finished:
            durations.setdefault(mode, []).append(max(0.0, (_aware(finished_at) - _aware(created_at)).total_seconds()))
        return {
            "runs": [{"status": st, "mode": m, "outcome": o or "none", "count": int(n)} for st, m, o, n in by_status],
            "recent_finished": [{"mode": m, "outcome": o or "none"} for m, o, _c, _f in finished],
            "durations": durations,
            "queue_oldest_age_seconds": max(0.0, (now - _aware(oldest_queued)).total_seconds()) if oldest_queued else 0.0,
            "stuck_runs": sum(1 for created_at, last_at in running if (now - _aware(last_at or created_at)).total_seconds() > stuck_after_seconds),
            "model_calls": [{"provider": p or "unknown", "result": r, "count": int(n)} for p, r, n in calls],
            "outbox_pending": int(outbox or 0),
        }


def _task_from_row(row: RunTaskRow) -> TaskRecord:
    return TaskRecord(
        run_id=row.run_id,
        task_id=row.task_id,
        plan_revision=row.plan_revision,
        kind=row.kind,
        objective=row.objective,
        acceptance_criteria=tuple(row.acceptance_criteria or ()),
        dependencies=tuple(row.dependencies or ()),
        status=row.status,
        attempt=row.attempt,
        input_fingerprint=row.input_fingerprint,
        version=row.version,
        evidence_ids=tuple(row.evidence_ids or ()),
        result=dict(row.result_json) if row.result_json else None,
        error=row.error,
        budget=TaskBudget(row.budget_tokens, row.budget_tool_calls)
        if row.budget_tokens is not None and row.budget_tool_calls is not None
        else None,
        updated_at=row.updated_at,
    )


class PgTaskRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def list_for_run(self, run_id: str) -> list[TaskRecord]:
        with self._sf() as db:
            rows = db.scalars(
                select(RunTaskRow).where(RunTaskRow.run_id == run_id).order_by(RunTaskRow.plan_revision, RunTaskRow.task_id)
            ).all()
            return [_task_from_row(row) for row in rows]

    def add_tasks(self, records: list[TaskRecord]) -> None:
        if not records:
            return
        with self._sf() as db:
            with db.begin():
                existing = set(
                    db.scalars(
                        select(RunTaskRow.task_id).where(
                            RunTaskRow.run_id == records[0].run_id, RunTaskRow.task_id.in_([r.task_id for r in records])
                        )
                    ).all()
                )
                for r in records:
                    if r.task_id in existing:
                        continue
                    db.add(
                        RunTaskRow(
                            run_id=r.run_id,
                            task_id=r.task_id,
                            plan_revision=r.plan_revision,
                            kind=r.kind,
                            objective=r.objective,
                            acceptance_criteria=list(r.acceptance_criteria),
                            dependencies=list(r.dependencies),
                            status=r.status,
                            attempt=r.attempt,
                            input_fingerprint=r.input_fingerprint,
                            version=r.version,
                            evidence_ids=list(r.evidence_ids),
                            result_json=r.result,
                            error=r.error,
                            updated_at=datetime.now(timezone.utc),
                        )
                    )

    def transition(self, run_id: str, task_id: str, *, expected_version: int, status: str, **fields: Any) -> TaskRecord:
        with self._sf() as db:
            with db.begin():
                row = db.get(RunTaskRow, (run_id, task_id), with_for_update=True)
                if row is None:
                    raise NotFoundError(f"Task {task_id} is not recorded for run {run_id}")
                updated = apply_transition(_task_from_row(row), expected_version=expected_version, status=status, **fields)
                row.status = updated.status
                row.version = updated.version
                row.attempt = updated.attempt
                row.input_fingerprint = updated.input_fingerprint
                row.evidence_ids = list(updated.evidence_ids)
                row.result_json = updated.result
                row.error = updated.error[:STORED_TEXT_CHARS] if updated.error else None
                if updated.budget is not None:
                    row.budget_tokens = updated.budget.tokens
                    row.budget_tool_calls = updated.budget.tool_calls
                row.updated_at = updated.updated_at or datetime.now(timezone.utc)
                return updated


class PgRestoreReconciliation:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def dataset_files(self) -> list[tuple[str, dict[str, str], tuple[str, ...]]]:
        with self._sf() as db:
            rows = db.execute(select(SnapshotManifestRow.snapshot_id, SnapshotManifestRow.manifest_json)).all()
        return [
            (
                snapshot_id,
                {str(t): str(a) for t, a in ((manifest or {}).get("table_artifacts") or {}).items()},
                tuple((manifest or {}).get("unavailable_tables") or ()),
            )
            for snapshot_id, manifest in rows
        ]

    def set_unavailable_tables(self, snapshot_id: str, tables: list[str]) -> None:
        with self._sf() as db:
            with db.begin():
                row = db.get(SnapshotManifestRow, snapshot_id, with_for_update=True)
                if row is None:
                    return
                manifest = dict(row.manifest_json or {})
                if tables:
                    manifest["unavailable_tables"] = sorted(tables)
                else:
                    manifest.pop("unavailable_tables", None)
                row.manifest_json = manifest

    def export_ids(self) -> list[str]:
        with self._sf() as db:
            return list(db.scalars(select(ExportArtifactRow.artifact_id)).all())

    def active_runs_without_job(self) -> list[str]:
        with self._sf() as db:
            active = db.scalars(
                select(RunRow.run_id).where(RunRow.status.in_((RunStatus.QUEUED.value, RunStatus.RUNNING.value)))
            ).all()
            queued = {str((job.payload_json or {}).get("run_id")) for job in db.scalars(select(OutboxJobRow)).all()}
        return [run_id for run_id in active if run_id not in queued]

    def enqueue_runs(self, run_ids: list[str]) -> None:
        with self._sf() as db:
            with db.begin():
                for run_id in run_ids:
                    _add_run_job(db, run_id)
