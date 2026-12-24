from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.application.ports.providers import ToolDefinition
from app.application.services.dashboard_desk import EDIT_DASHBOARD_TOOL, READ_DASHBOARD_TOOL
from app.application.services.query_guide import COMMON_PARAMETERS, OPERATION_CHOICE, OPERATIONS, PARAMETER_LIST, used_by
from app.domain.limits import (
    ASSUMPTION_TOPICS,
    CARD_TITLE_CHARS,
    DATASET_NOTE_CHARS,
    DEFAULT_GLOBAL_LIMITS,
    DEFAULT_MIN_SHARE,
    DISPLAY_NAME_CHARS,
    MAX_ASSUMPTION_CHOICES,
    MAX_ASSUMPTIONS,
    MAX_EXPLAIN_DIMENSIONS,
    MAX_MIN_SHARE,
    MAX_PROPOSED_CARDS,
)
from app.domain.periods import TIME_FRAME_KINDS, TIME_FRAME_UNITS
from app.domain.polarity import POLARITIES
from app.domain.query_ir import (
    MAX_BUCKETS,
    MAX_COHORT_PERIODS,
    MAX_FUNNEL_STEPS,
    MAX_FUNNEL_WINDOW_DAYS,
    MAX_FORECAST_HORIZON,
)
from app.domain.query_parts import (
    MAX_LOOKUPS,
    MAX_PERIOD_COUNT,
    AggregateFunction,
    FilterOperator,
)
from app.domain.skill_ir import (
    BETWEEN,
    CYCLES,
    DEFAULT_LIFETIME_PERIODS,
    DEFAULT_MIN_BASKETS,
    DEFAULT_TOP_SHARES,
    DRIVERS,
    MAX_COMPARED_GROUPS,
    MAX_CORRELATED,
    MAX_DELAY,
    MAX_FACTORS,
    MAX_LIFETIME_PERIODS,
    MAX_SCENARIO_CHANGES,
    MAX_TOP_SHARES,
    MIN_FACTORS,
    TIME_UNITS,
)

MAX_ROWS_TO_MODEL = 50

_STRING_LIST = {"type": "array", "items": {"type": "string"}}
_METRIC = {
    "type": "object",
    "description": "Either metric_id (an approved metric) or func and field_id.",
    "properties": {
        "alias": {
            "type": "string",
            "description": "Output column name for the result, e.g. total_amount.",
        },
        "metric_id": {
            "type": "string",
            "description": "An approved metric's metric_id: computed exactly as approved, including its filters.",
        },
        "func": {"type": "string", "enum": [f.value for f in AggregateFunction]},
        "field_id": {
            "type": "string",
            "description": "Column to aggregate; '*' with count counts rows.",
        },
        "polarity": {
            "type": "string",
            "enum": list(POLARITIES),
            "description": (
                "Whether a rise in this figure, with these filters, is good news for the business: revenue "
                "higher_is_better, refunded orders or delivery days lower_is_better, temperature neutral."
            ),
        },
    },
    "required": ["alias"],
}

_CONDITION = {
    "type": "object",
    "properties": {
        "field_id": {"type": "string"},
        "op": {"type": "string", "enum": [o.value for o in FilterOperator]},
        "value": {
            "anyOf": [
                {"type": "string"},
                {"type": "number"},
                {"type": "boolean"},
                {"type": "array", "items": {"type": "string"}},
            ],
            "description": "Omit for is_null / is_not_null; a list for 'in'. On a date column a date-only value means that whole day.",
        },
    },
    "required": ["field_id", "op"],
}

