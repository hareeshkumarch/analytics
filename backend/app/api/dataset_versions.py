import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import SQLAlchemyError

from app.api.schemas import ConnectorExtractRequest
from app.api.support import _redacted_source_config
from app.application.services.semantic_metrics import MetricDefinitionError, carry_over_definitions, metric_parts
from app.domain.models import MetricDefinition

if TYPE_CHECKING:
    from app.api.context import ApiContext

logger = logging.getLogger(__name__)

MAX_SOURCE_SUFFIX_CHARS = 42
HASHED_SOURCE_SUFFIX_CHARS = 24


def scoped_source_id(source_prefix: str, requested_source_id: str) -> str:
    suffix = requested_source_id.removeprefix("src_")
    if len(suffix) > MAX_SOURCE_SUFFIX_CHARS:
        suffix = hashlib.sha256(suffix.encode("utf-8")).hexdigest()[:HASHED_SOURCE_SUFFIX_CHARS]
    return f"{source_prefix}{suffix}"


def _metric_json(m: MetricDefinition) -> dict[str, Any]:
    stored: dict[str, Any] = {
        "metric_id": m.metric_id,
        "display_name": m.display_name,
        "expression": m.expression,
        "grain": m.grain,
        "unit": m.unit,
        "currency": m.currency,
    }
    if m.func and m.field_id:
        return {**stored, "func": m.func, "field_id": m.field_id}
    try:
        func, field = metric_parts(stored)
    except MetricDefinitionError:
        return stored
    return {**stored, "func": func.value, "field_id": field}


@dataclass(frozen=True, slots=True)
class ReservedVersion:
    source_id: str
    version: int
    config: dict[str, Any]


class DatasetVersions:
    def __init__(self, ctx: "ApiContext") -> None:
        self._ctx = ctx
        self._state = ctx.app.state

    async def reserve(self, workspace_id: str, payload: ConnectorExtractRequest) -> ReservedVersion:
        prefix = f"src_{hashlib.sha256(workspace_id.encode('utf-8')).hexdigest()[:12]}_"
        config = _redacted_source_config(dict(payload.config))
        requested = payload.source_id or "src_" + hashlib.sha256(
            json.dumps([payload.family.value, config], sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:24]
        source_id = requested if requested.startswith(prefix) else scoped_source_id(prefix, requested)
        return await self.next(
            workspace_id, source_id, payload.family.value, payload.selected_tables[0] if payload.selected_tables else "upload", config
        )

    async def next(self, workspace_id: str, source_id: str, family: str, name: str, config: dict[str, Any]) -> ReservedVersion:
        try:
            version = await asyncio.to_thread(self._state.repo_snapshots.reserve_snapshot_version, workspace_id, source_id, family, name, config)
        except SQLAlchemyError as exc:
            logger.exception("Failed to reserve a snapshot version")
            raise self._ctx.db_unavailable("start the import") from exc
        return ReservedVersion(source_id, version, config)

    def _previous_definitions(self, workspace_id: str, source_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str] | None:
        repo = self._state.repo_snapshots
        try:
            previous_id = repo.current_snapshot_id_for_source(workspace_id, source_id)
            if not previous_id:
                return None
            snapshot = repo.get_snapshot(previous_id) or {}
            semantics = repo.get_semantics(previous_id) or {}
        except SQLAlchemyError:
            logger.exception("Could not read the previous definitions; starting from fresh proposals")
            return None
        if not semantics:
            return None
        return list(semantics.get("metrics") or []), list(snapshot.get("table_details") or []), previous_id

    async def save(
        self, workspace_id: str, source: ReservedVersion, snapshot: dict[str, Any], proposed: Sequence[MetricDefinition]
    ) -> dict[str, Any]:
        snapshot_id = snapshot["snapshot_id"]
        previous = await asyncio.to_thread(self._previous_definitions, workspace_id, source.source_id)
        semantics = {
            "semantic_version_id": f"sem_{uuid.uuid4().hex[:10]}",
            "snapshot_id": snapshot_id,
            "version": 1,
            "approved": False,
            "metrics": carry_over_definitions(
                [_metric_json(m) for m in proposed],
                previous[0] if previous else None,
                previous[1] if previous else None,
                snapshot["table_details"],
            ),
            **({"carried_over_from": previous[2]} if previous else {}),
        }
        try:
            await asyncio.to_thread(
                self._state.repo_snapshots.save_snapshot,
                workspace_id=workspace_id,
                source_id=source.source_id,
                snapshot_id=snapshot_id,
                version=snapshot["version"],
                schema_fingerprint=snapshot["schema_fingerprint"],
                manifest_json=snapshot,
                artifact_id=snapshot["artifact_id"],
                sha256=snapshot["sha256"],
                source_config=source.config,
                semantics_json=semantics,
            )
        except SQLAlchemyError as exc:
            logger.exception("Failed to persist snapshot to DB")
            raise self._ctx.db_unavailable("save the imported dataset") from exc
        self._state.snapshots[snapshot_id] = snapshot
        self._state.semantics[snapshot_id] = semantics
        return semantics
