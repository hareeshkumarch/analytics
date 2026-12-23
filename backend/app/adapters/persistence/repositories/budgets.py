from datetime import datetime
from decimal import Decimal
import uuid
from typing import Any

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.database import (
    ensure_workspace,
)
from app.adapters.persistence.orm_models import (
    BudgetReservationRow,
    RunRow,
    WorkspaceRow,
)
from app.domain.budget import ensure_within_budget
from app.domain.errors import (
    LimitExceededError,
    NotFoundError,
)
from app.domain.limits import DEEP_BUDGET_LIMITS, DEFAULT_DATA_LIMITS, PUBLIC_ERROR_CHARS, DataLimits, RunBudgetLimits, limits_for
from app.domain.providers import AgentRole, BudgetReservation
from app.domain.usage import summarize_model_usage


class PgWorkspaceQuota:
    def __init__(self, session_factory: sessionmaker[Session], limits: DataLimits = DEFAULT_DATA_LIMITS) -> None:
        self._sf = session_factory
        self._limit = limits.max_workspace_retained_raw_bytes

    def reserve_workspace_bytes(self, workspace_id: str, byte_count: int) -> None:
        if byte_count < 0:
            raise ValueError("byte_count must be non-negative")
        for _ in range(2):
            with self._sf() as db:
                with db.begin():
                    reserved = db.execute(
                        update(WorkspaceRow)
                        .where(
                            WorkspaceRow.workspace_id == workspace_id,
                            WorkspaceRow.retained_raw_bytes + byte_count <= self._limit,
                        )
                        .values(retained_raw_bytes=WorkspaceRow.retained_raw_bytes + byte_count)
                        .returning(WorkspaceRow.retained_raw_bytes)
                    ).scalar_one_or_none()
                    exists = reserved is not None or db.get(WorkspaceRow, workspace_id) is not None
            if reserved is not None:
                return
            if exists:
                break
            try:
                with self._sf() as db:
                    with db.begin():
                        ensure_workspace(db, workspace_id)
            except IntegrityError:
                pass
        raise LimitExceededError(
            f"Workspace raw data retention limit exceeded ({self._limit} bytes)",
            remediation="Remove unused datasets or snapshots before uploading more data.",
        )

    def release_workspace_bytes(self, workspace_id: str, byte_count: int) -> None:
        amount = max(0, byte_count)
        with self._sf() as db:
            with db.begin():
                db.execute(
                    update(WorkspaceRow)
                    .where(WorkspaceRow.workspace_id == workspace_id)
                    .values(
                        retained_raw_bytes=case(
                            (WorkspaceRow.retained_raw_bytes > amount, WorkspaceRow.retained_raw_bytes - amount),
                            else_=0,
                        )
                    )
                )


def _reservation_from_row(row: BudgetReservationRow) -> BudgetReservation:
    return BudgetReservation(
        reservation_id=row.reservation_id,
        run_id=row.run_id,
        operation_id=row.operation_id,
        attempt_id=row.attempt_id,
        reserved_tokens=row.reserved_tokens,
        reserved_cost_usd=row.reserved_cost_usd,
        cost_is_unknown=row.cost_is_unknown,
        settled=bool(row.settled),
        actual_tokens=row.actual_tokens,
        actual_cost_usd=row.actual_cost_usd,
        provider_id=row.provider_id or "",
        model_id=row.model_id or "",
        role=row.role or "",
        latency_ms=row.latency_ms,
        prompt_id=row.prompt_id or "",
        prompt_version=row.prompt_version or "",
        cached_input_tokens=row.cached_input_tokens,
    )


def _run_limits(mode: str, orchestration: dict[str, Any] | None) -> RunBudgetLimits:
    return limits_for(mode, clarified=bool((orchestration or {}).get("clarification_revision")))