RUN_QUERY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "operation": {
            "type": "string",
            "enum": list(OPERATIONS),
            "description": OPERATION_CHOICE,
        },
        "purpose": {"type": "string", "description": "One sentence: what this query is for."},
        "period": {
            "type": "object",
            "description": (
                "Set whenever the question limits the dates, so a dashboard card made from this answer keeps meaning the "
                "same dates. kind relative: the words move with today (last month, the past 30 days, this year so far, "
                "yesterday, the quarter to date). kind fixed: the words name dates on the calendar (March 2026, Q1, 2025, "
                "since 1 June). unit and count say how it was named: last 3 months is month and 3, yesterday is day and 1."
            ),
            "properties": {
                "kind": {"type": "string", "enum": list(TIME_FRAME_KINDS)},
                "unit": {"type": "string", "enum": list(TIME_FRAME_UNITS)},
                "count": {"type": "integer", "minimum": 1, "maximum": MAX_PERIOD_COUNT},
                "column": {
                    "type": "string",
                    "description": "Only when the dates are limited through a column that is not a date, such as a year or month number.",
                },
            },
            "required": ["kind"],
        },
        "table_id": {"type": "string", "description": "Table name, as the dataset lists it."},
        "distinct_rows": {
            "type": "boolean",
            "description": (
                "Count each row of table_id once when the table holds exact copies of a row (the dataset says how many): "
                "set it when a copy is the same record twice, as from a double export. Not for reconciliation_lookup."
            ),
        },
        "lookups": {
            "type": "array",
            "maxItems": MAX_LOOKUPS,
            "description": (
                "Bring in columns of other tables, matched row by row: on is a column of table_id, key the matching column "
                "of the other table, whose values must be unique. Name a looked-up column as table.column anywhere a column "
                "goes (group_by, filters, metrics). Every row of table_id is kept once, so totals stay the same; rows with no "
                "match group under null. Not for reconciliation_lookup."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "table_id": {"type": "string"},
                    "on": {"type": "string"},
                    "key": {"type": "string"},
                },
                "required": ["table_id", "on", "key"],
            },
        },
        "metrics": {
            "type": "array",
            "items": _METRIC,
            "description": f"{used_by('metrics')}. For correlation the 2 to {MAX_CORRELATED} measures to compare; per row each uses func avg.",
        },
        "metric": {
            **_METRIC,
            "description": (
                f"{used_by('metric')}. A sum or count for concentration, rfm_segments, new_vs_returning, lifetime_value and what_if; for compare_groups and adjusted_effects an avg, "
                "or with entity_field what to work out for each entity first (sum is its total spend)."
            ),
        },
        "horizon": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_FORECAST_HORIZON,
            "description": "forecast only: periods ahead.",
        },
        "entity_field": {
            "type": "string",
            "description": f"{used_by('entity_field')}: the column that names who or what is followed or ranked, such as customer_id. Not for time_between with between dates.",
        },
        "periods": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_LIFETIME_PERIODS,
            "description": (
                f"cohort_retention: periods after the first to follow, up to {MAX_COHORT_PERIODS}; default 6. "
                f"lifetime_value: periods since the first row to add up; default {DEFAULT_LIFETIME_PERIODS}."
            ),
        },
        "cohorts_from": {
            "type": "string",
            "description": (
                "cohort_retention only: ISO date; keep only cohorts whose first period starts on or after it. Use this, "
                "not a date filter, to pick cohorts: a date filter hides earlier rows, so a returning customer looks new."
            ),
        },
        "cohorts_to": {
            "type": "string",
            "description": "cohort_retention only: ISO date; keep only cohorts whose first period is on or before it.",
        },
        "step_field": {
            "type": "string",
            "description": "funnel, and time_between steps: the column whose values name the steps, such as event_type.",
        },
        "steps": {
            **_STRING_LIST,
            "minItems": 2,
            "maxItems": MAX_FUNNEL_STEPS,
            "description": "Values of step_field in the order they must happen, such as [\"view\", \"purchase\"]: 2 or more for funnel, exactly 2 for time_between steps.",
        },
        "within_days": {
            "type": "integer",
            "minimum": 0,
            "maximum": MAX_FUNNEL_WINDOW_DAYS,
            "description": "funnel only: count a later step only when it happens within this many days of the entity's first step; 0 or unset sets no limit.",
        },
        "group_by": {
            **_STRING_LIST,
            "description": f"{used_by('group_by')} (one column for outliers, time_between and lifetime_value).",
        },
        "select_fields": {**_STRING_LIST, "description": "detail only."},
        "filters": {"type": "array", "items": _CONDITION},
        "order_by": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field_id": {
                        "type": "string",
                        "description": "A metric alias or group_by column.",
                    },
                    "direction": {"type": "string", "enum": ["asc", "desc"]},
                },
                "required": ["field_id"],
            },
        },
        "date_field": {
            "type": "string",
            "description": (
                f"{used_by('date_field')}. For time_between dates it is the start. A text column is read as ISO dates, honouring any time zone offset; "
                "unreadable_dates then counts the rows whose date could not be read, which are left out."
            ),
        },
        "grain": {
            "type": "string",
            "enum": ["day", "week", "month", "quarter", "year"],
            "description": f"{used_by('grain')} (default month, day for anomalies); cohort_retention and correlation take no year, lifetime_value no day.",
        },
        "window": {
            "type": "integer",
            "description": "trend only: periods in the moving average, 1-24; default 3.",
        },
        "percentiles": {
            "type": "array",
            "items": {"type": "number"},
            "description": "percentiles only: up to 5 values between 0 and 1; default [0.25, 0.5, 0.75, 0.9].",
        },
        "current_start": {
            "type": "string",
            "description": "ISO date, compare_periods only: the first day included.",
        },
        "current_end": {
            "type": "string",
            "description": "ISO date, compare_periods only: the last day included (March ends 2026-03-31).",
        },
        "previous_start": {
            "type": "string",
            "description": "ISO date, compare_periods only: the first day included.",
        },
        "previous_end": {
            "type": "string",
            "description": "ISO date, compare_periods only: the last day included.",
        },
        "dimension_field": {"type": "string", "description": "contribution_breakdown, and what_if: the column that splits the total."},
        "field_id": {"type": "string", "description": "distribution, percentiles and outliers."},
        "buckets": {"type": "integer", "description": f"distribution only, 1-{MAX_BUCKETS}."},
        "group_field": {"type": "string", "description": "compare_groups only: the column that says which group a row belongs to."},
        "groups": {
            **_STRING_LIST,
            "minItems": 2,
            "maxItems": MAX_COMPARED_GROUPS,
            "description": "compare_groups only: values of group_field, first the one to compare against (the old version, the usual channel).",
        },
        "success": {
            "type": "array",
            "items": _CONDITION,
            "description": (
                "compare_groups and adjusted_effects, instead of metric: the conditions that make a row count as a yes, such as status in [\"refunded\"]; the share of yes "
                "is compared. With entity_field an entity is a yes when any of its rows is. Conditions that pick the rows to look at go in filters."
            ),
        },
        "factors": {
            **_STRING_LIST,
            "minItems": MIN_FACTORS,
            "maxItems": MAX_FACTORS,
            "description": (
                f"adjusted_effects only: the {MIN_FACTORS} to {MAX_FACTORS} columns to weigh against each other, the one asked about and those that may be behind its "
                "effect; a numeric column with many values is cut into five bands."
            ),
        },
        "max_delay": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_DELAY,
            "description": (
                "correlation only, with date_field and exactly two metrics: the most periods the second metric may follow the first by; "
                "put the one that may act first."
            ),
        },
        "top_shares": {
            "type": "array",
            "items": {"type": "number"},
            "description": f"concentration only: up to {MAX_TOP_SHARES} fractions, 0.1 for the top 10%; default {list(DEFAULT_TOP_SHARES)}.",
        },
        "order_field": {
            "type": "string",
            "description": (
                "rfm_segments and time_between next or first_two: the column that names one order, needed when an order has several rows, so its lines "
                "count as one purchase."
            ),
        },
        "as_of": {"type": "string", "description": "rfm_segments only: ISO date to score on; default the newest date in the rows, which is what to use unless asked."},
        "basket_field": {"type": "string", "description": "bought_together only: the column that names a basket, such as order_id."},
        "item_field": {"type": "string", "description": "bought_together only: the column that names an item or category in it."},
        "min_baskets": {
            "type": "integer",
            "minimum": 1,
            "description": f"bought_together only: leave out pairs found in fewer baskets; default {DEFAULT_MIN_BASKETS}.",
        },
        "between": {"type": "string", "enum": list(BETWEEN), "description": "time_between only: what is timed, see operation."},
        "end_date_field": {"type": "string", "description": "time_between dates only: the column with the end; empty means still open."},
        "unit": {"type": "string", "enum": list(TIME_UNITS), "description": "time_between only: day (default) or hour."},
        "starting_from": {
            "type": "string",
            "description": (
                f"{used_by('starting_from')}: ISO date; show only periods, or for time_between and lifetime_value only starts, on or after it. Use this, not a filter on "
                "date_field: a date filter hides the history these need, and is rejected. For trend, earlier periods still feed the moving average and the year comparison."
            ),
        },
        "starting_to": {"type": "string", "description": f"{used_by('starting_to')}: ISO date; show only periods or starts on or before it."},
        "compare_year": {"type": "boolean", "description": "trend only: compare each period with the same one a year earlier."},
        "cycle": {
            "type": "string",
            "enum": list(CYCLES),
            "description": "season_pattern only: the repeating cycle to test, day_of_week (default), month_of_year or quarter_of_year.",
        },
        "per": {
            "type": "object",
            "description": "what_if and compare_groups: what the metric is divided by to get its rate, such as sum of visits. For what_if set it when the question is about the rate, as a count of * for a rate per row: the chart then draws the rate, not the total. For compare_groups set it, with entity_field and a sum or count metric, to test a ratio of two totals such as revenue per session, counting each entity once.",
            "properties": {"func": {"type": "string", "enum": ["sum", "count"]}, "field_id": {"type": "string"}},
            "required": ["func", "field_id"],
        },
        "changes": {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_SCENARIO_CHANGES,
            "description": "what_if only: the changes to try, all applied together.",
            "items": {
                "type": "object",
                "properties": {
                    "driver": {"type": "string", "enum": list(DRIVERS), "description": "volume: how many (orders, visits). rate: how much for each (price, conversion)."},
                    "percent": {"type": "number", "description": "10 for 10% more, -5 for 5% less."},
                    "value": {"type": "string", "description": "The value it is about; leave it out to change all of them."},
                    "field_id": {
                        "type": "string",
                        "description": "The column that holds value, when it is not dimension_field. Changes can name different columns, such as web orders up and prices in the North down, and are worked out together in the rows they share.",
                    },
                },
                "required": ["driver", "percent"],
            },
        },
        "left_table_id": {"type": "string", "description": "reconciliation_lookup only."},
        "right_table_id": {"type": "string", "description": "reconciliation_lookup only."},
        "left_key": {"type": "string", "description": "reconciliation_lookup only."},
        "right_key": {"type": "string", "description": "reconciliation_lookup only."},
        "left_amount_field": {"type": "string", "description": "reconciliation_lookup only."},
        "right_amount_field": {"type": "string", "description": "reconciliation_lookup only."},
        "limit": {"type": "integer", "description": "Maximum rows, 1-1000."},
    },
    "required": ["operation", "purpose"],
}

