import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException

from app.adapters.live.describe import DescribedTable, describe_table, differences, fingerprint
from app.adapters.live.session import live_session
from app.api.context import ApiContext
from app.api.dataset_versions import ReservedVersion
from app.api.responses import LiveCheckOut, LiveConnectedOut
from app.api.schemas import ConnectorExtractRequest
from app.api.support import _display_name, _reimport_state
from app.application.services.profiling import propose_metrics_from_schema
from app.bootstrap.container import AppContainer
from app.domain.errors import ValidationError
from app.domain.limits import DEFAULT_DATA_LIMITS
from app.domain.live import is_live
from app.domain.models import ConnectorFamily, ConsistencyLevel
from app.domain.timezone import DEFAULT_BUSINESS_TIMEZONE

LIVE_ARTIFACT = "live"
CAN_WRITE_WARNING = "This login can also change data. Stitch only ever reads, but a read-only login is safer."


def register(ctx: ApiContext) -> APIRouter:
    router = APIRouter()
    app = ctx.app
    versions = ctx.dataset_versions
    connections = ctx.live_connections

    def _describe(family: ConnectorFamily, config: dict[str, Any], credentials: dict[str, str], names: list[str]) -> list[DescribedTable]:
        container: AppContainer = app.state.container
        connector = container.connectors.get_live(family)
        seconds = DEFAULT_DATA_LIMITS.live_read_timeout_seconds
        schema = str(config.get("schema") or "public")
        with live_session(lambda: connector.connect_live(config, credentials, seconds), DEFAULT_BUSINESS_TIMEZONE, DEFAULT_DATA_LIMITS) as session:
            return [describe_table(session, schema, name, DEFAULT_DATA_LIMITS) for name in names]

    def _snapshot(
        workspace_id: str, source: ReservedVersion, family: ConnectorFamily, tables: list[DescribedTable], kept: dict[str, Any]
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        rows = sum(int(table.detail["row_count"]) for table in tables)
        shape = fingerprint(tables)
        warnings = [warning for table in tables for warning in table.warnings]
        can_write = any(table.can_write for table in tables)
        return {
            **kept,
            "snapshot_id": f"snap_live_{uuid.uuid4().hex[:10]}",
            "workspace_id": workspace_id,
            "source_id": source.source_id,
            "version": source.version,
            "total_rows": rows,
            "total_normalized_bytes": 0,
            "is_sampled": False,
            "consistency_level": ConsistencyLevel.LIVE.value,
            "sha256": shape,
            "created_at": now,
            "source_family": family.value,
            "schema_fingerprint": shape,
            "artifact_id": LIVE_ARTIFACT,
            "table_artifacts": {},
            "tables": [table.detail["name"] for table in tables],
            "data_through": None,
            "table_details": [table.detail for table in tables],
            "live": {
                "connected_at": now,
                "can_write": can_write,
                "tables": {table.detail["name"]: table.placed for table in tables},
            },
            "diagnostics": {
                "extraction_started_at": now,
                "extraction_completed_at": now,
                "is_complete": True,
                "is_sampled": False,
                "warnings": [*warnings, *([CAN_WRITE_WARNING] if can_write else [])],
                "source_summary": {"family": family.value, "schema": tables[0].placed["schema"]},
            },
        }

    async def _save(workspace_id: str, source: ReservedVersion, snapshot: dict[str, Any], tables: list[DescribedTable]) -> dict[str, Any]:
        proposed = [metric for table in tables for metric in propose_metrics_from_schema(table.schema)]
        return {"snapshot": snapshot, "semantics": await versions.save(workspace_id, source, snapshot, proposed)}

    @router.post("/api/v1/workspaces/{workspace_id}/connectors/live", status_code=201, response_model=LiveConnectedOut)
    async def connect_live(workspace_id: str, payload: ConnectorExtractRequest) -> dict[str, Any]:
        if not payload.selected_tables:
            raise ValidationError("Choose at least one table.")
        if payload.selected_columns:
            raise ValidationError("A live dataset reads whole tables; leave selected_columns out.")
        tables = await asyncio.to_thread(_describe, payload.family, payload.config, payload.credentials, payload.selected_tables)
        source = await versions.reserve(workspace_id, payload)
        await asyncio.to_thread(connections.save, workspace_id, source.source_id, source.config, payload.credentials)
        kept = {"display_name": _display_name(payload), "reimport": _reimport_state(payload)}
        return await _save(workspace_id, source, _snapshot(workspace_id, source, payload.family, tables, kept), tables)

    @router.post("/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/live/check", response_model=LiveCheckOut)
    async def check_live_tables(workspace_id: str, snapshot_id: str) -> dict[str, Any]:
        current = await asyncio.to_thread(ctx.get_workspace_snapshot, workspace_id, snapshot_id)
        if not is_live(current):
            raise HTTPException(status_code=409, detail="This dataset is an imported copy, so there are no live tables to check.")
        source_id, family = str(current["source_id"]), ConnectorFamily(current["source_family"])
        config, credentials = await asyncio.to_thread(connections.read, workspace_id, source_id)
        existing = await asyncio.to_thread(_existing_tables, family, config, credentials, current["tables"])
        changes = differences(current["table_details"], [table.detail for table in existing])
        if not changes:
            return {"changes": [], "snapshot": None, "semantics": None}
        if not existing:
            raise ValidationError("None of this dataset's tables are in the database any more.", remediation="Connect it again and choose other tables.")
        source = await versions.next(workspace_id, source_id, family.value, current["tables"][0], config)
        kept = {"display_name": current.get("display_name"), "reimport": current.get("reimport")}
        saved = await _save(workspace_id, source, _snapshot(workspace_id, source, family, existing, kept), existing)
        return {"changes": changes, **saved}

    def _existing_tables(family: ConnectorFamily, config: dict[str, Any], credentials: dict[str, str], names: list[str]) -> list[DescribedTable]:
        container: AppContainer = app.state.container
        found = {table.name for table in container.connectors.get_discovery(family).discover(config, credentials)}
        return _describe(family, config, credentials, [name for name in names if name in found])

    return router
