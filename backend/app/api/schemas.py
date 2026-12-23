from datetime import date
from typing import Annotated, Any, Literal, Union, cast
from decimal import Decimal
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic import ValidationError as PydanticValidationError

from app.domain.cards import CompareMode
from app.domain.errors import ValidationError as DomainValidationError
from app.domain.dashboards import GRID_COLUMNS, ChartStyle, DashboardDocument, Layout
from app.domain.limits import (
    CARD_TITLE_CHARS,
    DATASET_NOTE_CHARS,
    DEFAULT_GLOBAL_LIMITS,
    DISPLAY_NAME_CHARS,
    IDENTIFIER_CHARS,
    MAX_CONNECTOR_FIELDS,
    MAX_CONNECTOR_VALUE_CHARS,
    MAX_ASSUMPTION_CHOICES,
    MAX_PROPOSED_CARDS,
)
from app.domain.models import ConnectorFamily, RunMode
from app.domain.polarity import Polarity
from app.domain.providers import ProviderId, RoutingPreset
from app.domain.query_ir import (
    DEFAULT_BUCKETS,
    MAX_BUCKETS,
    AggregateFunction,
    AggregateMetricSpec,
    AggregateQueryIR,
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    DetailQueryIR,
    DistributionQueryIR,
    FilterOperator,
    FilterPredicate,
    QueryIR,
    ReconciliationLookupQueryIR,
    SortSpec,
)

def _plain_id(prefix: str, extra: str, *, lower_only: bool = False, most: int | None = None) -> AfterValidator:
    def check(value: str) -> str:
        body = value.removeprefix(prefix)
        allowed = all(c.isascii() and (c.isdigit() or (c.islower() if lower_only else c.isalpha()) or c in extra) for c in body)
        if not value.startswith(prefix) or not body or not allowed or (most is not None and len(value) > most):
            raise ValueError(f"must be {prefix or ''}followed by letters, digits{' or ' + ' '.join(extra) if extra else ''}")
        return value

    return AfterValidator(check)


ConnectorId = Annotated[str, _plain_id("", "_-", lower_only=True)]
SourceId = Annotated[str, _plain_id("src_", "_-")]
RunReference = Annotated[str, _plain_id("run_", "")]



class StrictApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FilterPredicateSchema(StrictApiModel):
    field_id: str = Field(..., min_length=1, max_length=128)
    op: FilterOperator
    value: Any = None

    def to_domain(self) -> FilterPredicate:
        return FilterPredicate(field_id=self.field_id, op=self.op, value=self.value)


class SortSpecSchema(StrictApiModel):
    field_id: str = Field(..., min_length=1, max_length=128)
    direction: Literal["asc", "desc"] = "asc"

    def to_domain(self) -> SortSpec:
        return SortSpec(field_id=self.field_id, direction=self.direction)


class AggregateMetricSchema(StrictApiModel):
    alias: str = Field(..., min_length=1, max_length=128)
    func: AggregateFunction
    field_id: str = Field(..., min_length=1, max_length=128)

    def to_domain(self) -> AggregateMetricSpec:
        return AggregateMetricSpec(alias=self.alias, func=self.func, field_id=self.field_id)


class AggregateQueryIRSchema(StrictApiModel):
    operation: Literal["aggregate"] = "aggregate"
    table_id: str = Field(..., min_length=1, max_length=128)
    metrics: list[AggregateMetricSchema]
    group_by: list[str] = []
    filters: list[FilterPredicateSchema] = []
    order_by: list[SortSpecSchema] = []
    limit: int = Field(1000, ge=1, le=1000)
    purpose: str = ""

    def to_domain(self) -> AggregateQueryIR:
        return AggregateQueryIR(
            table_id=self.table_id,
            metrics=tuple(m.to_domain() for m in self.metrics),
            group_by=tuple(self.group_by),
            filters=tuple(f.to_domain() for f in self.filters),
            order_by=tuple(o.to_domain() for o in self.order_by),
            limit=self.limit,
            purpose=self.purpose,
        )


class DetailQueryIRSchema(StrictApiModel):
    operation: Literal["detail"] = "detail"
    table_id: str = Field(..., min_length=1, max_length=128)
    select_fields: list[str]
    filters: list[FilterPredicateSchema] = []
    order_by: list[SortSpecSchema] = []
    limit: int = Field(1000, ge=1, le=1000)
    purpose: str = ""

    def to_domain(self) -> DetailQueryIR:
        return DetailQueryIR(
            table_id=self.table_id,
            select_fields=tuple(self.select_fields),
            filters=tuple(f.to_domain() for f in self.filters),
            order_by=tuple(o.to_domain() for o in self.order_by),
            limit=self.limit,
            purpose=self.purpose,
        )


