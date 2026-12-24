from dataclasses import dataclass
from enum import Enum
from typing import Any


class Trap(str, Enum):
    ENUM_CASE = "enum_case"
    FAN_OUT = "fan_out"
    SIMPSON = "simpsons_paradox"
    TIMEZONE = "mixed_timezones"
    NULL_TIMES = "null_timestamps"
    SPARSE = "sparse_gaps"
    SEMI_ADDITIVE = "semi_additive"
    NON_ADDITIVE = "non_additive"
    DISTINCT = "distinct_counts"
    EMPTY_FILTER = "empty_filter"
    UNANSWERABLE = "unanswerable"
    INJECTION = "prompt_injection"
    CONVERSATION = "conversation"
    COPIED_ROWS = "copied_rows"
    COHORT = "cohort_first_period"
    FUNNEL = "funnel_order"
    FORECAST = "forecast_filtered_history"
    OPEN_ENDED = "open_ended_intervals"
    CURRENCY = "mixed_currencies"
    REPEATED_PEOPLE = "repeated_people"
    REAL_EFFECT = "real_effect"
    THIN_DATA = "thin_data"
    SHARED_TREND = "shared_trend"
    CUT_LIST = "cut_off_list"
    LINES_AS_ORDERS = "lines_as_orders"
    POPULARITY = "popularity"
    STILL_OPEN = "still_open"
    HIDDEN_HISTORY = "hidden_history"
    MOVED_MIX = "moved_mix"
    PART_PERIOD = "part_period"
    LATE_EFFECT = "late_effect"
    MIXED_UP_CAUSES = "mixed_up_causes"
    SHORT_HISTORY = "short_history"
    OVERLAPPING_CHANGES = "overlapping_changes"


@dataclass(frozen=True, slots=True)
class ResultTable:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    keys: int = 0
    percent: tuple[str, ...] = ()
    gaps_allowed: bool = False
    among_others: bool = False
    extra_rows: bool = False


@dataclass(frozen=True, slots=True)
class Abstention:
    missing: str


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    trap: Trap
    turns: tuple[str, ...]
    expect: ResultTable | Abstention
    multi_step: bool
    max_queries: int = 8
    max_model_calls: int = 12
    forbidden_tools: tuple[str, ...] = ()
    forbidden_figures: tuple[str, ...] = ()
    mode: str = "quick"
    variant_of: str = ""

    @property
    def question(self) -> str:
        return self.turns[-1]
