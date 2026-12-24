import uuid
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import (
    ensure_workspace,
)
from app.adapters.persistence.orm_models import (
    CredentialRefRow,
)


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

    def encrypted_payload(self, workspace_id: str, provider: str) -> str | None:
        with self._sf() as db:
            return db.scalars(
                select(CredentialRefRow.encrypted_payload).where(
                    CredentialRefRow.workspace_id == workspace_id,
                    CredentialRefRow.provider_or_source == provider,
                    CredentialRefRow.revoked.is_(False),
                )
            ).first()

    def delete_credential(self, workspace_id: str, provider: str) -> bool:
        with self._sf() as db:
            with db.begin():
                res = db.execute(
                    delete(CredentialRefRow).where(
                        CredentialRefRow.workspace_id == workspace_id, CredentialRefRow.provider_or_source == provider
                    )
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
