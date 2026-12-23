
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import (
    ensure_workspace,
)
from app.adapters.persistence.orm_models import (
    WorkspaceRow,
)
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE, normalize_timezone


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