class PgBudgetLedger:
    def __init__(self, session_factory: sessionmaker[Session], max_attempts_default: int = 24) -> None:
        self._sf = session_factory
        self._max_attempts_default = max_attempts_default

    def configure_run(
        self,
        run_id: str,
        *,
        max_attempts: int,
        max_tokens: int = 500_000,
        max_cost_usd: Decimal | None = None,
        finalization_reserve_tokens: int = 0,
    ) -> None:
        del run_id, max_attempts, max_tokens, max_cost_usd, finalization_reserve_tokens

    def reserve(
        self,
        run_id: str,
        operation_id: str,
        attempt_id: str,
        estimated_tokens: int,
        estimated_cost_usd: Decimal | None,
        cost_is_unknown: bool,
        hard_cost_ceiling_usd: Decimal | None,
        *,
        provider_id: str = "",
        model_id: str = "",
        role: str = "",
        prompt_id: str = "",
        prompt_version: str = "",
    ) -> BudgetReservation:
        with self._sf() as db:
            with db.begin():
                run_row = db.get(RunRow, run_id, with_for_update=True)
                if not run_row:
                    raise NotFoundError(f"Run {run_id} not found")

                existing = db.scalars(
                    select(BudgetReservationRow).where(BudgetReservationRow.run_id == run_id)
                ).all()
                limits = _run_limits(run_row.mode, run_row.orchestration_json)
                cur_cost = sum(
                    (
                        r.actual_cost_usd if r.actual_cost_usd is not None else (r.reserved_cost_usd or Decimal("0"))
                        for r in existing
                    ),
                    Decimal("0"),
                )
                cur_tokens = sum(
                    (r.actual_tokens if r.actual_tokens is not None else r.reserved_tokens) for r in existing
                )
                ensure_within_budget(
                    model_calls=len(existing) + 1,
                    max_model_calls=min(limits.total_model_attempts, self._max_attempts_default),
                    tokens=cur_tokens + estimated_tokens,
                    max_tokens=limits.total_tokens
                    - (0 if role == AgentRole.ANSWER_COMPOSER.value else limits.finalization_reserve_tokens),
                    cost_usd=cur_cost + (estimated_cost_usd or Decimal("0")),
                    ceiling_usd=hard_cost_ceiling_usd,
                    cost_is_unknown=cost_is_unknown,
                )

                res_id = f"res_{uuid.uuid4().hex[:12]}"
                row = BudgetReservationRow(
                    reservation_id=res_id,
                    run_id=run_id,
                    operation_id=operation_id,
                    attempt_id=attempt_id,
                    reserved_tokens=estimated_tokens,
                    reserved_cost_usd=estimated_cost_usd,
                    cost_is_unknown=cost_is_unknown,
                    settled=False,
                    provider_id=provider_id or None,
                    model_id=model_id or None,
                    role=role or None,
                    prompt_id=prompt_id or None,
                    prompt_version=prompt_version or None,
                )
                db.add(row)
                return _reservation_from_row(row)

    def settle(
        self,
        reservation_id: str,
        actual_tokens: int,
        actual_cost_usd: Decimal | None,
        *,
        latency_ms: int | None = None,
        cached_input_tokens: int | None = None,
    ) -> BudgetReservation:
        with self._sf() as db:
            with db.begin():
                row = db.get(BudgetReservationRow, reservation_id, with_for_update=True)
                if not row:
                    raise NotFoundError(f"Reservation {reservation_id} not found")
                if not row.settled and row.unresolved_reason is None:
                    row.settled = True
                    row.actual_tokens = actual_tokens
                    row.actual_cost_usd = actual_cost_usd
                    row.latency_ms = latency_ms
                    row.cached_input_tokens = cached_input_tokens
                return _reservation_from_row(row)

    def list_run_attempts(self, run_id: str) -> list[BudgetReservation]:
        with self._sf() as db:
            rows = db.scalars(
                select(BudgetReservationRow).where(BudgetReservationRow.run_id == run_id).order_by(BudgetReservationRow.reservation_id)
            ).all()
            return [_reservation_from_row(row) for row in rows]

    def release_unresolved(self, reservation_id: str, reason: str) -> None:
        with self._sf() as db:
            with db.begin():
                row = db.get(BudgetReservationRow, reservation_id, with_for_update=True)
                if row and not row.settled:
                    row.unresolved_reason = reason[:PUBLIC_ERROR_CHARS]
                    row.actual_tokens = 0
                    row.actual_cost_usd = Decimal("0")

    def get_runs_totals(self, run_ids: list[str]) -> dict[str, dict[str, object]]:
        with self._sf() as db:
            rows = db.execute(
                select(
                    BudgetReservationRow.run_id,
                    func.count(),
                    func.sum(func.coalesce(BudgetReservationRow.actual_tokens, BudgetReservationRow.reserved_tokens)),
                    func.sum(func.coalesce(BudgetReservationRow.actual_cost_usd, BudgetReservationRow.reserved_cost_usd, 0)),
                    func.max(case((BudgetReservationRow.settled.is_(False), 1), else_=0)),
                )
                .where(BudgetReservationRow.run_id.in_(run_ids))
                .group_by(BudgetReservationRow.run_id)
            ).all()
        found = {
            run_id: {
                "run_id": run_id,
                "used_attempts": int(count),
                "total_tokens": int(tokens or 0),
                "total_cost_usd": str(cost or Decimal("0")),
                "incomplete": bool(incomplete),
            }
            for run_id, count, tokens, cost, incomplete in rows
        }
        return {
            run_id: found.get(run_id)
            or {"run_id": run_id, "used_attempts": 0, "total_tokens": 0, "total_cost_usd": "0", "incomplete": False}
            for run_id in run_ids
        }

    @staticmethod
    def _in_window(stmt: Any, workspace_id: str, since: datetime | None) -> Any:
        stmt = stmt.join(RunRow, RunRow.run_id == BudgetReservationRow.run_id).where(RunRow.workspace_id == workspace_id)
        return stmt.where(RunRow.created_at >= since) if since is not None else stmt

    def usage_totals(self, workspace_id: str, since: datetime | None = None) -> dict[str, dict[str, object]]:
        stmt = self._in_window(
            select(
                BudgetReservationRow.run_id,
                func.count(),
                func.sum(func.coalesce(BudgetReservationRow.actual_tokens, BudgetReservationRow.reserved_tokens)),
                func.sum(func.coalesce(BudgetReservationRow.actual_cost_usd, BudgetReservationRow.reserved_cost_usd, 0)),
                func.max(case((BudgetReservationRow.settled.is_(False), 1), else_=0)),
            ),
            workspace_id,
            since,
        ).group_by(BudgetReservationRow.run_id)
        with self._sf() as db:
            rows = db.execute(stmt).all()
        return {
            run_id: {
                "run_id": run_id,
                "used_attempts": int(count),
                "total_tokens": int(tokens or 0),
                "total_cost_usd": str(cost or Decimal("0")),
                "incomplete": bool(incomplete),
            }
            for run_id, count, tokens, cost, incomplete in rows
        }

    def usage_by_model(self, workspace_id: str, since: datetime | None = None) -> list[dict[str, object]]:
        provider = func.coalesce(BudgetReservationRow.provider_id, "unknown")
        model = func.coalesce(BudgetReservationRow.model_id, "unknown")
        stmt = self._in_window(
            select(
                provider,
                model,
                func.count(),
                func.sum(case((BudgetReservationRow.settled.is_(False), 1), else_=0)),
                func.sum(func.coalesce(BudgetReservationRow.actual_tokens, BudgetReservationRow.reserved_tokens, 0)),
                func.sum(func.coalesce(BudgetReservationRow.actual_cost_usd, BudgetReservationRow.reserved_cost_usd, 0)),
                func.max(case((BudgetReservationRow.cost_is_unknown.is_(True), 1), else_=0)),
                func.avg(BudgetReservationRow.latency_ms),
            ),
            workspace_id,
            since,
        ).group_by(provider, model)
        with self._sf() as db:
            rows = db.execute(stmt).all()
        usage = [
            {
                "provider_id": str(p),
                "model_id": str(m),
                "calls": int(calls),
                "unsettled_calls": int(unsettled or 0),
                "total_tokens": int(tokens or 0),
                "total_cost_usd": str(Decimal(str(cost or 0))),
                "cost_unknown": bool(unknown),
                "avg_latency_ms": round(float(latency)) if latency is not None else None,
            }
            for p, m, calls, unsettled, tokens, cost, unknown, latency in rows
        ]
        return sorted(usage, key=lambda item: (-Decimal(str(item["total_cost_usd"])), -int(str(item["total_tokens"]))))

    def get_model_usage(self, run_ids: list[str]) -> list[dict[str, object]]:
        with self._sf() as db:
            rows = db.execute(
                select(
                    BudgetReservationRow.provider_id,
                    BudgetReservationRow.model_id,
                    func.coalesce(BudgetReservationRow.actual_tokens, BudgetReservationRow.reserved_tokens),
                    func.coalesce(BudgetReservationRow.actual_cost_usd, BudgetReservationRow.reserved_cost_usd),
                    BudgetReservationRow.cost_is_unknown,
                    BudgetReservationRow.settled,
                    BudgetReservationRow.latency_ms,
                ).where(BudgetReservationRow.run_id.in_(run_ids))
            ).all()
        return summarize_model_usage(
            (p or "", m or "", int(t or 0), c, bool(u), bool(s), lat) for p, m, t, c, u, s, lat in rows
        )

    def get_run_totals(self, run_id: str) -> dict[str, object]:
        with self._sf() as db:
            rows = db.scalars(
                select(BudgetReservationRow).where(BudgetReservationRow.run_id == run_id)
            ).all()
        tokens = sum(
            row.actual_tokens if row.actual_tokens is not None else row.reserved_tokens
            for row in rows
        )
        cost = sum(
            (
                row.actual_cost_usd
                if row.actual_cost_usd is not None
                else row.reserved_cost_usd or Decimal("0")
            )
            for row in rows
        )
        return {
            "run_id": run_id,
            "used_attempts": len(rows),
            "total_tokens": tokens,
            "total_cost_usd": str(cost),
            "incomplete": any(not row.settled for row in rows),
        }

    def token_limit(self, run_id: str) -> int:
        with self._sf() as db:
            row = db.execute(select(RunRow.mode, RunRow.orchestration_json).where(RunRow.run_id == run_id)).first()
        limits = _run_limits(row.mode, row.orchestration_json) if row else DEEP_BUDGET_LIMITS
        return int(limits.total_tokens - limits.finalization_reserve_tokens)
