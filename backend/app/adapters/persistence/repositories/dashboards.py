from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
import json
import uuid
from typing import Any, cast

from sqlalchemy import and_, delete, func, inspect, or_, select, update
from sqlalchemy.orm import Session, defer, sessionmaker

from app.adapters.persistence.database import (
    aware,
    ensure_default_dashboard,
    ensure_workspace,
    new_dashboard_id,
)
from app.adapters.persistence.orm_models import (
    Base,
    CardResultRow,
    DashboardCardRow,
    DashboardEditRow,
    DashboardRow,
    DashboardVersionRow,
    PinRow,
    RunRow,
)
from app.domain.dashboards import DEFAULT_DASHBOARD, CardLook, DashboardDocument, EditSource, Layout, keep_cards, placed_pins, rename_pins
from app.domain.json_patch import Operation, PatchFailed, apply_patch, diff, guarded
from app.domain.errors import (
    ValidationError,
    VersionConflictError,
)
from app.adapters.persistence.repositories.pins import _delete_pins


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
            "created_at": aware(row.created_at).isoformat(),
            "updated_at": aware(row.updated_at).isoformat(),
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
            return {"summary": edit.summary, "source": edit.source, "made_at": aware(edit.created_at).isoformat()} if edit else None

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
                    {"version": v.version, "saved_at": aware(v.saved_at).isoformat(), "card_count": len(v.pin_ids)} for v in db.scalars(newest_first)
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
                    "dashboard": json.dumps([row.name, row.description, row.is_default, aware(row.updated_at).isoformat()]),
                    "pins": {pin_id: json.dumps(marks, sort_keys=True, default=str) for pin_id, *marks in shown},
                }

    def duplicate_dashboard(self, workspace_id: str, dashboard_id: str, name: str) -> dict[str, Any] | None:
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