class ComparePeriodsQueryIRSchema(StrictApiModel):
    operation: Literal["compare_periods"] = "compare_periods"
    table_id: str = Field(..., min_length=1, max_length=128)
    date_field: str = Field(..., min_length=1, max_length=128)
    metric: AggregateMetricSchema
    current_start: str = Field(..., min_length=1)
    current_end: str = Field(..., min_length=1)
    previous_start: str = Field(..., min_length=1)
    previous_end: str = Field(..., min_length=1)
    group_by: list[str] = []
    filters: list[FilterPredicateSchema] = []
    limit: int = Field(1000, ge=1, le=1000)
    purpose: str = ""

    def to_domain(self) -> ComparePeriodsQueryIR:
        return ComparePeriodsQueryIR(
            table_id=self.table_id,
            date_field=self.date_field,
            metric=self.metric.to_domain(),
            current_start=self.current_start,
            current_end=self.current_end,
            previous_start=self.previous_start,
            previous_end=self.previous_end,
            group_by=tuple(self.group_by),
            filters=tuple(f.to_domain() for f in self.filters),
            limit=self.limit,
            purpose=self.purpose,
        )


class ContributionBreakdownQueryIRSchema(StrictApiModel):
    operation: Literal["contribution_breakdown"] = "contribution_breakdown"
    table_id: str = Field(..., min_length=1, max_length=128)
    metric: AggregateMetricSchema
    dimension_field: str = Field(..., min_length=1, max_length=128)
    filters: list[FilterPredicateSchema] = []
    limit: int = Field(100, ge=1, le=1000)
    purpose: str = ""

    def to_domain(self) -> ContributionBreakdownQueryIR:
        return ContributionBreakdownQueryIR(
            table_id=self.table_id,
            metric=self.metric.to_domain(),
            dimension_field=self.dimension_field,
            filters=tuple(f.to_domain() for f in self.filters),
            limit=self.limit,
            purpose=self.purpose,
        )


class DistributionQueryIRSchema(StrictApiModel):
    operation: Literal["distribution"] = "distribution"
    table_id: str = Field(..., min_length=1, max_length=128)
    field_id: str = Field(..., min_length=1, max_length=128)
    buckets: int = Field(DEFAULT_BUCKETS, ge=1, le=MAX_BUCKETS)
    filters: list[FilterPredicateSchema] = []
    limit: int = Field(100, ge=1, le=1000)
    purpose: str = ""

    def to_domain(self) -> DistributionQueryIR:
        return DistributionQueryIR(
            table_id=self.table_id,
            field_id=self.field_id,
            buckets=self.buckets,
            filters=tuple(f.to_domain() for f in self.filters),
            limit=self.limit,
            purpose=self.purpose,
        )


class ReconciliationLookupQueryIRSchema(StrictApiModel):
    operation: Literal["reconciliation_lookup"] = "reconciliation_lookup"
    left_table_id: str = Field(..., min_length=1, max_length=128)
    right_table_id: str = Field(..., min_length=1, max_length=128)
    left_key: str = Field(..., min_length=1, max_length=128)
    right_key: str = Field(..., min_length=1, max_length=128)
    left_amount_field: str = Field(..., min_length=1, max_length=128)
    right_amount_field: str = Field(..., min_length=1, max_length=128)
    filters: list[FilterPredicateSchema] = []
    limit: int = Field(1000, ge=1, le=1000)
    purpose: str = ""

    def to_domain(self) -> ReconciliationLookupQueryIR:
        return ReconciliationLookupQueryIR(
            left_table_id=self.left_table_id,
            right_table_id=self.right_table_id,
            left_key=self.left_key,
            right_key=self.right_key,
            left_amount_field=self.left_amount_field,
            right_amount_field=self.right_amount_field,
            filters=tuple(f.to_domain() for f in self.filters),
            limit=self.limit,
            purpose=self.purpose,
        )


