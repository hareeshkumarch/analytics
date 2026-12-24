import json
from typing import Any

from app.adapters.connectors.registry import ConnectorRegistry
from app.adapters.persistence.crypto import CredentialCipher
from app.adapters.persistence.repositories.credentials import PgCredentialRepository
from app.domain.errors import LiveSourceError, SecurityPolicyError
from app.domain.models import ConnectorFamily

CONNECT_AGAIN = "Connect the database again on the Data page, with its login."


class StoredConnections:
    def __init__(self, credentials: PgCredentialRepository, connectors: ConnectorRegistry) -> None:
        self._credentials = credentials
        self._connectors = connectors

    def save(self, workspace_id: str, source_id: str, config: dict[str, Any], credentials: dict[str, str]) -> None:
        sealed = CredentialCipher().encrypt(json.dumps({"config": config, "credentials": credentials}))
        self._credentials.save_credential(workspace_id, source_id, sealed)

    def forget(self, workspace_id: str, source_id: str) -> None:
        self._credentials.delete_credential(workspace_id, source_id)

    def read(self, workspace_id: str, source_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        sealed = self._credentials.encrypted_payload(workspace_id, source_id)
        if sealed is None:
            raise LiveSourceError("The login for this live database is no longer saved.", retryable=False, remediation=CONNECT_AGAIN)
        try:
            saved = json.loads(CredentialCipher().decrypt(sealed))
        except SecurityPolicyError as exc:
            raise LiveSourceError("The saved login for this live database can't be read with the current APP_MASTER_KEY.", retryable=False, remediation=CONNECT_AGAIN) from exc
        return saved["config"], saved["credentials"]

    def open(self, snapshot: dict[str, Any], timeout_seconds: int) -> Any:
        config, credentials = self.read(str(snapshot["workspace_id"]), str(snapshot["source_id"]))
        return self._connectors.get_live(ConnectorFamily(snapshot["source_family"])).connect_live(config, credentials, timeout_seconds)
