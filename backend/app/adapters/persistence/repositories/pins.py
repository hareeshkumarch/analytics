from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import (
    aware,
    ensure_default_dashboard,
)
from app.adapters.persistence.orm_models import (
    CardResultRow,
    DashboardCardRow,
    PinRow,
)
from app.domain.dashboards import DEFAULT_DASHBOARD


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
        "created_at": aware(p.created_at).isoformat(),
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
        with self._sf() as db:
            rows = db.scalars(select(PinRow).where(PinRow.dashboard_id.is_not(None))).all()
            due = []
            for p in rows:
                state = p.artifact_json or {}
                if state.get("schedule") in ("daily", "weekly") and state.get("next_run_at") and str(state["next_run_at"]) <= now.isoformat():
                    due.append({"pin_id": p.pin_id, "workspace_id": p.workspace_id, "schedule": state["schedule"], "next_run_at": state["next_run_at"]})
            return due

    def claim_due_pin(self, pin_id: str, expected_next_run_at: str, new_next_run_at: str) -> bool:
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


def _delete_pins(db: Session, pins: Any) -> int:
    ids = db.scalars(select(PinRow.pin_id).where(pins)).all()
    cards = db.scalars(select(DashboardCardRow.card_id).where(DashboardCardRow.pin_id.in_(ids))).all()
    db.execute(delete(CardResultRow).where(CardResultRow.card_id.in_(cards)))
    db.execute(delete(DashboardCardRow).where(DashboardCardRow.card_id.in_(cards)))
    db.execute(delete(PinRow).where(PinRow.pin_id.in_(ids)))
    return len(ids)
