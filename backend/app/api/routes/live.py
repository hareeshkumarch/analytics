"""Live Postgres queries: enable, inspect, and disable live execution for a snapshot.

A snapshot imported from PostgreSQL is normally queried from its imported
copy (a DuckDB snapshot). Enabling live queries for that snapshot makes
Ask run the same compiled ``QueryIR`` against the live database instead,
so answers reflect current data with no re-import.

Safety, in the same shape as the rest of the backend:

- The connection is validated before anything is stored: ``probe`` must
  succeed, so a typo'd host or a wrong password fails at enable time,
  not in the middle of a run.
- Credentials are Fernet-encrypted (``CredentialCipher`` / ``APP_MASTER_KEY``,
  the same as provider keys) and stored in ``live_sources``; the connection
  config stored alongside them is whitelisted to host / port / database /
  schema / sslmode and holds no secrets.
- Disabling deletes the row, so the encrypted credentials are gone too.
- Execution itself is read-only with a statement timeout (see
  ``PostgresLiveQueryExecutor``), and live runs bypass the result cache:
  the data can change between runs.

Live queries are Postgres-only in v1. Enabling them on a snapshot from
any other family is rejected.
"""

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter
from sqlalchemy.exc import SQLAlchemyError

from app.adapters.connectors.postgres_connector import PostgresConnector
from app.adapters.persistence.crypto import CredentialCipher
from app.api.context import ApiContext
from app.api.schemas import LivePostgresEnableRequest
from app.api.support import _call_connector
from app.application.ports.clock import SystemClock
from app.domain.errors import DomainError, SecurityPolicyError, ValidationError

logger = logging.getLogger(__name__)

LIVE_CONFIG_KEYS = ("host", "port", "database", "schema", "sslmode")
LIVE_CREDENTIAL_KEYS = ("username", "password", "ca_pem")


def _live_config(payload: LivePostgresEnableRequest) -> dict[str, Any]:
    cfg = {k: payload.config.get(k) for k in LIVE_CONFIG_KEYS if payload.config.get(k) is not None}
    host = str(cfg.get("host") or "").strip()
    dbname = str(cfg.get("database") or "").strip()
    if not host or not dbname:
        raise ValidationError(
            "Live Postgres queries need config.host and config.database",
            failed_fields=("config.host", "config.database"),
        )
    cfg["host"] = host
    cfg["database"] = dbname
    cfg["schema"] = str(cfg.get("schema") or "public").strip() or "public"
    try:
        cfg["port"] = int(cfg.get("port") or 5432)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Live Postgres config.port must be a number", failed_fields=("config.port",)) from exc
    if cfg.get("sslmode") is not None:
        cfg["sslmode"] = str(cfg["sslmode"]).strip()
    return cfg


def _live_credentials(payload: LivePostgresEnableRequest) -> dict[str, str]:
    creds = {k: str(v) for k, v in payload.credentials.items() if k in LIVE_CREDENTIAL_KEYS and v}
    if not creds.get("username") or not creds.get("password"):
        raise ValidationError(
            "Live Postgres queries need credentials.username and credentials.password "
            "(a read-only database user)",
            failed_fields=("credentials.username", "credentials.password"),
        )
    return creds


def _status_dict(snapshot_id: str, live: dict[str, Any] | None) -> dict[str, Any]:
    if live is None:
        return {"snapshot_id": snapshot_id, "live": False}
    cfg = live.get("config") or {}
    return {
        "snapshot_id": snapshot_id,
        "live": True,
        "family": live.get("family"),
        "host": cfg.get("host"),
        "port": cfg.get("port"),
        "database": cfg.get("database"),
        "schema": cfg.get("schema"),
        "sslmode": cfg.get("sslmode"),
        "source_id": live.get("source_id"),
    }


def register(ctx: ApiContext) -> APIRouter:
    router = APIRouter()
    app = ctx.app
    _db_unavailable = ctx.db_unavailable
    _get_workspace_snapshot = ctx.get_workspace_snapshot

    @router.post("/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/live", status_code=201)
    async def enable_live(workspace_id: str, snapshot_id: str, payload: LivePostgresEnableRequest) -> dict[str, Any]:
        snapshot = _get_workspace_snapshot(workspace_id, snapshot_id)
        if snapshot.get("source_family") != "postgresql":
            raise ValidationError(
                "Live queries are Postgres-only in v1: this snapshot came from "
                f"{snapshot.get('source_family') or 'an unknown source'}",
                failed_fields=("source_family",),
            )
        config = _live_config(payload)
        credentials = _live_credentials(payload)
        # Validate the connection before storing anything: a bad host or a
        # wrong password must fail here, not inside a run.
        try:
            await _call_connector(PostgresConnector(SystemClock()).probe, config, credentials)
        except DomainError as exc:
            raise ValidationError(
                f"Could not connect to the live PostgreSQL database: {exc}",
                remediation="Check the host, database, and read-only credentials, then try again.",
            ) from exc
        try:
            encrypted = CredentialCipher().encrypt(json.dumps(credentials, sort_keys=True))
        except SecurityPolicyError as exc:
            raise ValidationError(
                "Live queries need APP_MASTER_KEY set so the database credentials can be stored encrypted",
                remediation="Set APP_MASTER_KEY to a valid Fernet key, then try again.",
            ) from exc
        source_id = str(snapshot.get("source_id") or "")
        try:
            live = await asyncio.to_thread(
                app.state.repo_live.enable,
                workspace_id,
                source_id,
                "postgresql",
                config,
                encrypted,
                snapshot_id,
            )
            await asyncio.to_thread(app.state.repo_snapshots.set_live_flag, snapshot_id, True)
        except SQLAlchemyError as exc:
            logger.exception("Failed to save live Postgres source")
            raise _db_unavailable("enable live queries") from exc
        app.state.snapshots[snapshot_id] = {**snapshot, "live_query": True}
        return {**_status_dict(snapshot_id, live), "message": "Live Postgres queries enabled for this snapshot."}

    @router.get("/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/live")
    async def live_status(workspace_id: str, snapshot_id: str) -> dict[str, Any]:
        snapshot = _get_workspace_snapshot(workspace_id, snapshot_id)
        source_id = str(snapshot.get("source_id") or "")
        try:
            live = await asyncio.to_thread(app.state.repo_live.get, workspace_id, source_id)
        except SQLAlchemyError as exc:
            logger.exception("Failed to read live Postgres source")
            raise _db_unavailable("read the live-query status") from exc
        return _status_dict(snapshot_id, live)

    @router.delete("/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/live")
    async def disable_live(workspace_id: str, snapshot_id: str) -> dict[str, Any]:
        snapshot = _get_workspace_snapshot(workspace_id, snapshot_id)
        source_id = str(snapshot.get("source_id") or "")
        try:
            removed = await asyncio.to_thread(app.state.repo_live.disable, workspace_id, source_id)
            await asyncio.to_thread(app.state.repo_snapshots.set_live_flag, snapshot_id, False)
        except SQLAlchemyError as exc:
            logger.exception("Failed to disable live Postgres queries")
            raise _db_unavailable("disable live queries") from exc
        if snapshot_id in app.state.snapshots:
            app.state.snapshots[snapshot_id] = {**snapshot, "live_query": False}
        return {
            "snapshot_id": snapshot_id,
            "live": False,
            "message": "Live Postgres queries disabled; the stored credentials were deleted."
            if removed
            else "Live Postgres queries were not enabled for this snapshot.",
        }

    return router
