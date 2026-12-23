from dataclasses import asdict
from datetime import datetime
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.orm_models import (
    RunRow,
    ToolExecutionRow,
)
from app.application.ports.tools import ToolExecution


class PgToolExecutionLedger:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def record(self, execution: ToolExecution) -> None:
        with self._sf() as db:
            with db.begin():
                db.add(ToolExecutionRow(**asdict(execution)))

    def usage_by_tool(self, workspace_id: str, since: datetime | None = None) -> list[dict[str, Any]]:
        row = ToolExecutionRow
        stmt = (
            select(
                row.tool,
                func.count(),
                func.sum(case((row.status.in_(("failed", "denied")), 1), else_=0)),
                func.sum(case((row.error_code == "INVALID_ARGUMENT", 1), else_=0)),
                func.sum(case((row.error_code == "DUPLICATE_FAILED_CALL", 1), else_=0)),
                func.sum(case((row.error_code == "TIMEOUT", 1), else_=0)),
                func.sum(case((row.cache_hit.is_(True), 1), else_=0)),
                func.avg(row.duration_ms),
                func.count(func.distinct(row.run_id + ":" + row.task_id)),
            )
            .join(RunRow, RunRow.run_id == row.run_id)
            .where(RunRow.workspace_id == workspace_id)
            .group_by(row.tool)
            .order_by(row.tool)
        )
        if since is not None:
            stmt = stmt.where(RunRow.created_at >= since)
        with self._sf() as db:
            rows = db.execute(stmt).all()
        return [
            {
                "tool": tool,
                "calls": int(calls),
                "failed_calls": int(failed or 0),
                "invalid_calls": int(invalid or 0),
                "duplicate_calls": int(duplicate or 0),
                "timeouts": int(timeouts or 0),
                "cache_hits": int(cache_hits or 0),
                "avg_duration_ms": round(float(duration or 0)),
                "calls_per_task": round(int(calls) / max(1, int(tasks)), 2),
            }
            for tool, calls, failed, invalid, duplicate, timeouts, cache_hits, duration, tasks in rows
        ]

    def list_for_runs(self, run_ids: list[str]) -> list[ToolExecution]:
        if not run_ids:
            return []
        with self._sf() as db:
            rows = db.scalars(
                select(ToolExecutionRow)
                .where(ToolExecutionRow.run_id.in_(run_ids))
                .order_by(ToolExecutionRow.created_at, ToolExecutionRow.execution_id)
            ).all()
        return [
            ToolExecution(
                execution_id=r.execution_id,
                run_id=r.run_id,
                task_id=r.task_id,
                tool=r.tool,
                tool_version=r.tool_version,
                args_fingerprint=r.args_fingerprint,
                status=r.status,
                error_code=r.error_code,
                duration_ms=r.duration_ms,
                evidence_id=r.evidence_id,
                created_at=r.created_at,
                cache_hit=r.cache_hit,
            )
            for r in rows
        ]