INSPECT_SCHEMA_TOOL = ToolDefinition(
    name="inspect_schema",
    description=(
        "List the tables in the dataset snapshot bound to this run, with column names, types, row counts and "
        "any approved metric definitions. Call this before writing queries. Pass table_id to see one table "
        "when the full schema is too large."
    ),
    parameters_schema={
        "type": "object",
        "properties": {"table_id": {"type": "string", "description": "Only describe this table."}},
    },
    strict=False,
)

RUN_QUERY_TOOL = ToolDefinition(
    name="run_query_ir",
    description=(
        "Run a read-only, typed query against the bound dataset snapshot and get the result rows plus an "
        "evidence_id. Use only the table and column names the dataset lists. Raw SQL is not accepted. "
        "Values of individual records (detail queries, a grouping or filter that picks out single people or orders) "
        "are withheld from you by the data policy; the person still sees them through placeholders, as the result's note explains.\n"
        f"Each operation accepts only its own parameters, plus {COMMON_PARAMETERS}; anything else is rejected:\n{PARAMETER_LIST}\n"
        "sum and avg need a numeric column. count counts the rows where field_id is not null; field_id '*' counts all rows.\n"
        "When an approved metric fits, use it instead of func and field_id: "
        '{"alias": "net_sales", "metric_id": "<metric_id>"}. It is computed exactly as approved, including its filters; '
        "set table_id to the metric's table, and put metrics with different filters in separate queries.\n"
        "Example, revenue by region, largest first: "
        '{"operation": "aggregate", "purpose": "Revenue by region", "table_id": "orders", '
        '"metrics": [{"alias": "revenue", "func": "sum", "field_id": "amount"}], "group_by": ["region"], '
        '"order_by": [{"field_id": "revenue", "direction": "desc"}]}\n'
        "Example, this March against last March: "
        '{"operation": "compare_periods", "purpose": "March revenue year on year", "table_id": "orders", '
        '"date_field": "order_date", "metric": {"alias": "revenue", "func": "sum", "field_id": "amount"}, '
        '"current_start": "2026-03-01", "current_end": "2026-03-31", "previous_start": "2025-03-01", "previous_end": "2025-03-31", '
        '"period": {"kind": "fixed", "unit": "month", "count": 1}}\n'
        "compare_periods start and end dates are both inclusive: a date-only end covers that whole day.\n"
        "Example, monthly revenue with a 3-month moving average and month-on-month growth: "
        '{"operation": "trend", "purpose": "Monthly revenue trend", "table_id": "orders", "date_field": "order_date", '
        '"metric": {"alias": "revenue", "func": "sum", "field_id": "amount"}, "grain": "month", "window": 3}\n'
        "Example, revenue by customer segment when segment lives in another table: "
        '{"operation": "aggregate", "purpose": "Revenue by customer segment", "table_id": "orders", '
        '"lookups": [{"table_id": "customers", "on": "customer_id", "key": "customer_id"}], '
        '"metrics": [{"alias": "revenue", "func": "sum", "field_id": "amount"}], "group_by": ["customers.segment"]}\n'
        "Example, whether the new checkout converts more visitors than the old one: "
        '{"operation": "compare_groups", "purpose": "Conversion of the new checkout against the old", "table_id": "visits", '
        '"group_field": "checkout", "groups": ["old", "new"], "entity_field": "visitor_id", '
        '"success": [{"field_id": "event", "op": "eq", "value": "purchase"}]}'
    ),
    parameters_schema=RUN_QUERY_SCHEMA,
    strict=False,
)