QueryIRUnionSchema = Union[
    AggregateQueryIRSchema,
    DetailQueryIRSchema,
    ComparePeriodsQueryIRSchema,
    ContributionBreakdownQueryIRSchema,
    DistributionQueryIRSchema,
    ReconciliationLookupQueryIRSchema,
]


class QueryIREnvelope(StrictApiModel):
    query: QueryIRUnionSchema = Field(..., discriminator="operation")

    def to_domain(self) -> QueryIR:
        return self.query.to_domain()


class ConnectorProbeRequest(StrictApiModel):
    family: ConnectorFamily
    config: dict[str, Any] = Field(default_factory=dict)
    credentials: dict[str, str] = Field(default_factory=dict)


class ImportForm(StrictApiModel):
    connector_id: ConnectorId = Field(..., min_length=1, max_length=IDENTIFIER_CHARS)
    values: dict[str, str | bool | int | float] = Field(default_factory=dict, max_length=MAX_CONNECTOR_FIELDS)

    @field_validator("values")
    @classmethod
    def _bounded(cls, values: dict[str, str | bool | int | float]) -> dict[str, str | bool | int | float]:
        for key, value in values.items():
            if len(key) > IDENTIFIER_CHARS or (isinstance(value, str) and len(value) > MAX_CONNECTOR_VALUE_CHARS):
                raise ValueError("Form values are too long.")
        return values


class ConnectorExtractRequest(StrictApiModel):
    family: ConnectorFamily
    source_id: SourceId | None = Field(default=None, min_length=5, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)
    credentials: dict[str, str] = Field(default_factory=dict)
    selected_tables: list[str] = Field(default_factory=list)
    selected_columns: dict[str, list[str]] = Field(default_factory=dict)
    form: ImportForm | None = None
    display_name: str | None = Field(default=None, max_length=DISPLAY_NAME_CHARS)


class ApproveSemanticsRequest(StrictApiModel):
    expected_version: int = Field(..., ge=1)


class MetricDefinitionEdit(StrictApiModel):
    metric_id: str = Field(..., min_length=1, max_length=IDENTIFIER_CHARS)
    display_name: str = Field(..., min_length=1, max_length=DISPLAY_NAME_CHARS)
    unit: str | None = Field(default=None, max_length=32)
    currency: str | None = Field(default=None, max_length=16)
    polarity: Polarity | None = None


METRIC_COLUMN_CHARS = 128


class MetricFilterIn(StrictApiModel):
    field_id: str = Field(..., min_length=1, max_length=METRIC_COLUMN_CHARS)
    op: Literal["eq", "neq", "gt", "gte", "lt", "lte", "in", "is_null", "is_not_null"]
    value: str | int | float | bool | list[str | int | float] | None = None


class NewMetricDefinition(StrictApiModel):
    """A metric the user defines: an aggregate of one column (or '*' to count rows) with optional AND filters."""

    display_name: str = Field(..., min_length=1, max_length=DISPLAY_NAME_CHARS)
    table: str = Field(..., min_length=1, max_length=METRIC_COLUMN_CHARS)
    func: Literal["sum", "avg", "min", "max", "count", "count_distinct"]
    field_id: str = Field(..., min_length=1, max_length=METRIC_COLUMN_CHARS)
    filters: list[MetricFilterIn] = Field(default_factory=list, max_length=5)
    unit: str | None = Field(default=None, max_length=32)
    currency: str | None = Field(default=None, max_length=16)
    polarity: Polarity | None = None


class UpdateSemanticsRequest(StrictApiModel):
    expected_version: int = Field(..., ge=1)
    metrics: list[MetricDefinitionEdit] = Field(default_factory=list, max_length=200)
    remove_metric_ids: list[str] = Field(default_factory=list, max_length=200)
    add_metrics: list[NewMetricDefinition] = Field(default_factory=list, max_length=50)


class UpdateWorkspaceSettingsRequest(StrictApiModel):
    business_timezone: str = Field(..., min_length=1, max_length=64)


class UpdateRoutingRequest(StrictApiModel):
    expected_version: int = Field(..., ge=1)
    preset: RoutingPreset | None = None
    fallback_enabled: bool | None = None
    role_routes: dict[str, list[str]] | None = None
    hard_cost_ceiling_usd: Decimal | None = Field(default=None, gt=0)


class AnswerResultOnScreen(StrictApiModel):
    kind: Literal["answer_result"]
    run_id: RunReference = Field(..., max_length=64)
    evidence_id: str = Field(..., min_length=1, max_length=IDENTIFIER_CHARS)


