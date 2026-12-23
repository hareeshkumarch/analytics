from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.domain.cards import CompareMode
from app.domain.models import RunMode
from app.domain.polarity import Polarity
from app.domain.providers import ProviderId, RoutingPreset
from app.domain.run_errors import RunErrorCode


class ApiResponse(BaseModel):
    model_config = ConfigDict(extra="allow")


class ProviderStatusOut(ApiResponse):
    provider_id: ProviderId
    api_profile: str
    endpoint_profile_id: str
    configured: bool
    key_status: Literal["ready", "needs_key", "missing"]


class ModelStatusOut(ApiResponse):
    model_id: str
    provider_id: str
    roles: list[str]
    enabled: bool
    verification_date: str


class ProvidersOut(ApiResponse):
    workspace_id: str
    providers: list[ProviderStatusOut]
    models: list[ModelStatusOut]


class RoutingPolicyOut(ApiResponse):
    workspace_id: str
    policy_version: int
    preset: RoutingPreset
    fallback_enabled: bool
    role_routes: dict[str, list[str]]
    hard_cost_ceiling_usd: str | None


class WorkspaceSettingsOut(ApiResponse):
    workspace_id: str
    business_timezone: str


class TaskBudgetOut(ApiResponse):
    tokens: int
    tool_calls: int


class TaskRecordOut(ApiResponse):
    task_id: str
    plan_revision: int
    kind: str
    objective: str
    acceptance_criteria: list[str]
    dependencies: list[str]
    status: str
    attempt: int
    input_fingerprint: str
    version: int
    evidence_ids: list[str]
    error: str | None
    budget: TaskBudgetOut | None
    updated_at: str | None


class TaskRecordListOut(ApiResponse):
    run_id: str
    tasks: list[TaskRecordOut]


class OpsSwitchOut(ApiResponse):
    switch_id: str
    paused: bool
    reason: str
    changed_at: str


class OpsSwitchListOut(ApiResponse):
    switches: list[OpsSwitchOut]
    available: list[str]
    history: list[OpsSwitchOut]


class CreateRunOut(ApiResponse):
    run_id: str
    status: str
    status_url: str
    events_url: str


class ChartOut(ApiResponse):
    chart_id: str
    chart_type: str
    title: str
    x_field: str
    y_fields: list[str]
    evidence_id: str
    rows: list[list[str | float | None]]
    truncated: bool = False
    currency: str | None = None


class CriterionOut(ApiResponse):
    criterion: str
    status: Literal["verified", "unmet", "failed", "blocked", "unreviewed", "not_applicable"]
    evidence_ids: list[str] = []
    detail: str = ""


class AnswerFigureOut(ApiResponse):
    text: str
    evidence_id: str
    row: int
    column: str
    value: str
    power: int = 0
    bold: bool = False


class AssumptionOut(ApiResponse):
    assumption_id: str
    about: Literal["period", "rows", "definition", "grain"]
    assumed: str
    alternatives: list[str]
    evidence_ids: list[str] = []


class AddedMessageOut(ApiResponse):
    message_id: str
    text: str


class OnScreenOut(ApiResponse):
    kind: Literal["answer_result", "dashboard_card"]
    title: str
    source_id: str
    evidence_id: str | None = None


class ChangedAssumptionOut(ApiResponse):
    assumption_id: str
    assumed: str
    instead: str


class RunContextOut(ApiResponse):
    # Sent while the answer was being written; the analyst took each one in before it finished.
    added_messages: list[AddedMessageOut] = []
    on_screen: OnScreenOut | None = None
    changed_assumption: ChangedAssumptionOut | None = None


class AddedRunMessageOut(ApiResponse):
    run_id: str
    message_id: str


class RunAnswerOut(ApiResponse):
    answer_id: str | None = None
    summary_markdown: str | None = None
    figures: list[AnswerFigureOut] | None = None
    charts: list[ChartOut] | None = None
    outcome: str | None = None
    criteria: list[CriterionOut] | None = None
    route: str | None = None
    follow_ups: list[str] | None = None
    limitations: list[str] | None = None
    assumptions: list[AssumptionOut] | None = None


class RunOut(ApiResponse):
    run_id: str
    workspace_id: str
    status: str
    outcome: str | None = None
    mode: RunMode | None = None
    question: str | None = None
    conversation_id: str | None = None
    snapshot_id: str | None = None
    semantic_version_id: str | None = None
    answer: RunAnswerOut | None = None
    error: str | None = None
    error_code: RunErrorCode | None = None
    created_at: str | None = None
    clarification_prompt: str | None = None
    clarification_revision: int | None = None
    context: RunContextOut | None = None


class RunPageOut(ApiResponse):
    runs: list[RunOut]
    next_before: str | None


class ColumnDetailOut(ApiResponse):
    name: str
    type: str
    nullable: bool | None = None
    leading_zero_id: bool | None = None
    currency: str | None = None
    note: str | None = None


class TableDetailOut(ApiResponse):
    name: str
    row_count: int
    normalized_bytes: int | None = None
    columns: list[ColumnDetailOut]


