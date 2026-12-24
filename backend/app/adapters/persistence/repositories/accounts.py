import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import ensure_workspace
from app.adapters.persistence.orm_models import SessionRow, UserRow, WorkspaceMemberRow
from app.domain.roles import Role

OWNER = Role.OWNER.value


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

    def replace_password(self, email: str, password_hash: str) -> bool:
        with self._sf() as db:
            with db.begin():
                user = db.scalar(select(UserRow).where(UserRow.email == email))
                if user is None:
                    return False
                user.password_hash = password_hash
                db.execute(delete(SessionRow).where(SessionRow.user_id == user.user_id))
                return True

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

    def roles(self, user_id: str) -> dict[str, str]:
        with self._sf() as db:
            rows = db.execute(select(WorkspaceMemberRow.workspace_id, WorkspaceMemberRow.role).where(WorkspaceMemberRow.user_id == user_id))
            return {workspace_id: role for workspace_id, role in rows}

    def role(self, user_id: str, workspace_id: str) -> Role | None:
        with self._sf() as db:
            row = db.get(WorkspaceMemberRow, (workspace_id, user_id))
            return Role(row.role) if row else None

    def members(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._sf() as db:
            rows = db.execute(
                select(UserRow, WorkspaceMemberRow.role, WorkspaceMemberRow.created_at)
                .join(WorkspaceMemberRow, WorkspaceMemberRow.user_id == UserRow.user_id)
                .where(WorkspaceMemberRow.workspace_id == workspace_id)
                .order_by(WorkspaceMemberRow.created_at, UserRow.email)
            ).all()
        return [{"user_id": user.user_id, "email": user.email, "role": role, "added_at": added.isoformat()} for user, role, added in rows]

    def add_member(self, workspace_id: str, email: str, role: Role, password_hash: str | None) -> dict[str, Any] | str:
        with self._sf() as db:
            try:
                with db.begin():
                    user = db.scalar(select(UserRow).where(UserRow.email == email))
                    if user is None:
                        if password_hash is None:
                            return "needs_password"
                        user = UserRow(user_id=f"usr_{uuid.uuid4().hex[:12]}", email=email, password_hash=password_hash)
                        db.add(user)
                    elif password_hash is not None:
                        return "has_account"
                    ensure_workspace(db, workspace_id)
                    db.flush()
                    if db.get(WorkspaceMemberRow, (workspace_id, user.user_id)) is not None:
                        return "already_member"
                    member = WorkspaceMemberRow(workspace_id=workspace_id, user_id=user.user_id, role=role.value)
                    db.add(member)
                    db.flush()
                    return {"user_id": user.user_id, "email": user.email, "role": role.value, "added_at": member.created_at.isoformat()}
            except IntegrityError:
                return "already_member"

    def _keeps_an_owner(self, db: Session, workspace_id: str, user_id: str) -> bool:
        owners = db.scalars(
            select(WorkspaceMemberRow.user_id).where(WorkspaceMemberRow.workspace_id == workspace_id, WorkspaceMemberRow.role == OWNER).with_for_update()
        ).all()
        return any(owner != user_id for owner in owners)

    def change_role(self, workspace_id: str, user_id: str, role: Role) -> str:
        with self._sf() as db:
            with db.begin():
                member = db.get(WorkspaceMemberRow, (workspace_id, user_id), with_for_update=True)
                if member is None:
                    return "not_member"
                if member.role == OWNER and role != Role.OWNER and not self._keeps_an_owner(db, workspace_id, user_id):
                    return "last_owner"
                member.role = role.value
                return "changed"

    def remove_member(self, workspace_id: str, user_id: str) -> str:
        with self._sf() as db:
            with db.begin():
                member = db.get(WorkspaceMemberRow, (workspace_id, user_id), with_for_update=True)
                if member is None:
                    return "not_member"
                if member.role == OWNER and not self._keeps_an_owner(db, workspace_id, user_id):
                    return "last_owner"
                db.delete(member)
                return "removed"
