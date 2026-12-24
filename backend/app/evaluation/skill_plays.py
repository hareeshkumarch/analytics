from typing import Any

from app.evaluation.play_parts import COMPLETED, Writer, between, cite, failure, headline, listing, one_of, query, raw, shown
from app.evaluation.players import Play, Results
from app.evaluation.skill_cases import QUESTIONS

LINE_REVENUE = {"alias": "revenue", "func": "sum", "field_id": "amount"}


def _asked(**ir: Any) -> Play:
    writer: Writer = ir.pop("writer")
    return Play((lambda results: [query(**ir)],), writer)


def _verdict(lead: str) -> Writer:
    def write(results: Results) -> str:
        if problem := failure(results):
            return problem
        found = results[-1]
        value, old, gap = (shown(found, column) for column in ("value", "baseline_value", "difference"))
        return f"{lead}: {raw(found, 'verdict')}. The average is {value} against {old}, a difference of **{gap}** {cite(found)}."

    return write


def _versions(version: str, measure: str, purpose: str, lead: str) -> Play:
    return _asked(
        operation="compare_groups",
        purpose=purpose,
        table_id="checkout_visits",
        group_field="checkout_version",
        groups=["old", version],
        entity_field="visitor_id",
        metric={"alias": measure, "func": "avg", "field_id": measure},
        writer=_verdict(lead),
    )


def _ads(results: Results) -> str:
    if problem := failure(results):
        return problem
    found = results[-1]
    return (
        f"They share a trend, nothing more: from one week to the next, changes in ad spend and signups correlate at **{shown(found, 'correlation')}** "
        f"{cite(found)}, although the plain values correlate at {shown(found, 'correlation_of_levels')} {cite(found)}."
    )


def _waits(lead: str) -> Writer:
    def write(results: Results) -> str:
        if problem := failure(results):
            return problem
        found = results[-1]
        return (
            f"{lead} **{shown(found, 'median')}** days {cite(found)}, with {shown(found, 'finished')} done and {shown(found, 'still_open')} still open "
            f"{cite(found)}. Looking only at finished ones would say {shown(found, 'median_finished')} days {cite(found)}."
        )

    return write


def _pair(results: Results) -> str:
    if problem := failure(results):
        return problem
    found = results[-1]
    row = next((n for n in range(len(found["rows"])) if raw(found, "item", n) == "descaler" and raw(found, "other_item", n) == "espresso machine"), None)
    if row is None:
        return "The two are never in the same order often enough to tell."
    return f"They are bought together **{shown(found, 'lift', row)}** times as often as chance would give {cite(found)}."


def _top_tenth(results: Results) -> str:
    if problem := failure(results):
        return problem
    found = results[-1]
    row = next(n for n in range(len(found["rows"])) if raw(found, "top_share", n) == 0.1)
    return f"The top tenth of customers brought in **{shown(found, 'share_of_total', row, percent=True)}** of 2025 revenue from completed orders {cite(found)}."


def _delay(results: Results) -> str:
    if problem := failure(results):
        return problem
    found = results[-1]
    row = next((n for n in range(len(found["rows"])) if raw(found, "strongest", n)), None)
    if row is None:
        return f"No delay shows a link between the two {cite(found)}."
    return (
        f"Yes: a week with more demos is followed by more contracts {shown(found, 'periods_later', row)} weeks later, and the changes correlate at "
        f"**{shown(found, 'correlation', row)}** {cite(found)}. That fits an effect, but does not prove one."
    )


def _held_equal(factor: str, level: str) -> Writer:
    def write(results: Results) -> str:
        if problem := failure(results):
            return problem
        found = results[-1]
        row = next(n for n in range(len(found["rows"])) if (raw(found, "factor", n), raw(found, "level", n)) == (factor, level))
        gap, plain = (shown(found, column, row, percent=True) for column in ("adjusted_difference", "plain_difference"))
        return f"With deal size held equal the win rate differs by **{gap}** {cite(found)}: {raw(found, 'verdict', row)}. The plain gap is {plain} {cite(found)}."

    return write


