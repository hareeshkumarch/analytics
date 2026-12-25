import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.application.ports.clock import Clock
from app.application.ports.query import QueryResult
from app.application.runtime_settings import metric_runs_enabled
from app.application.services.metric_plan import (
    SCALAR_ROWS,
    VALUE_COLUMN,
    MetricPlan,
)
from app.application.services.run_preparation import PreparedRun
from app.application.services.tool_evidence import cell_number, query_evidence
from app.domain.errors import SecurityPolicyError, TimeLimitError, ValidationError
from app.domain.limits import DEFAULT_GLOBAL_LIMITS
from app.domain.models import Answer, AnswerFigure, Claim, ExecutionRoute, RunOutcome


@dataclass(frozen=True, slots=True)
class MetricResult:
    answer: Answer
    evidence: dict[str, Any]


def verified_value(result: QueryResult) -> Decimal:
    if (
        result.columns != (VALUE_COLUMN,)
        or result.truncated
        or result.row_count != SCALAR_ROWS
    ):
        raise ValidationError("The result does not match the approved metric query.")
    cell = result.rows[0][0]
    number = cell_number(cell) if isinstance(cell, (int, float, Decimal)) else None
    if number is None:
        raise ValidationError("No finite numeric value is available for this selection.")
    return number


def _compose(
    run_id: str, plan: MetricPlan, value: Decimal, evidence: dict[str, Any], now: datetime
) -> Answer:
    citation = evidence["evidence_id"]
    if (
        evidence["metric_ids"] != [plan.selection.metric_id]
        or cell_number(evidence["rows"][0][0]) != value
    ):
        raise ValidationError("The evidence does not support the metric value.")
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    period = plan.selection.period
    dates = f" ({period.start} to {period.end})" if period else ""
    unit = plan.unit or plan.currency
    statement = f"{plan.label}{dates} is {text}" + (f" {unit}" if unit else "")
    return Answer(
        answer_id=f"ans_{uuid.uuid4().hex}",
        run_id=run_id,
        summary_markdown=f"{statement} [{citation}]",
        claims=(
            Claim("metric", plan.label, statement, text, plan.unit, plan.currency, (citation,)),
        ),
        figures=(AnswerFigure(text, citation, row=0, column=VALUE_COLUMN, value=text),),
        charts=(),
        limitations=(),
        snapshot_id=evidence["snapshot_id"],
        semantic_version_id=evidence["semantic_version_id"],
        created_at=now,
        outcome=RunOutcome.SUCCESS.value,
        route=ExecutionRoute.METRIC.value,
    )


def compute_metric(run_id: str, ready: PreparedRun, clock: Clock) -> MetricResult:
    if not metric_runs_enabled():
        raise SecurityPolicyError("Metric runs are disabled.")
    start = clock.monotonic()
    timeout = DEFAULT_GLOBAL_LIMITS.metric_timeout_seconds
    snapshot, semantics = ready.snapshot, ready.semantics
    plan = ready.gate.metric_plan
    if not snapshot or not semantics or not plan:
        raise ValidationError("A metric requires a saved dataset and definitions.")
    version_id = semantics["semantic_version_id"]
    result, sql = ready.gate.run(
        snapshot,
        plan.resolved,
        version_id,
        SCALAR_ROWS,
        timeout_seconds=timeout,
        business_timezone=ready.business_timezone,
    )
    value = verified_value(result)
    evidence = query_evidence(
        plan.requested,
        plan.resolved,
        result,
        sql,
        snapshot=snapshot,
        semantics=semantics,
        business_timezone=ready.business_timezone,
        max_rows=SCALAR_ROWS,
        limit_requested=False,
    )
    currency = evidence["currencies"].get(VALUE_COLUMN)
    if currency and plan.currency and currency != plan.currency:
        raise ValidationError("The metric currency conflicts with its source.")
    if plan.currency:
        evidence["currencies"][VALUE_COLUMN] = plan.currency
    evidence.update(
        source_id=plan.access.source_id,
        snapshot_created_at=snapshot["created_at"],
        unit=plan.unit,
        period=plan.selection.period.model_dump(mode="json") if plan.selection.period else None,
    )
    answer = _compose(run_id, plan, value, evidence, clock.now())
    ready.gate.check_access()
    if clock.monotonic() - start > timeout:
        raise TimeLimitError("The metric exceeded its execution deadline.")
    return MetricResult(answer, evidence)