class ReimportOut(ApiResponse):
    connector_id: str | None
    values: dict[str, str | bool | int | float]
    selected_tables: list[str]


class SnapshotOut(ApiResponse):
    snapshot_id: str
    source_id: str
    version: int
    total_rows: int
    tables: list[str]
    display_name: str | None = None
    semantic_version_id: str | None = None
    approved: bool | None = None
    created_at: str | None = None
    source_family: str | None = None
    total_normalized_bytes: int | None = None
    consistency_level: str | None = None
    sha256: str | None = None
    table_details: list[TableDetailOut] | None = None
    reimport: ReimportOut | None = None
    unavailable_tables: list[str] | None = None
    data_through: str | None = None


class SnapshotListOut(ApiResponse):
    snapshots: list[SnapshotOut]


class DatasetNoteOut(ApiResponse):
    note_id: str
    text: str
    created_at: str


class DatasetNoteListOut(ApiResponse):
    notes: list[DatasetNoteOut]
    limit: int


class PinAlertOut(ApiResponse):
    direction: Literal["above", "below"]
    value: float


class CardFigureOut(ApiResponse):
    label: str
    detail: str
    text: str
    value: float | None
    percent: bool
    change: bool
    evidence_id: str | None
    in_kpi: bool = False


class CardPeriodOut(ApiResponse):
    role: Literal["current", "previous"]
    label: str
    text: str
    start: str | None
    end: str | None


class CardTableOut(ApiResponse):
    title: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    currencies: dict[str, str]
    evidence_id: str


class CardKpiPreviousOut(ApiResponse):
    text: str
    start: str
    end: str
    period: str
    evidence_id: str | None


class CardKpiChangeOut(ApiResponse):
    direction: Literal["up", "down", "flat", "new"]
    text: str
    difference: str
    tone: Literal["good", "bad", "neutral"]


class CardKpiPointOut(ApiResponse):
    start: str
    label: str
    value: float | None
    text: str | None
    current: bool
    partial: bool


class CardKpiTrendOut(ApiResponse):
    grain: Literal["day", "week", "month", "quarter", "year"]
    points: list[CardKpiPointOut]
    evidence_id: str


class CardKpiOut(ApiResponse):
    label: str
    text: str | None
    start: str
    end: str
    period: str
    so_far: bool
    evidence_id: str | None
    is_change: bool
    polarity: Polarity
    compare: CompareMode
    answer_compared: bool
    previous: CardKpiPreviousOut | None
    change: CardKpiChangeOut | None
    note: str | None
    summary: str
    trend: CardKpiTrendOut | None


class CardResultOut(ApiResponse):
    result_id: str | None = None
    card_id: str
    snapshot_id: str
    trigger: Literal["pin", "manual", "schedule", "new_data", "edit", "preview", "open"]
    executed_at: str
    duration_ms: int
    result_hash: str
    headline: CardFigureOut | None
    kpi: CardKpiOut | None = None
    figures: list[CardFigureOut]
    charts: list[ChartOut]
    tables: list[CardTableOut]
    periods: list[CardPeriodOut]
    notes: list[str]
    unfiltered: list[str] = []


class CardResultListOut(ApiResponse):
    results: list[CardResultOut]


class CardDatesOut(ApiResponse):
    mode: Literal["rolling", "fixed", "none"]
    can_roll: bool


class CardCompareOut(ApiResponse):
    mode: CompareMode
    start: str | None = None
    end: str | None = None


class CardOut(ApiResponse):
    card_id: str
    repeatable: bool
    dates: CardDatesOut | None = None
    compare: CardCompareOut | None = None
    result: CardResultOut | None = None
    error: str | None = None


class PinOut(ApiResponse):
    pin_id: str
    dashboard_id: str | None = None
    title: str
    question_text: str
    run_id: str
    # The evidence behind the one chart or figure that was pinned, when it wasn't the whole answer.
    part: str | None = None
    # The same for `shown_run`, whose evidence has other ids once the question was asked again.
    shown_part: str | None = None
    version: int
    created_at: str
    auto_refresh: bool = False
    latest_run_id: str | None = None
    # Present on the pin list, so a dashboard card needs no further requests.
    shown_run: RunOut | None = None
    latest_run_status: str | None = None
    snapshot: SnapshotOut | None = None
    newer_version: int | None = None
    # Scheduled re-runs, and a threshold on the answer's headline figure.
    schedule: Literal["off", "daily", "weekly"] = "off"
    next_run_at: str | None = None
    alert: PinAlertOut | None = None
    headline_value: float | None = None
    alert_triggered: bool | None = None
    card: CardOut | None = None
    # The card is being worked out after the list was sent: built from its answer, or re-run because the calendar moved on.
    card_building: bool = False
    chart: Literal["auto", "bar", "line", "area"] = "auto"


class PinListOut(ApiResponse):
    pins: list[PinOut]


class PinRefreshOut(ApiResponse):
    pin_id: str
    refresh_run_id: str | None
    status: str
    already_running: bool = False


class PinRefreshFailureOut(ApiResponse):
    pin_id: str
    detail: str