CALCULATE_TOOL = ToolDefinition(
    name="calculate",
    description=(
        "Compute a figure from values already returned by run_query_ir, so derived numbers are traceable. "
        "operation is sum, difference (a - b), ratio (a / b), percent_change ((a - b) / |b| * 100, a = current, "
        "b = baseline, so a loss shrinking from -100 to -50 is +50) or convert (a / b where b is how many of a's units make one "
        "of the new unit, such as rupees per US dollar: the result is still an amount, so converted amounts can be summed). Each value names an evidence_id, a 0-based row in that result and a column, "
        'or is a fixed number: {"days": {"start", "end"}} counts the calendar days from start to end inclusive (February 2026 is 28), '
        'and {"number", "label"} is any other fixed number with what it is, such as 7 days in a week. Average per day in February: '
        "ratio of February's total and its days. Returns a new evidence_id to cite. Never do arithmetic in text instead."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "operation": {
                "type": "string",
                "enum": ["sum", "difference", "ratio", "percent_change", "convert"],
            },
            "purpose": {"type": "string"},
            "values": {
                "type": "array",
                "minItems": 1,
                "maxItems": 50,
                "items": {
                    "type": "object",
                    "properties": {
                        "evidence_id": {"type": "string"},
                        "row": {"type": "integer", "minimum": 0},
                        "column": {"type": "string"},
                        "days": {
                            "type": "object",
                            "properties": {"start": {"type": "string"}, "end": {"type": "string"}},
                            "required": ["start", "end"],
                        },
                        "number": {"type": "number"},
                        "label": {"type": "string"},
                    },
                    "description": "A result cell (evidence_id, row, column), or a fixed number (days, or number with label).",
                },
            },
        },
        "required": ["operation", "values", "purpose"],
    },
    strict=False,
)
ASK_USER_TOOL = ToolDefinition(
    name="ask_user",
    description=(
        "Put one short question to the person and wait for the reply. Only for a question with two readings that give "
        "clearly different figures, when neither the data, the notes nor the conversation settles it."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "One question, in the person's language, that names the readings to choose from.",
            }
        },
        "required": ["question"],
    },
    strict=False,
)
REMEMBER_TOOL = ToolDefinition(
    name="remember",
    description=(
        "Keep a rule, definition or correction the person gave about this data so every later question applies it, "
        "in this conversation and in new ones: which rows to leave out, what a column or term means, which figure "
        "to use. Only for what the person says should hold from now on, never for a filter they want for one "
        "question or something you worked out. The person sees what you kept and can undo it."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "note": {
                "type": "string",
                "description": (
                    f"The rule as one sentence that stands alone, in the person's language, naming the columns and "
                    f"values it is about (at most {DATASET_NOTE_CHARS} characters)."
                ),
            }
        },
        "required": ["note"],
    },
    strict=False,
)
PROPOSE_DASHBOARD_TOOL = ToolDefinition(
    name="propose_dashboard",
    description=(
        "Lay out a dashboard the person asked for, from results of this run: run the queries for each card first, "
        "then name them here. A card is one result: a one-row result shows as a figure (name its column), a longer "
        "one as a chart or table. The person sees a preview and decides whether to create it; nothing is saved by "
        "this call. Calling it again replaces the earlier proposal."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": f"The dashboard's name, at most {DISPLAY_NAME_CHARS} characters.",
            },
            "cards": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_PROPOSED_CARDS,
                "description": "In the order they should appear: the headline figures first.",
                "items": {
                    "type": "object",
                    "properties": {
                        "evidence_id": {
                            "type": "string",
                            "description": "A result of run_query_ir or calculate in this run.",
                        },
                        "title": {
                            "type": "string",
                            "description": f"What the card shows, at most {CARD_TITLE_CHARS} characters.",
                        },
                        "column": {
                            "type": "string",
                            "description": "One-row results only: the value to show as the figure.",
                        },
                    },
                    "required": ["evidence_id", "title"],
                },
            },
        },
        "required": ["name", "cards"],
    },
    strict=False,
)
EXPLAIN_KEYS = frozenset(
    {
        "table_id",
        "date_field",
        "metric",
        "current_start",
        "current_end",
        "previous_start",
        "previous_end",
        "filters",
        "period",
        "purpose",
    }
)
EXPLAIN_CHANGE_TOOL = ToolDefinition(
    name="explain_change",
    description=(
        "Explain why a figure changed between two periods, computed in code. For each column in dimensions the change is "
        "split across its values: a ratio or average into mix (values gaining or losing share) and rate (the figure moving "
        "inside each value); a sum or count into volume (more or fewer rows) and rate (more or less per row). Values that "
        "moved more than their size explains are ranked as drivers, each column is marked as explaining the change or "
        "ruled out, and values too small to judge are pooled. metric: sum, count, avg or metric_id. For a rate built from "
        "two columns set per to what it is divided by (metric sum of converted, per count of visits). Dates are inclusive "
        "ISO dates; filters and period as in run_query_ir. Returns an evidence_id to cite."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "purpose": {"type": "string"},
            "table_id": {"type": "string"},
            "date_field": {"type": "string"},
            "metric": {
                "type": "object",
                "description": "As in run_query_ir: alias with func and field_id, or metric_id.",
            },
            "per": {
                "type": "object",
                "properties": {
                    "func": {"type": "string", "enum": ["sum", "count"]},
                    "field_id": {"type": "string"},
                },
            },
            "dimensions": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_EXPLAIN_DIMENSIONS,
                "items": {"type": "string"},
            },
            "current_start": {"type": "string"},
            "current_end": {"type": "string"},
            "previous_start": {"type": "string"},
            "previous_end": {"type": "string"},
            "filters": {"type": "array", "items": {"type": "object"}},
            "period": {"type": "object"},
            "min_share": {
                "type": "number",
                "minimum": 0,
                "maximum": MAX_MIN_SHARE,
                "description": f"Values below this share of the rows in both periods are pooled; default {DEFAULT_MIN_SHARE}.",
            },
        },
        "required": [
            "purpose",
            "table_id",
            "date_field",
            "metric",
            "dimensions",
            "current_start",
            "current_end",
            "previous_start",
            "previous_end",
        ],
    },
    strict=False,
)
STATE_ASSUMPTIONS_TOOL = ToolDefinition(
    name="state_assumptions",
    description=(
        "Show the person the readings you chose where the question left room, so they can flip one and get the answer "
        "again: about is period (which dates), rows (which rows count), definition (what a measure means) or grain (level "
        "of detail). Only readings that change the figures. Call it once your results are in; a new call replaces the list."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "assumptions": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_ASSUMPTIONS,
                "items": {
                    "type": "object",
                    "properties": {
                        "about": {"type": "string", "enum": list(ASSUMPTION_TOPICS)},
                        "assumed": {
                            "type": "string",
                            "description": "The reading you took, a short phrase in the person's language.",
                        },
                        "alternatives": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": MAX_ASSUMPTION_CHOICES,
                            "items": {"type": "string"},
                            "description": "Other readings the person may have meant, each a short phrase to tap.",
                        },
                        "evidence_ids": {
                            "type": "array",
                            "minItems": 1,
                            "items": {"type": "string"},
                            "description": "Results that rest on it.",
                        },
                    },
                    "required": ["about", "assumed", "alternatives", "evidence_ids"],
                },
            }
        },
        "required": ["assumptions"],
    },
    strict=False,
)
QUERY_TOOLS = (RUN_QUERY_TOOL, CALCULATE_TOOL, EXPLAIN_CHANGE_TOOL)
PAIRWISE_OPERATIONS = ("difference", "ratio", "percent_change", "convert")
CALCULATED_PREFIX = "calculate_"
MAX_CALCULATE_REFS = 50
MAX_CONSTANT_DAYS = 3660
MAX_CONSTANT_LABEL = 80
PAIRWISE_REFS = 2


