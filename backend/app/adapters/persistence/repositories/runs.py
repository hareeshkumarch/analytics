from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import uuid
from typing import Any

from sqlalchemy import and_, delete, func, inspect, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import (
    ensure_conversation,
)
from app.adapters.persistence.orm_models import (
    ExportArtifactRow,
    IdempotencyKeyRow,
    OutboxJobRow,
    PinRow,
    RunEventRow,
    RunEvidenceRow,
    RunRow,
    RunTaskRow,
    SemanticVersionRow,
    SnapshotManifestRow,
    WorkspaceMemberRow,
    ToolExecutionRow,
)
from app.application.services.answer_delivery import verify_answer_cells
from app.domain.errors import (
    IdempotencyKeyTaken,
    SecurityPolicyError,
    VersionConflictError,
)
from app.domain.events import EventType, RunEvent
from app.domain.models import Answer, ExecutionRoute, RunStatus
from app.domain.limits import PREVIEW_CHARS
from app.domain.run_errors import RunError, RunErrorCode
from app.domain.run_slots import RunSlots
from app.adapters.persistence.repositories.pins import _delete_pins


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
OUTBOX_FIRST_RETRY_SECONDS = 5
OUTBOX_LONGEST_RETRY_SECONDS = 300
MAX_OUTBOX_ATTEMPTS = 10


RUN_LEASE_SECONDS = 120


QUEUED_RUN_GRACE_SECONDS = 600


MAX_RUN_REQUEUES = 3


FINISHED_RUN_STATUSES = frozenset(
    {RunStatus.COMPLETED.value, RunStatus.FAILED.value, RunStatus.CANCELLED.value, RunStatus.DELETED.value}
)


UNQUEUED_RUN_ERROR = RunError(
    RunErrorCode.INTERRUPTED, "The app couldn't hand this question to a worker after several tries, so it gave up on it."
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


def _lock_admission(db: Session) -> None:
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('stitch.run.admission'))"))
    elif dialect == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))


def _check_slots(db: Session, workspace_id: str, slots: RunSlots) -> None:
    queued = select(func.count()).select_from(RunRow).where(RunRow.status == RunStatus.QUEUED.value)
    slots.check_queue(db.scalar(queued) or 0)
    if slots.workspace_daily is not None or slots.global_daily is not None:
        workspace, total = db.execute(
            select(func.count().filter(RunRow.workspace_id == workspace_id), func.count())
            .select_from(RunRow)
            .where(RunRow.created_at >= slots.since)
        ).one()
        slots.check_daily(workspace, total)


def _store_answer(row: RunRow, answer: Answer) -> None:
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


def _check_release(db: Session, row: RunRow, answer: Answer) -> SnapshotManifestRow | None:
    state = row.orchestration_json or {}
    actor_id = state.get("actor_id")
    if "actor_id" in state and not db.get(WorkspaceMemberRow, (row.workspace_id, actor_id), with_for_update=True):
        raise SecurityPolicyError("The person who started this run no longer has workspace access.")
    if not (row.snapshot_id or row.semantic_version_id or answer.snapshot_id or answer.semantic_version_id):
        return None
    snapshot = db.get(SnapshotManifestRow, answer.snapshot_id, with_for_update=True)
    version = db.get(SemanticVersionRow, answer.semantic_version_id, with_for_update=True)
    if (
        not snapshot
        or snapshot.workspace_id != row.workspace_id
        or snapshot.snapshot_id != row.snapshot_id
        or snapshot.manifest_json.get("unavailable_tables")
        or not version
        or not version.approved
        or version.workspace_id != row.workspace_id
        or version.snapshot_id != row.snapshot_id
        or version.semantic_version_id != row.semantic_version_id
    ):
        raise VersionConflictError("The saved dataset or approved definition is no longer available.")
    return snapshot


def _check_metric_release(db: Session, row: RunRow, answer: Answer, evidence: dict[str, Any]) -> None:
    snapshot = _check_release(db, row, answer)
    state = row.orchestration_json or {}
    if (
        not snapshot
        or snapshot.source_id != evidence["source_id"]
        or evidence["metric_ids"] != [state["metric"]["metric_id"]]
    ):
        raise VersionConflictError("The saved metric is no longer available for this run.")
    verify_answer_cells(answer, [evidence])


def _verify_saved_cells(db: Session, row: RunRow, answer: Answer) -> None:
    if not answer.figures and not answer.sealed_markdown:
        return
    items = list(db.scalars(
        select(RunEvidenceRow.evidence_json).where(
            RunEvidenceRow.workspace_id == row.workspace_id,
            RunEvidenceRow.run_id == row.run_id,
        )
    ))
    shown = (row.orchestration_json or {}).get("on_screen") or {}
    if shown.get("evidence"):
        items.append(shown["evidence"])
    verify_answer_cells(answer, items)