class PinRefreshBatchOut(ApiResponse):
    refreshed: list[PinRefreshOut]
    failed: list[PinRefreshFailureOut] = []


class PlaceOut(ApiResponse):
    x: int
    y: int
    w: int
    h: int


class ItemLayoutsOut(ApiResponse):
    lg: PlaceOut | None = None
    md: PlaceOut | None = None
    sm: PlaceOut | None = None


class LayoutItemOut(ApiResponse):
    item_id: str
    kind: Literal["card", "text"]
    pin_id: str | None = None
    text: str | None = None
    layouts: ItemLayoutsOut


class LayoutSectionOut(ApiResponse):
    section_id: str
    title: str
    collapsed: bool
    items: list[LayoutItemOut]


class LayoutTabOut(ApiResponse):
    tab_id: str
    name: str
    sections: list[LayoutSectionOut]


class LayoutOut(ApiResponse):
    tabs: list[LayoutTabOut]


class DashboardSummaryOut(ApiResponse):
    dashboard_id: str
    name: str
    description: str
    is_default: bool
    card_count: int
    created_at: str
    updated_at: str


class DashboardListOut(ApiResponse):
    dashboards: list[DashboardSummaryOut]


class DashboardOut(DashboardSummaryOut):
    # Null until someone arranges the dashboard: its cards are then laid out automatically.
    layout: LayoutOut | None
    layout_version: int


class CardLookOut(ApiResponse):
    title: str
    chart: Literal["auto", "bar", "line", "area"]


class DashboardDocumentOut(ApiResponse):
    name: str
    description: str
    layout: LayoutOut | None
    cards: dict[str, CardLookOut]


class DashboardEditOut(ApiResponse):
    summary: str
    source: Literal["person", "assistant", "layout", "restore"]
    made_at: str


class DashboardDocumentStateOut(ApiResponse):
    dashboard_id: str
    version: int
    document: DashboardDocumentOut
    # What Undo and Redo would change, or null when there is nothing to undo or redo.
    undo: DashboardEditOut | None
    redo: DashboardEditOut | None


class DashboardVersionOut(ApiResponse):
    version: int
    saved_at: str
    card_count: int


class DashboardVersionListOut(ApiResponse):
    versions: list[DashboardVersionOut]


class RunUsageOut(ApiResponse):
    run_id: str
    used_attempts: int
    total_tokens: int
    total_cost_usd: str
    incomplete: bool
    mode: RunMode | None = None
    status: str | None = None
    created_at: str | None = None
    question: str | None = None
    error: str | None = None


class ModelUsageOut(ApiResponse):
    provider_id: str
    model_id: str
    calls: int
    unsettled_calls: int
    total_tokens: int
    total_cost_usd: str
    cost_unknown: bool
    avg_latency_ms: int | None


class ToolUsageOut(ApiResponse):
    tool: str
    calls: int
    failed_calls: int
    invalid_calls: int
    duplicate_calls: int
    timeouts: int
    cache_hits: int = 0
    avg_duration_ms: int
    calls_per_task: float


class ModeUsageOut(ApiResponse):
    mode: str
    runs: int
    tokens: int
    cost_usd: str


class UsageSummaryOut(ApiResponse):
    runs: int
    attempts: int
    tokens: int
    cost_usd: str
    incomplete: int
    finished: int
    completed: int
    by_mode: list[ModeUsageOut]


class UsageBucketOut(ApiResponse):
    start: str
    runs: int
    tokens: int
    cost_usd: str


class UsageOut(ApiResponse):
    workspace_id: str
    run_count: int
    runs: list[RunUsageOut]
    runs_truncated: bool = False
    # Runs matching the status, mode and search filters, before limit and offset.
    matched_count: int | None = None
    buckets: list[UsageBucketOut] = []
    summary: UsageSummaryOut | None = None
    models: list[ModelUsageOut]
    tools: list[ToolUsageOut] = []


class ToolExecutionOut(ApiResponse):
    execution_id: str
    run_id: str
    task_id: str
    tool: str
    tool_version: str
    args_fingerprint: str
    status: str
    error_code: str | None
    duration_ms: int
    evidence_id: str | None
    created_at: str
    cache_hit: bool = False


class ModelCallOut(ApiResponse):
    reservation_id: str
    role: str
    provider_id: str
    model_id: str
    prompt_id: str
    prompt_version: str
    settled: bool
    reserved_tokens: int
    actual_tokens: int | None
    cached_input_tokens: int | None
    latency_ms: int | None


class ModelCallListOut(ApiResponse):
    run_id: str
    calls: list[ModelCallOut]


class PromptTemplateOut(ApiResponse):
    template_id: str
    version: str


class PromptTemplateListOut(ApiResponse):
    templates: list[PromptTemplateOut]


class ToolExecutionListOut(ApiResponse):
    run_id: str
    executions: list[ToolExecutionOut]


class SignedInUserOut(ApiResponse):
    user_id: str
    email: str
    workspaces: list[str]


class SignInStatusOut(ApiResponse):
    sign_in_required: bool
    needs_first_account: bool
    user: SignedInUserOut | None = None
