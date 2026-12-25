from datetime import datetime, timezone
import uuid
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import (
    ensure_workspace,
)
from app.adapters.persistence.orm_models import (
    DatasetNoteRow,
    CardResultRow,
    DashboardCardRow,
    PinRow,
    RunRow,
    SemanticVersionRow,
    SnapshotManifestRow,
    SourceRow,
)
from app.domain.errors import (
    NotFoundError,
    ValidationError,
    VersionConflictError,
)


def _definitions(row: SemanticVersionRow) -> dict[str, Any]:
    return {
        **row.definitions_json,
        "semantic_version_id": row.semantic_version_id,
        "snapshot_id": row.snapshot_id,
        "version": row.version,
        "approved": row.approved,
    }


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
                .where(
                    SemanticVersionRow.workspace_id == workspace_id,
                    SemanticVersionRow.snapshot_id.in_([s.snapshot_id for s in snaps]),
                )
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
            return _definitions(sem) if sem else None

    def get_semantic_version(
        self, workspace_id: str, snapshot_id: str, semantic_version_id: str
    ) -> dict[str, Any] | None:
        with self._sf() as db:
            row = db.scalar(
                select(SemanticVersionRow).where(
                    SemanticVersionRow.workspace_id == workspace_id,
                    SemanticVersionRow.snapshot_id == snapshot_id,
                    SemanticVersionRow.semantic_version_id == semantic_version_id,
                )
            )
            if row is None or (row.definitions_json.get("approved") and not row.approved):
                return None
            return _definitions(row)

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
                    return _definitions(approved)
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
                    return _definitions(edited)
        except IntegrityError as exc:
            raise VersionConflictError("Semantic version conflict") from exc
