from dataclasses import dataclass

from app.domain.query_ir import QueryIR
from app.domain.skill_ir import CompareGroupsQueryIR, TimeBetweenQueryIR, WhatIfQueryIR

ALIAS = "{alias}"


@dataclass(frozen=True, slots=True)
class SkillFacts:
    keys: tuple[str, ...]
    assumes: str
    reads: str
    money: tuple[str, ...] = ()
    percent: tuple[str, ...] = ()
    additive: tuple[str, ...] = ()
    ranked: bool = False


SKILLS: dict[str, SkillFacts] = {
    "compare_groups": SkillFacts(
        keys=("group_value",),
        money=("value", "baseline_value", "difference", "lower", "upper"),
        percent=("relative_difference",),
        assumes=(
            "The difference is judged with 95% confidence, stricter when several groups are compared at once. It says the groups differ, "
            "not why: unless people were assigned at random, something else may set the groups apart."
        ),
        reads=(
            "One line per group against baseline_group: value and baseline_value are the averages (or rates), difference is value minus "
            "baseline_value with its 95% range lower to upper, size how many rows or entities stand behind each. verdict is the finding: "
            "'real difference', 'no clear difference' (not proof that they are equal), 'too little data' or 'values never vary'. Report the "
            "verdict with the size of the difference and its range, and with size_needed per group when nothing is clear."
        ),
    ),
    "correlation": SkillFacts(
        keys=("measure", "other_measure"),
        assumes=(
            "Moving together does not show that one causes the other. Over time the changes from one period to the next are compared, "
            "because two figures that both grow look linked when they are not."
        ),
        reads=(
            "One line per pair: correlation runs from -1 to 1 with its 95% range lower to upper. With date_field it compares the changes "
            "between neighbouring finished periods, and correlation_of_levels is the plain correlation of the values, which a shared trend "
            "inflates. rank_correlation ignores how extreme values are. Report verdict, and never word it as a cause."
        ),
    ),
    "concentration": SkillFacts(
        keys=("top_share",),
        money=(ALIAS, "total", "without_entity"),
        percent=("top_share", "share_of_total"),
        assumes="Only names with at least one matching row are ranked; the ones without any are not counted.",
        reads=(
            "One line per top_share (0.1 is the top 10%): the entities that make it up, what they add up to and their share_of_total. The lines are "
            "nested, so never add them up. entities_for_80_percent is the fewest entities that reach 80% of the total."
        ),
    ),
    "rfm_segments": SkillFacts(
        keys=("segment",),
        money=("average_per_entity", ALIAS),
        percent=("share_of_entities", "share_of_total"),
        additive=("entities", ALIAS),
        assumes=(
            "Each buyer is scored 1 to 5 against the others on how recently, how often and how much they bought. Recent means a recency score of 4 or 5, "
            "slowing down 3, gone quiet 1 or 2; big buyers score at least 8 of 10 on how often and how much together."
        ),
        reads=(
            "One line per segment, the scores being relative to the other entities on the day as_of. Name what sets a segment apart from its averages; "
            "segments without entities are left out."
        ),
    ),
    "bought_together": SkillFacts(
        keys=("item", "other_item"),
        percent=("share_of_item_baskets", "share_of_other_baskets"),
        ranked=True,
        assumes=(
            "Items that sell a lot turn up together anyway, so pairs are ranked by how far they beat chance, at the low end of a 99.7% range. "
            "It does not show that one sale causes the other."
        ),
        reads=(
            "One line per pair, strongest first. lift is baskets_together over expected_by_chance: 1 is chance, 2 is twice as often; lift_low is its careful "
            "low end. share_of_item_baskets is the part of baskets with item that also hold other_item. Lead with lift, not with the most frequent pair."
        ),
    ),
    "time_between": SkillFacts(
        keys=(),
        assumes="The ones still waiting count for the time they have waited so far; leaving them out would make it look faster than it is.",
        reads=(
            "p25, median, p75 and p90 are the time by which that share is done, counting the still_open ones up to observed_until; blank means that share has "
            "not been reached yet. median_finished and average_finished look only at finished ones and run too fast while many are open, so lead with median."
        ),
    ),
    "new_vs_returning": SkillFacts(
        keys=("period",),
        money=(f"{ALIAS}_from_new", f"{ALIAS}_from_earlier"),
        percent=("lost_share",),
        additive=("new", f"{ALIAS}_from_new", f"{ALIAS}_from_earlier"),
        assumes="New means the first time in this data. Lost means active in the period before and not in this one, and some of them come back later.",
        reads=(
            "One line per period: active is new plus returning (also active the period before) plus came_back (seen earlier, but not the period before). lost were "
            "active the period before and not now, lost_share as a part of those. A period with complete false is not over, and the one with first_in_data true "
            "has no history, so its new count means nothing."
        ),
    ),
    "what_if": SkillFacts(
        keys=(),
        money=("baseline", "scenario", "change", "baseline_rate", "scenario_rate"),
        percent=("growth",),
        assumes=(
            "This is arithmetic, not a prediction: everything that was not changed stays as it was, so it leaves out reactions such as fewer orders "
            "after a price rise."
        ),
        reads=(
            "(all) is the whole, then one line per value of dimension_field. baseline and scenario are volume times rate: volume counts the rows, or sums per, and "
            "rate is the amount for each of them. The rate of (all) also moves when the mix does."
        ),
    ),
}

PERCENT_COLUMNS: dict[str, tuple[str, ...]] = {
    "contribution_breakdown": ("share",),
    "trend": ("growth", "growth_on_year"),
    "cohort_retention": ("retention",),
    "funnel": ("conversion_from_start", "conversion_from_previous"),
    **{operation: facts.percent for operation, facts in SKILLS.items()},
}
RATE_COLUMNS = ("value", "baseline_value", "difference", "lower", "upper")


def percent_columns(ir: QueryIR) -> tuple[str, ...]:
    rates = RATE_COLUMNS if isinstance(ir, CompareGroupsQueryIR) and ir.success else ()
    return (*PERCENT_COLUMNS.get(ir.operation, ()), *rates)


def named(columns: tuple[str, ...], alias: str) -> list[str]:
    return [column.replace(ALIAS, alias) for column in columns]


def key_columns(ir: QueryIR) -> tuple[str, ...]:
    if isinstance(ir, TimeBetweenQueryIR):
        return ir.group_by
    if isinstance(ir, WhatIfQueryIR):
        return (ir.dimension_field or "part",)
    return SKILLS[ir.operation].keys