class DashboardCardOnScreen(StrictApiModel):
    kind: Literal["dashboard_card"]
    card_id: str = Field(..., min_length=1, max_length=IDENTIFIER_CHARS)


OnScreen = Annotated[Union[AnswerResultOnScreen, DashboardCardOnScreen], Field(discriminator="kind")]


class AssumptionFlip(StrictApiModel):
    assumption_id: str = Field(..., min_length=1, max_length=IDENTIFIER_CHARS)
    choice: int = Field(..., ge=0, lt=MAX_ASSUMPTION_CHOICES)


class CreateRunRequest(StrictApiModel):
    question: str = Field(..., min_length=1, max_length=DEFAULT_GLOBAL_LIMITS.max_question_chars)
    mode: RunMode = RunMode.QUICK
    snapshot_id: str | None = None
    semantic_version_id: str | None = None
    execute_inline: bool = False
    background_async: bool = True
    follow_up_of: RunReference | None = Field(default=None, max_length=64)
    # The chart, table or dashboard card the person is asking about, so the analyst sees exactly what they see.
    about: OnScreen | None = None
    # Answer the question the run being followed up asked again, with one of its assumptions read another way.
    flip: AssumptionFlip | None = None

    @model_validator(mode="after")
    def _runs_somewhere(self) -> "CreateRunRequest":
        if not self.background_async and not self.execute_inline:
            raise ValueError("background_async can only be false when execute_inline is true; otherwise the run would never start")
        if self.flip is not None and self.follow_up_of is None:
            raise ValueError("flip changes an earlier answer, so follow_up_of must name it")
        return self


class AddRunMessageRequest(StrictApiModel):
    text: str = Field(..., min_length=1, max_length=DEFAULT_GLOBAL_LIMITS.max_question_chars)


class ClarifyRunRequest(StrictApiModel):
    revision: int = Field(..., ge=0)
    answer: str = Field(..., min_length=1, max_length=DEFAULT_GLOBAL_LIMITS.max_clarification_chars)


class CreatePinRequest(StrictApiModel):
    title: str = Field(..., min_length=1, max_length=DEFAULT_GLOBAL_LIMITS.max_pin_title_chars)
    question_text: str = Field(..., min_length=1, max_length=DEFAULT_GLOBAL_LIMITS.max_question_chars)
    run_id: str = Field(..., min_length=1, max_length=64)
    dashboard_id: str | None = Field(default=None, min_length=1, max_length=IDENTIFIER_CHARS)
    # The evidence behind one chart of the answer, to pin that chart alone.
    part: str | None = Field(default=None, min_length=1, max_length=IDENTIFIER_CHARS)


class SignInRequest(StrictApiModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=256)


class SetOpsSwitchRequest(StrictApiModel):
    paused: bool
    reason: str = Field(..., min_length=1, max_length=500)


class PinAlertRequest(StrictApiModel):
    # Flag the pin when its headline figure is above or below this value.
    direction: Literal["above", "below"]
    value: float


class UpdatePinRequest(StrictApiModel):
    # Every field is optional: send only what should change.
    title: str | None = Field(default=None, min_length=1, max_length=DEFAULT_GLOBAL_LIMITS.max_pin_title_chars)
    dashboard_id: str | None = Field(default=None, min_length=1, max_length=IDENTIFIER_CHARS)
    auto_refresh: bool | None = None
    schedule: Literal["off", "daily", "weekly"] | None = None
    alert: PinAlertRequest | None = None
    clear_alert: bool = False


class CreateDatasetNoteRequest(StrictApiModel):
    text: str = Field(..., min_length=3, max_length=DATASET_NOTE_CHARS)


class RefreshPinRequest(StrictApiModel):
    ask_again: bool = False


class ExecuteCardRequest(StrictApiModel):
    filters: list[FilterPredicateSchema] = Field(default_factory=list, max_length=10)


class CardCompareIn(StrictApiModel):
    mode: CompareMode
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def _baseline_names_its_days(self) -> "CardCompareIn":
        if self.mode != "baseline":
            return self
        if self.start is None or self.end is None:
            raise ValueError("Give the first and the last day to compare with")
        if self.start > self.end:
            raise ValueError("The first day to compare with comes after the last")
        return self


