from datetime import datetime, timezone
import uuid
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import (
    aware,
)
from app.adapters.persistence.orm_models import (
    CardResultRow,
    DashboardCardRow,
    PinRow,
)


MAX_RESULTS_PER_CARD = 400


MAX_RESULTS_WITH_EVIDENCE = 30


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
        "executed_at": aware(row.executed_at).isoformat(),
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

    def confirm_result(self, card: dict[str, Any], *, snapshot_id: str, as_of: str, result_hash: str, duration_ms: int) -> dict[str, Any] | None:
        with self._sf() as db:
            with db.begin():
                row = db.get(DashboardCardRow, card["card_id"], with_for_update=True)
                shown = db.get(CardResultRow, row.result_id) if row is not None and row.result_id else None
                if row is None or shown is None or row.spec_version != card["spec_version"]:
                    return None
                same = (shown.snapshot_id, shown.spec_version, shown.result_hash, shown.result_json.get("as_of")) == (
                    snapshot_id, row.spec_version, result_hash, as_of
                )
                if not same:
                    return None
                shown.executed_at, shown.duration_ms = datetime.now(timezone.utc), duration_ms
                row.error_text, row.updated_at = None, shown.executed_at
                return _card_result_from_row(shown)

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