class ToolEffect(str, Enum):
    READ = "read"
    COMPUTE = "compute"
    WRITE = "write"


@dataclass(frozen=True, slots=True)
class ToolSpec:
    definition: ToolDefinition
    version: str
    effect: ToolEffect
    timeout_seconds: int
    max_inline_rows: int
    max_inline_bytes: int
    max_argument_bytes: int = 16_384


_INLINE_BYTES = DEFAULT_GLOBAL_LIMITS.max_model_tool_result_bytes
TOOL_SPECS: dict[str, ToolSpec] = {
    spec.definition.name: spec
    for spec in (
        ToolSpec(INSPECT_SCHEMA_TOOL, "1", ToolEffect.READ, 5, 0, _INLINE_BYTES),
        ToolSpec(
            RUN_QUERY_TOOL,
            "1",
            ToolEffect.READ,
            DEFAULT_GLOBAL_LIMITS.query_timeout_seconds,
            MAX_ROWS_TO_MODEL,
            _INLINE_BYTES,
        ),
        ToolSpec(CALCULATE_TOOL, "1", ToolEffect.COMPUTE, 5, 1, _INLINE_BYTES),
        ToolSpec(
            EXPLAIN_CHANGE_TOOL,
            "1",
            ToolEffect.READ,
            DEFAULT_GLOBAL_LIMITS.query_timeout_seconds,
            MAX_ROWS_TO_MODEL,
            _INLINE_BYTES,
        ),
        ToolSpec(
            PROPOSE_DASHBOARD_TOOL,
            "1",
            ToolEffect.COMPUTE,
            5,
            0,
            _INLINE_BYTES,
            max_argument_bytes=8_192,
        ),
        ToolSpec(
            REMEMBER_TOOL,
            "1",
            ToolEffect.WRITE,
            5,
            0,
            _INLINE_BYTES,
            max_argument_bytes=2_048,
        ),
        ToolSpec(
            READ_DASHBOARD_TOOL,
            "1",
            ToolEffect.READ,
            5,
            0,
            _INLINE_BYTES,
            max_argument_bytes=512,
        ),
        ToolSpec(
            EDIT_DASHBOARD_TOOL,
            "1",
            ToolEffect.WRITE,
            5,
            0,
            _INLINE_BYTES,
            max_argument_bytes=16_384,
        ),
        ToolSpec(
            STATE_ASSUMPTIONS_TOOL,
            "1",
            ToolEffect.COMPUTE,
            5,
            0,
            _INLINE_BYTES,
            max_argument_bytes=4_096,
        ),
    )
}