class UpdateCardRequest(StrictApiModel):
    dates: Literal["rolling", "fixed"] | None = None
    compare: CardCompareIn | None = None

    @model_validator(mode="after")
    def _changes_something(self) -> "UpdateCardRequest":
        if self.dates is None and self.compare is None:
            raise ValueError("Nothing to change")
        return self


class RefreshPinsRequest(StrictApiModel):
    # Omit to re-run every pin whose dataset has a newer approved version.
    pin_ids: list[str] | None = Field(default=None, max_length=200)


MAX_TABS = 12
MAX_SECTIONS = 60
MAX_ITEMS = 200
LayoutId = Annotated[str, _plain_id("", "_-", most=64)]


class PlaceIn(StrictApiModel):
    x: int = Field(..., ge=0, le=11)
    y: int = Field(..., ge=0, le=10_000)
    w: int = Field(..., ge=1, le=12)
    h: int = Field(..., ge=1, le=60)


class ItemLayoutsIn(StrictApiModel):
    lg: PlaceIn | None = None
    md: PlaceIn | None = None
    sm: PlaceIn | None = None

    @model_validator(mode="after")
    def _fits_the_grid(self) -> "ItemLayoutsIn":
        for breakpoint, columns in GRID_COLUMNS.items():
            place: PlaceIn | None = getattr(self, breakpoint)
            if place is not None and place.x + place.w > columns:
                raise ValueError(f"An item reaches past the last of {columns} columns")
        return self


class LayoutItemIn(StrictApiModel):
    item_id: LayoutId
    kind: Literal["card", "text"]
    pin_id: str | None = Field(default=None, min_length=1, max_length=IDENTIFIER_CHARS)
    text: str | None = Field(default=None, min_length=1, max_length=4_000)
    layouts: ItemLayoutsIn = Field(default_factory=ItemLayoutsIn)

    @model_validator(mode="after")
    def _shows_something(self) -> "LayoutItemIn":
        if (self.kind == "card") != (self.pin_id is not None) or (self.kind == "text") != (self.text is not None):
            raise ValueError("A card names its pin and a text item has its text")
        return self


class LayoutSectionIn(StrictApiModel):
    section_id: LayoutId
    title: str = Field(default="", max_length=DISPLAY_NAME_CHARS)
    collapsed: bool = False
    items: list[LayoutItemIn] = Field(default_factory=list, max_length=MAX_ITEMS)


class LayoutTabIn(StrictApiModel):
    tab_id: LayoutId
    name: str = Field(default="", max_length=60)
    sections: list[LayoutSectionIn] = Field(..., min_length=1, max_length=MAX_SECTIONS)


class LayoutIn(StrictApiModel):
    tabs: list[LayoutTabIn] = Field(..., min_length=1, max_length=MAX_TABS)

    @model_validator(mode="after")
    def _nothing_twice(self) -> "LayoutIn":
        sections = [section for tab in self.tabs for section in tab.sections]
        items = [item for section in sections for item in section.items]
        if len(items) > MAX_ITEMS:
            raise ValueError(f"A dashboard can have up to {MAX_ITEMS} items")
        pins = [item.pin_id for item in items if item.pin_id]
        for ids in ([t.tab_id for t in self.tabs], [s.section_id for s in sections], [i.item_id for i in items], pins):
            if len(set(ids)) < len(ids):
                raise ValueError("The same tab, section or item is in the layout twice")
        if len(self.tabs) > 1 and any(not tab.name.strip() for tab in self.tabs):
            raise ValueError("Every tab needs a name")
        return self

    def to_domain(self) -> Layout:
        return cast(Layout, self.model_dump(exclude_none=True))


class SaveLayoutRequest(StrictApiModel):
    # The version this layout was edited from. A newer one on the server means someone else saved in between.
    layout_version: int = Field(..., ge=1)
    layout: LayoutIn
    removed_pin_ids: list[str] = Field(default_factory=list, max_length=500)


class RestoreVersionRequest(StrictApiModel):
    layout_version: int = Field(..., ge=1)


def _clean_name(name: str) -> str:
    clean = " ".join(name.split())
    if not clean:
        raise ValueError("A dashboard needs a name")
    return clean


DashboardName = Annotated[str, Field(min_length=1, max_length=DISPLAY_NAME_CHARS), AfterValidator(_clean_name)]


def _clean_title(title: str) -> str:
    clean = " ".join(title.split())
    if not clean:
        raise ValueError("A card needs a title")
    return clean


