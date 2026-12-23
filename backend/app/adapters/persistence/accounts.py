import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import ensure_workspace
from app.adapters.persistence.orm_models import SessionRow, UserRow, WorkspaceMemberRow

OWNER = "owner"


def _user(row: UserRow) -> dict[str, Any]:
    return {"user_id": row.user_id, "email": row.email, "created_at": row.created_at.isoformat()}


class PgAccountRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def user_count(self) -> int:
        with self._sf() as db:
            return int(db.scalar(select(func.count()).select_from(UserRow)) or 0)

    def create_first_owner(self, email: str, password_hash: str, workspace_id: str) -> dict[str, Any] | None:
        with self._sf() as db:
            try:
                with db.begin():
                    if db.scalar(select(func.count()).select_from(UserRow)):
                        return None
                    row = UserRow(user_id=f"usr_{uuid.uuid4().hex[:12]}", email=email, password_hash=password_hash)
                    db.add(row)
                    ensure_workspace(db, workspace_id)
                    db.flush()
                    db.add(WorkspaceMemberRow(workspace_id=workspace_id, user_id=row.user_id, role=OWNER))
                    return _user(row)
            except IntegrityError:
                return None

    def credentials(self, email: str) -> tuple[dict[str, Any], str] | None:
        with self._sf() as db:
            row = db.scalar(select(UserRow).where(UserRow.email == email))
            return (_user(row), row.password_hash) if row else None

    def start_session(self, user_id: str, token_hash: str, lifetime: timedelta) -> None:
        now = datetime.now(timezone.utc)
        with self._sf() as db:
            with db.begin():
                db.execute(delete(SessionRow).where(SessionRow.expires_at < now))
                db.add(SessionRow(token_hash=token_hash, user_id=user_id, created_at=now, expires_at=now + lifetime))

    def session_user(self, token_hash: str) -> dict[str, Any] | None:
        with self._sf() as db:
            found = db.execute(
                select(UserRow, SessionRow.expires_at).join(SessionRow, SessionRow.user_id == UserRow.user_id).where(SessionRow.token_hash == token_hash)
            ).first()
        if found is None:
            return None
        row, expires_at = found
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return _user(row) if expires_at > datetime.now(timezone.utc) else None

    def end_session(self, token_hash: str) -> None:
        with self._sf() as db:
            with db.begin():
                db.execute(delete(SessionRow).where(SessionRow.token_hash == token_hash))

    def workspaces(self, user_id: str) -> list[str]:
        with self._sf() as db:
            return list(db.scalars(select(WorkspaceMemberRow.workspace_id).where(WorkspaceMemberRow.user_id == user_id).order_by(WorkspaceMemberRow.workspace_id)))

    def is_member(self, user_id: str, workspace_id: str) -> bool:
        with self._sf() as db:
            return db.get(WorkspaceMemberRow, (workspace_id, user_id)) is not None