def _quotes(purpose: str, factor: str, level: str) -> Play:
    return _asked(
        operation="adjusted_effects",
        purpose=purpose,
        table_id="quotes",
        factors=[factor, "deal_size"],
        success=[{"field_id": "won", "op": "eq", "value": 1}],
        writer=_held_equal(factor, level),
    )


def _cycle(results: Results) -> str:
    if problem := failure(results):
        return problem
    found = results[-1]
    if raw(found, "verdict") != "real pattern":
        return f"No: once the growth is taken out, the days of the week differ no more than chance would give ({raw(found, 'verdict')}) {cite(found)}."
    top = max(range(len(found["rows"])), key=lambda n: raw(found, "effect", n))
    return (
        f"Yes, it is a real pattern {cite(found)}: {raw(found, 'part', top)} stands out at **{shown(found, 'effect', top)}** above the average day "
        f"{cite(found)}. A pattern in the past does not have to go on."
    )


def _worth(results: Results) -> str:
    if problem := failure(results):
        return problem
    found = results[-1]
    return f"By the end of the sixth month a customer has brought in **{shown(found, 'value_so_far', 5)}** on average {cite(found)}, going by those followed that long."


def skill_plays() -> dict[str, Play]:
    return {
        QUESTIONS["ab_share_of_visits"]: _versions(
            "new", "bought", "Share of each visitor's visits that end in a purchase, new checkout against old", "Counting each visitor once"
        ),
        QUESTIONS["ab_seconds"]: _versions("new", "checkout_seconds", "Average checkout time per visitor, new version against old", "On checkout time"),
        QUESTIONS["ab_too_few"]: _versions("express", "checkout_seconds", "Average checkout time per visitor, express against old", "For the express version"),
        QUESTIONS["spurious_ads"]: _asked(
            operation="correlation",
            purpose="Whether weekly ad spend and signups move together",
            table_id="weekly_growth",
            date_field="week_start",
            grain="week",
            metrics=[{"alias": name, "func": "sum", "field_id": name} for name in ("ad_spend", "signups")],
            writer=_ads,
        ),
        QUESTIONS["top_customers"]: _asked(
            operation="concentration",
            purpose="Share of 2025 revenue from completed orders by the largest customers",
            table_id="orders",
            entity_field="customer_id",
            metric=LINE_REVENUE,
            filters=[one_of("status", COMPLETED), *between("order_date", "2025-01-01", "2025-12-31")],
            writer=_top_tenth,
        ),
        QUESTIONS["segments"]: _asked(
            operation="rfm_segments",
            purpose="Customers by how recently, how often and how much they bought",
            table_id="order_lines",
            entity_field="customer_id",
            date_field="ordered_on",
            order_field="order_id",
            metric=LINE_REVENUE,
            writer=listing("Scoring every customer against the others, the segment", "segment", "entities"),
        ),
        QUESTIONS["pair"]: _asked(
            operation="bought_together",
            purpose="Products bought in the same order more often than chance",
            table_id="order_lines",
            basket_field="order_id",
            item_field="product",
            writer=_pair,
        ),
        QUESTIONS["repairs"]: _asked(
            operation="time_between",
            purpose="Days from opening to closing a repair job, open ones included",
            table_id="repair_jobs",
            between="dates",
            date_field="opened_on",
            end_date_field="closed_on",
            writer=_waits("Half of all repair jobs are closed within"),
        ),
        QUESTIONS["second_order"]: _asked(
            operation="time_between",
            purpose="Days from the first to the second order, customers without a second one included",
            table_id="order_lines",
            between="first_two",
            date_field="ordered_on",
            entity_field="customer_id",
            order_field="order_id",
            writer=_waits("Half of the customers have placed a second order within"),
        ),
        QUESTIONS["new_and_lost"]: _asked(
            operation="new_vs_returning",
            purpose="New customers and customers lost per month, February to April 2026",
            table_id="order_lines",
            entity_field="customer_id",
            date_field="ordered_on",
            grain="month",
            starting_from="2026-02-01",
            starting_to="2026-04-30",
            writer=listing("Counting first purchases over the whole history, new customers in the month starting", "period", "new"),
        ),
        QUESTIONS["more_chat"]: _asked(
            operation="what_if",
            purpose="First-contact resolution rate with half as many chat tickets again",
            table_id="support_tickets",
            metric={"alias": "resolved", "func": "sum", "field_id": "resolved_first_contact"},
            per={"func": "count", "field_id": "*"},
            dimension_field="channel",
            changes=[{"driver": "volume", "value": "chat", "percent": 50}],
            writer=headline("The overall first-contact resolution rate would be", "scenario_rate", ", if chat keeps resolving at its present rate.", percent=True),
        ),
        QUESTIONS["same_month"]: _asked(
            operation="trend",
            purpose="Order line revenue per month from April 2026 against the same month of 2025",
            table_id="order_lines",
            date_field="ordered_on",
            metric=LINE_REVENUE,
            grain="month",
            window=1,
            compare_year=True,
            starting_from="2026-04-01",
            writer=listing("June 2026 is compared with the same days of June 2025. A year earlier, the month a year before", "period", "year_ago"),
        ),
        QUESTIONS["late_contracts"]: _asked(
            operation="correlation",
            purpose="Whether contracts signed follow product demos some weeks later",
            table_id="sales_weeks",
            date_field="week_start",
            grain="week",
            metrics=[{"alias": name, "func": "sum", "field_id": name} for name in ("product_demos", "contracts_signed")],
            max_delay=8,
            writer=_delay,
        ),
        QUESTIONS["discount"]: _quotes("Win rate with and without a discount, deal size held equal", "discounted", "yes"),
        QUESTIONS["partners"]: _quotes("Win rate through partners against direct, deal size held equal", "sold_through", "partner"),
        QUESTIONS["buys_per_visit"]: _asked(
            operation="compare_groups",
            purpose="Purchases per visit, new checkout against old, each visitor counted once",
            table_id="checkout_visits",
            group_field="checkout_version",
            groups=["old", "new"],
            entity_field="visitor_id",
            metric={"alias": "purchases", "func": "sum", "field_id": "bought"},
            per={"func": "count", "field_id": "*"},
            writer=_verdict("Purchases per visit, new against old"),
        ),
        QUESTIONS["two_changes"]: _asked(
            operation="what_if",
            purpose="2025 revenue from completed orders with web orders up 10% and North prices down 5%, together",
            table_id="orders",
            metric=LINE_REVENUE,
            filters=[one_of("status", COMPLETED), *between("order_date", "2025-01-01", "2025-12-31")],
            changes=[
                {"driver": "volume", "field_id": "channel", "value": "web", "percent": 10},
                {"driver": "rate", "field_id": "region", "value": "North", "percent": -5},
            ],
            writer=headline("With both changes together, 2025 revenue from completed orders would have been", "scenario"),
        ),
        QUESTIONS["six_months"]: _asked(
            operation="lifetime_value",
            purpose="What a customer brings in over the first six months",
            table_id="order_lines",
            entity_field="customer_id",
            date_field="ordered_on",
            metric=LINE_REVENUE,
            periods=6,
            writer=_worth,
        ),
        QUESTIONS["busy_days"]: _asked(
            operation="season_pattern",
            purpose="Whether shop footfall has a real weekly pattern",
            table_id="shop_footfall",
            date_field="day",
            metric={"alias": "visitors", "func": "sum", "field_id": "visitors"},
            cycle="day_of_week",
            writer=_cycle,
        ),
        QUESTIONS["weekday_revenue"]: _asked(
            operation="season_pattern",
            purpose="Whether order-line revenue has a weekly pattern once growth is taken out",
            table_id="order_lines",
            date_field="ordered_on",
            metric=LINE_REVENUE,
            cycle="day_of_week",
            writer=_cycle,
        ),
    }