class CardLookIn(StrictApiModel):
    title: Annotated[str, Field(min_length=1, max_length=DEFAULT_GLOBAL_LIMITS.max_pin_title_chars), AfterValidator(_clean_title)]
    chart: ChartStyle = "auto"


class DashboardDocumentIn(StrictApiModel):
    name: DashboardName
    description: str = Field(default="", max_length=500)
    layout: LayoutIn | None = None
    cards: dict[Annotated[str, Field(min_length=1, max_length=IDENTIFIER_CHARS)], CardLookIn] = Field(default_factory=dict, max_length=MAX_ITEMS)

    def to_domain(self) -> DashboardDocument:
        return {
            "name": self.name,
            "description": self.description,
            "layout": self.layout.to_domain() if self.layout else None,
            "cards": {pin_id: {"title": look.title, "chart": look.chart} for pin_id, look in self.cards.items()},
        }


def checked_document(candidate: Any) -> DashboardDocument:
    try:
        return DashboardDocumentIn.model_validate(candidate).to_domain()
    except PydanticValidationError as exc:
        problems = "; ".join(f"{'/'.join(str(part) for part in error['loc']) or 'the document'}: {error['msg']}" for error in exc.errors()[:5])
        raise DomainValidationError(
            f"The dashboard wouldn't be valid after these changes. {problems}", remediation="Read the dashboard again and change only what fits it."
        ) from exc


class PatchOperationIn(StrictApiModel):
    op: Literal["add", "remove", "replace", "move", "copy", "test"]
    path: str = Field(..., max_length=500)
    value: Any = None
    source: str | None = Field(default=None, alias="from", max_length=500)

    @model_validator(mode="after")
    def _complete(self) -> "PatchOperationIn":
        if self.op in ("add", "replace", "test") and "value" not in self.model_fields_set:
            raise ValueError(f"“{self.op}” needs a value")
        if self.op in ("move", "copy") and self.source is None:
            raise ValueError(f"“{self.op}” needs from")
        return self

    def to_domain(self) -> dict[str, Any]:
        operation: dict[str, Any] = {"op": self.op, "path": self.path}
        if self.op in ("add", "replace", "test"):
            operation["value"] = self.value
        if self.source is not None:
            operation["from"] = self.source
        return operation


class EditDashboardRequest(StrictApiModel):
    # The document version the changes were written against; a newer one means someone else changed it in between.
    version: int = Field(..., ge=1)
    operations: list[PatchOperationIn] = Field(..., min_length=1, max_length=100)
    summary: str = Field(default="", max_length=200)


class StepDashboardRequest(StrictApiModel):
    version: int = Field(..., ge=1)


class AnswerCardRequest(StrictApiModel):
    # One result of the answer: its evidence id, or evidence id, "/" and the column of a single figure.
    part: str = Field(..., min_length=1, max_length=IDENTIFIER_CHARS)
    title: str = Field(..., min_length=1, max_length=CARD_TITLE_CHARS)


class DashboardFromAnswerRequest(StrictApiModel):
    run_id: str = Field(..., min_length=1, max_length=IDENTIFIER_CHARS)
    cards: list[AnswerCardRequest] = Field(..., min_length=1, max_length=MAX_PROPOSED_CARDS)


class CreateDashboardRequest(StrictApiModel):
    name: DashboardName
    description: str = Field(default="", max_length=500)
    copy_of: str | None = Field(default=None, min_length=1, max_length=IDENTIFIER_CHARS)
    # The cards an answer proposed, as the person kept them in the preview.
    from_answer: DashboardFromAnswerRequest | None = None

    @model_validator(mode="after")
    def _one_source(self) -> "CreateDashboardRequest":
        if self.copy_of and self.from_answer:
            raise ValueError("Give copy_of or from_answer, not both")
        return self


class UpdateDashboardRequest(StrictApiModel):
    name: DashboardName | None = None
    description: str | None = Field(default=None, max_length=500)
    is_default: Literal[True] | None = None


class CreateExportRequest(StrictApiModel):
    format: Literal["csv", "html", "pdf", "docx"] = "html"
    run_id: str = ""
    card_id: str = ""
    summary_markdown: str = Field("", max_length=200_000)
    snapshot_id: str = ""
    semantic_version_id: str = ""


class SaveProviderKeyRequest(StrictApiModel):
    provider_id: ProviderId
    api_key: str = Field(..., min_length=1, max_length=512)
