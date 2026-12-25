import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.application.services.semantic_metrics import resolve_metric_refs
from app.domain.column_types import column_kind
from app.domain.errors import SecurityPolicyError, ValidationError, VersionConflictError
from app.domain.limits import DISPLAY_NAME_CHARS, IDENTIFIER_CHARS
from app.domain.query_ir import AggregateQueryIR
from app.domain.query_parts import FilterOperator, FilterPredicate, QueryIRParseError, metric_spec

VALUE_COLUMN = "value"
SCALAR_ROWS = 1


class MetricPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    date_field: str = Field(min_length=1, max_length=IDENTIFIER_CHARS)
    start: date
    end: date

    @field_validator("start", "end", mode="before")
    @classmethod
    def calendar_date(cls, value: Any) -> date:
        if not isinstance(value, str):
            raise ValueError("Use a calendar date in YYYY-MM-DD format.")
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError("Use a calendar date in YYYY-MM-DD format.")
        return parsed

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start > self.end:
            raise ValueError("The period ends before it starts.")
        return self

    def predicates(self, columns: dict[str, str]) -> tuple[FilterPredicate, ...]:
        if column_kind(columns.get(self.date_field, "")) != "date":
            raise ValidationError("Select a date field on the metric table.")
        return (
            FilterPredicate(self.date_field, FilterOperator.GTE, self.start.isoformat()),
            FilterPredicate(self.date_field, FilterOperator.LTE, self.end.isoformat()),
        )


class MetricSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    metric_id: str = Field(min_length=1, max_length=IDENTIFIER_CHARS)
    period: MetricPeriod | None = None


@dataclass(frozen=True, slots=True)
class MetricAccess:
    workspace_id: str
    actor_id: str | None
    source_id: str
    table_id: str


MetricScope = Callable[[MetricAccess], tuple[FilterPredicate, ...]]


def workspace_scope(access: MetricAccess) -> tuple[FilterPredicate, ...]:
    return ()


@dataclass(frozen=True, slots=True)
class MetricPlan:
    selection: MetricSelection
    access: MetricAccess
    restrictions: tuple[FilterPredicate, ...]
    requested: AggregateQueryIR
    resolved: AggregateQueryIR
    label: str
    unit: str | None
    currency: str | None
    fingerprint: str


def _display(value: str) -> str:
    if (
        not value.strip()
        or len(value) > DISPLAY_NAME_CHARS
        or not all(ch.isalnum() or ch in " _-()/%" for ch in value)
    ):
        raise ValidationError("The metric label or unit is unsuitable for display.")
    return value.strip()


def plan_metric(
    selection: MetricSelection,
    snapshot: dict[str, Any] | None,
    semantics: dict[str, Any] | None,
    actor_id: str | None,
    scope: MetricScope,
) -> MetricPlan:
    if (
        not snapshot
        or not semantics
        or not semantics.get("approved")
        or semantics["snapshot_id"] != snapshot["snapshot_id"]
    ):
        raise VersionConflictError("Select a dataset with approved definitions.")
    matches = [
        m for m in semantics.get("metrics") or () if m.get("metric_id") == selection.metric_id
    ]
    if len(matches) != 1:
        raise ValidationError("Select one approved metric on this dataset.")
    definition = matches[0]
    table_id = definition.get("grain")
    table = next((t for t in snapshot.get("table_details") or () if t["name"] == table_id), None)
    if not table:
        raise ValidationError("The metric table is unavailable.")
    columns = {c["name"]: c["type"] for c in table["columns"]}
    access = MetricAccess(snapshot["workspace_id"], actor_id, snapshot["source_id"], table["name"])
    restrictions = scope(access)
    period = selection.period.predicates(columns) if selection.period else ()
    try:
        requested = AggregateQueryIR(
            table_id=table["name"],
            metrics=(
                metric_spec({"metric_id": selection.metric_id, "alias": VALUE_COLUMN}, "metric"),
            ),
            filters=restrictions + period,
            limit=SCALAR_ROWS,
            purpose="Approved metric",
        )
        resolved, _ = resolve_metric_refs(requested, semantics)
    except QueryIRParseError as exc:
        raise ValidationError("The approved metric cannot be applied to this selection.") from exc
    if not isinstance(resolved, AggregateQueryIR):
        raise ValidationError("Select an aggregate metric.")
    field = resolved.metrics[0].field_id
    if (field != "*" and field not in columns) or any(
        p.field_id not in columns for p in resolved.filters
    ):
        raise ValidationError("The metric refers to an unavailable column.")
    binding = [
        asdict(access),
        snapshot["snapshot_id"],
        snapshot["sha256"],
        semantics["semantic_version_id"],
        definition,
        asdict(resolved),
    ]
    fingerprint = hashlib.sha256(
        json.dumps(binding, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    return MetricPlan(
        selection=selection,
        access=access,
        restrictions=restrictions,
        requested=requested,
        resolved=resolved,
        label=_display(definition.get("display_name") or selection.metric_id),
        unit=_display(definition["unit"]) if definition.get("unit") else None,
        currency=_display(definition["currency"]) if definition.get("currency") else None,
        fingerprint=fingerprint,
    )


def authorize_metric(
    state: dict[str, Any],
    snapshot: dict[str, Any] | None,
    semantics: dict[str, Any] | None,
    scope: MetricScope,
) -> MetricPlan:
    selection = MetricSelection.model_validate(state["metric"])
    plan = plan_metric(selection, snapshot, semantics, state.get("actor_id"), scope)
    if plan.fingerprint != state.get("metric_fingerprint"):
        raise SecurityPolicyError("Metric access or definitions changed. Start a new run.")
    return plan
