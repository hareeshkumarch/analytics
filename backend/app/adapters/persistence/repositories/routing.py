from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import (
    ensure_workspace,
)
from app.adapters.persistence.orm_models import (
    RoutingPolicyRow,
)
from app.domain.errors import (
    VersionConflictError,
)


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
            raise VersionConflictError("Routing policy version conflict") from exc
