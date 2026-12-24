from app.domain.query_ir import SUPPORTED_KEYS

COMMON_PARAMETERS = "filters, limit, purpose, period, and lookups and distinct_rows where table_id is used"
_EVERYWHERE = frozenset({"lookups", "distinct_rows"})

OPERATIONS: dict[str, str] = {
    "aggregate": "how much, how many, which is largest: metrics grouped by columns.",
    "detail": "which records: raw rows.",
    "compare_periods": (
        "how one metric differs between two date ranges; an empty range is 0 for sum and count, and calculate gives the change. "
        "For why it changed use explain_change."
    ),
    "contribution_breakdown": "what each value of a dimension adds to a total, largest first, with share as a fraction of the total over every value.",
    "distribution": "how the values of a column spread: for a numeric column a histogram with `buckets` bins plus min/max/avg/count; for other columns min/max/count/distinct count.",
    "reconciliation_lookup": (
        "whether two tables agree: joins them on a key and compares amount totals, largest variance first, with mismatched_keys and keys_compared "
        "counted over every key; each filter applies to whichever table has that column."
    ),
    "trend": (
        "how a metric moves over time: every day, week, month, quarter or year from the first to the last (a period with no rows is 0 for sum and count, "
        "null otherwise), with its moving average over `window` periods, the change from the period before, growth as a fraction of the size of the period "
        "before (0.18 means +18%) and, for sum and count, running_total from the first period on; when there are more periods than fit, the most recent are "
        "kept, or with starting_from the first ones from that date. compare_year adds the same period a year earlier (year_ago, change_on_year, growth_on_year), cut to the same days while the last period is "
        "not over (complete false)."
    ),
    "percentiles": "the median (0.5) or other percentiles of a numeric column, overall or per group.",
    "forecast": (
        "what comes next: the metric per period like trend, then `horizon` periods ahead with lower and upper bounds (95%), the method picked by testing each "
        "on the latest periods, and its backtest_error (mean absolute error as a share of the values)."
    ),
    "anomalies": (
        "which periods stand out: the metric per period with the value expected from the 12 periods before, how many standard deviations it lies away (score) "
        "and unusual when that is 3 or more; the first 6 periods have too little history."
    ),
    "outliers": "which single values are extreme: how many values of a numeric column lie beyond 1.5 interquartile ranges, with the bounds.",
    "cohort_retention": (
        "whether people who started together come back: groups each entity_field value (a customer, a user) by the period of its first row, then for that period "
        "and each of the next `periods` periods counts how many of them have a row again: one line per cohort and period_number (0 is the first period), with "
        "cohort_size, active_count and retention as a fraction of cohort_size (0.4 means 40%); periods not reached yet are left out."
    ),
    "funnel": (
        "how many get through steps in order: counts the entity_field values that reach each of `steps`, values of step_field. An entity reaches a step at its "
        "earliest row of that step on or after the time it reached the step before, and within `within_days` of its first step when that is set. One line per "
        "step with entities, conversion_from_start and conversion_from_previous as fractions (0.25 means 25%)."
    ),
    "compare_groups": (
        "whether a difference between groups is real or could be chance, as in an A/B test or 'do partner orders really get refunded more?': compares groups of "
        "group_field with the first of `groups`, on an average (metric) or on how often something holds (success), with a 95% range and a verdict. Set "
        "entity_field whenever one person or account can have several rows, because their rows are not independent. For each person's own rate, such as the share "
        "of their visits with a sale, take the avg of the 0/1 column as metric."
    ),
    "correlation": (
        "whether two to five measures move together, as in 'do more visits go with more sales?': one point per period (date_field and grain; compares the "
        "changes from one to the next, so a shared trend is no link), per entity_field value, or per row. max_delay looks for a delayed effect, as in 'does ad "
        "spend bring signups some weeks later?', and covers the same period too. Not for the reason behind one "
        "change (explain_change)."
    ),
    "concentration": "how much of a total rests on the largest few, as in 'what share comes from the top 10% of customers?', and how many make up 80%.",
    "rfm_segments": "which kinds of customers there are: scores each entity_field value on how recently, how often and how much it bought, and sorts them into six segments.",
    "bought_together": "which items go together: pairs of item_field values found in the same basket_field value (an order, or a customer), ranked by how far they beat chance. Leave the items unfiltered, because all baskets set what chance would give.",
    "time_between": (
        "how long something takes, counting the ones still waiting. between dates: from date_field to end_date_field of the same row (opened to closed). "
        "next: from each row of an entity to its next (time between orders). first_two: from the first to the second, so it says when customers come back at all. steps: from an entity's first row of "
        "steps[0] to its next row of steps[1]."
    ),
    "new_vs_returning": (
        "how many customers are new, returning, back after a gap or lost in each period, and, with a metric, how much of it comes from new ones. For following one "
        "starting group over time use cohort_retention."
    ),
    "what_if": (
        "what a total would be if a driver changed, as in 'what if web orders grew 10% and the price fell 5%?': the total is volume times rate, per value of "
        "dimension_field; everything else stays as it is. Changes in different columns, such as web orders up 10% and prices in the North down 5%, go in one "
        "call with field_id on each change, never in two calls added up, because the rows both touch would be counted wrong."
    ),
    "adjusted_effects": (
        "how much each of several factors matters while the others are held equal, as in 'is chat still better once severity is the same?' or 'which matters "
        "most for order value: region, channel or discount?'. Use it instead of compare_groups when something else may set the groups apart."
    ),
    "lifetime_value": (
        "what a customer is worth: the average total per entity_field value after 1, 2, 3 and more periods since its own first row, counting each only for as "
        "long as it has been followed, as in 'what does a customer bring in over the first year?'; group_by compares kinds of customers."
    ),
    "season_pattern": (
        "whether a repeating pattern over the week or the year is real or only noise, as in 'do we sell more on weekends?' or 'is there a yearly pattern in "
        "tickets?'. It takes out the trend first and tests the cycle against chance. Use it instead of reading a trend chart by eye."
    ),
}

OPERATION_CHOICE = "Pick it by the question asked. " + " ".join(f"{name}: {answers}" for name, answers in OPERATIONS.items())
PARAMETER_LIST = "\n".join(f"- {name}: {', '.join(sorted(keys - _EVERYWHERE, key=lambda key: (key != 'table_id', key)))}" for name, keys in SUPPORTED_KEYS.items())


def used_by(parameter: str) -> str:
    return ", ".join(name for name, keys in SUPPORTED_KEYS.items() if parameter in keys)