def _answer_events(db: Session, row: RunRow, answer: Answer, finish: dict[str, Any]) -> tuple[RunEvent, ...]:
    events = []
    if row.status == RunStatus.COMPLETED.value:
        events.append(_append_run_event(db, row, EventType.ANSWER_RESET, {}))
        if answer.summary_markdown:
            events.append(_append_run_event(db, row, EventType.ANSWER_DELTA, {
                "text": answer.summary_markdown, "draft_id": "final_answer",
            }))
    events.append(_append_run_event(db, row, EventType.RUN_FINISHED, finish))
    return tuple(events)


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
        slots: RunSlots | None = None,
    ) -> dict[str, Any]:
        orchestration: dict[str, Any] = {"clarification_revision": 0, **(context or {})}
        if context_turns:
            orchestration["context_turns"] = [
                {"question": str(t.get("question", "")), "answer": str(t.get("answer", ""))} for t in context_turns
            ]
        with self._sf() as db:
            with db.begin():
                if slots is not None:
                    _lock_admission(db)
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
                if slots is not None:
                    _check_slots(db, workspace_id, slots)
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
                    answer_json={"question": question, **({"route": ExecutionRoute.METRIC.value} if "metric" in orchestration else {})},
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
                for model in (RunEventRow, RunEvidenceRow, RunTaskRow, ToolExecutionRow):
                    db.execute(delete(model).where(model.run_id == run_id))
                db.execute(update(ExportArtifactRow).where(ExportArtifactRow.run_id == run_id).values(expires_at=datetime.now(timezone.utc)))
                _delete_pins(db, and_(PinRow.workspace_id == workspace_id, PinRow.run_id == run_id))
                checkpoint_tables = {"checkpoint_writes", "checkpoint_blobs", "checkpoints"} & set(
                    inspect(db.connection()).get_table_names()
                )
                for table in sorted(checkpoint_tables):
                    db.execute(
                        text(f"DELETE FROM {table} WHERE thread_id = :graph OR thread_id LIKE :tasks"),
                        {"graph": f"run:{run_id}", "tasks": f"{run_id}:%"},
                    )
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
                if "metric" in state or state.get("inbox_closed") or len(added) >= limit:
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


    def usage_rows(self, workspace_id: str, since: datetime | None = None) -> list[dict[str, Any]]:
        with self._sf() as db:
            stmt = select(
                RunRow.run_id,
                RunRow.mode,
                RunRow.status,
                RunRow.created_at,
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
                        ((OutboxJobRow.status == "pending") & (OutboxJobRow.claimed_at.is_(None) | (OutboxJobRow.claimed_at <= now)))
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
                elif row.attempts >= MAX_OUTBOX_ATTEMPTS:
                    run = db.get(RunRow, str((row.payload_json or {}).get("run_id")), with_for_update=True)
                    if run is not None and run.status == RunStatus.QUEUED.value:
                        run.status = RunStatus.FAILED.value
                        run.outcome = "failed"
                        run.answer_json = {**(run.answer_json or {}), **UNQUEUED_RUN_ERROR.payload()}
                        _append_run_event(db, run, EventType.RUN_FINISHED, {"status": RunStatus.FAILED.value, **UNQUEUED_RUN_ERROR.payload()})
                    db.delete(row)
                else:
                    wait = min(OUTBOX_LONGEST_RETRY_SECONDS, OUTBOX_FIRST_RETRY_SECONDS * 2 ** max(0, row.attempts - 1))
                    row.status = "pending"
                    row.claimed_at = datetime.now(timezone.utc) + timedelta(seconds=wait)

    def release_metric(self, answer: Answer, evidence: dict[str, Any], fence: int) -> tuple[RunEvent, ...]:
        with self._sf.begin() as db:
            if db.get_bind().dialect.name == "sqlite":
                db.execute(text("BEGIN IMMEDIATE"))
            row = db.get(RunRow, answer.run_id, with_for_update=True)
            if not row or row.status != RunStatus.RUNNING.value or row.owner_generation != fence:
                return ()
            _check_metric_release(db, row, answer, evidence)
            db.add(RunEvidenceRow(
                evidence_record_id=f"evr_{uuid.uuid4().hex}",
                run_id=row.run_id,
                workspace_id=row.workspace_id,
                task_id=answer.route,
                evidence_id=evidence["evidence_id"],
                evidence_json=evidence,
            ))
            _store_answer(row, answer)
            row.status = RunStatus.COMPLETED.value
            row.outcome = answer.outcome
            row.lease_expires_at = None
            return _answer_events(db, row, answer, {
                "status": row.status, "outcome": row.outcome, "route": answer.route, "answer_id": answer.answer_id,
            })

    def save_answer(
        self, answer: Answer, final_status: str = "completed", fence: int | None = None,
        *, finish: dict[str, Any] | None = None, broadcast: Callable[[RunEvent], None] | None = None,
    ) -> bool:
        committed: tuple[RunEvent, ...] = ()
        with self._sf.begin() as db:
            if db.get_bind().dialect.name == "sqlite":
                db.execute(text("BEGIN IMMEDIATE"))
            row = db.get(RunRow, answer.run_id, with_for_update=True)
            if not row or row.status == RunStatus.CANCELLED.value:
                return False
            if fence is not None and row.owner_generation != fence:
                return False
            if finish is not None:
                if row.status != RunStatus.RUNNING.value:
                    return False
                final_status = finish["status"]
                _check_release(db, row, answer)
                _verify_saved_cells(db, row, answer)
            _store_answer(row, answer)
            row.status = final_status
            row.outcome = answer.outcome if final_status == RunStatus.COMPLETED.value else final_status
            row.lease_expires_at = None
            if finish is not None:
                if error := RunError.read(finish):
                    row.answer_json = {**(row.answer_json or {}), **error.payload()}
                committed = _answer_events(db, row, answer, finish)
        if broadcast:
            for event in committed:
                broadcast(event)
        return True
