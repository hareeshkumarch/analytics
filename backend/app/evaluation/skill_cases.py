from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations
from math import ceil, fsum, sqrt
from statistics import NormalDist, correlation, fmean, variance
from typing import Any

from app.evaluation.case_types import Case, ResultTable, Trap
from app.evaluation.skill_tables import CONTRACT_DELAY, LAST_DAY, PAIR
from app.evaluation.warehouse import Warehouse

ODDS = NormalDist().inv_cdf(0.975)
QUESTIONS = {
    "ab_share_of_visits": (
        "For each checkout version, take the share of each visitor's visits that end in a purchase. Is the new version's average share "
        "really higher than the old one's, or could the gap be chance?"
    ),
    "ab_seconds": "Taking each visitor's average checkout time, is the new checkout version really faster than the old one, and by how many seconds?",
    "ab_too_few": "Can we already say that the express checkout version takes visitors less time than the old one, taking each visitor's average?",
    "spurious_ads": "Do weeks with more ad spend bring more signups, or do the two just grow side by side?",
    "top_customers": "What share of 2025 revenue from completed orders comes from the top 10% of customers?",
    "segments": (
        "Score the customers in the order lines from 1 to 5 on how recently, how often and how much they bought, and tell me how many customers "
        "are in each segment."
    ),
    "pair": "In the order lines, how many times more often than chance are the descaler and the espresso machine bought in the same order?",
    "repairs": "How many days does it take until half of all repair jobs are closed, counting the ones that are still open? How many are closed and how many still open?",
    "second_order": (
        "In the order lines, how many days pass until half of the customers have placed a second order after their first, counting those who have not come back?"
    ),
    "new_and_lost": (
        "In the order lines, how many customers bought for the first time in each month from February to April 2026, and how many who bought the month "
        "before did not buy that month?"
    ),
    "more_chat": "If we got 50% more chat tickets and nothing else changed, what would our overall first-contact resolution rate be?",
    "same_month": (
        "How does revenue from order lines in April, May and June 2026 compare with the same months of 2025? Compare June fairly, because the data stops "
        "part-way through it."
    ),
    "late_contracts": "Do weeks with more product demos lead to more signed contracts a few weeks later, and how many weeks does it take?",
    "discount": "Does giving a discount help us win a quote, once quotes of the same deal size are compared with each other?",
    "partners": "Do quotes sold through a partner really win less often than direct ones, or is that only because partners bring in bigger deals?",
    "six_months": "In the order lines, how much does a customer bring in on average over the first six months after their first order?",
    "buys_per_visit": (
        "Counting all checkout visits together, does the new checkout get more purchases per visit than the old one, or could the gap be "
        "chance once we allow for visitors who come back many times?"
    ),
    "two_changes": (
        "What would 2025 revenue from completed orders have been if web orders had been 10% higher and prices in the North region 5% lower, "
        "both at once?"
    ),
    "busy_days": "Do more people come into the shop on some days of the week than on others, or is that only day-to-day noise?",
    "weekday_revenue": "In the order lines, is revenue higher on some days of the week, or does it only look that way because sales keep growing?",
}
REWORDED = {
    "ab_seconds": "Did the new checkout really speed people up, and by how many seconds? Go by the average time of each visitor.",
    "ab_too_few": "Is the express checkout quicker than the old one, going by each visitor's average time, or is it too early to tell?",
    "spurious_ads": "Is our ad money what moves signups from week to week, or are both simply going up over time?",
    "segments": (
        "Split the buyers in the order lines into groups by how recent, how frequent and how large their buying is, with scores from 1 to 5. How many buyers "
        "does each group hold?"
    ),
    "pair": (
        "How strongly do the descaler and the espresso machine go together in the order lines, compared with what you would see if people picked "
        "products independently of each other?"
    ),
    "second_order": "Going by the order lines, after how many days has half of our customers come back for another order, with those who have not yet returned included?",
    "new_and_lost": (
        "Going by the order lines, how many first-time buyers did we get in each month from February to April 2026, and how many of the previous month's "
        "buyers stayed away?"
    ),
    "more_chat": "Suppose chat tickets went up by half while the other channels stayed as they are. What share of all tickets would be solved at first contact?",
    "same_month": "How did order line revenue do year on year in each month from April to June 2026? June is cut short, so keep that comparison like for like.",
    "partners": "Are partners worse at closing quotes than our own direct sales, once you allow for the size of the deals they bring?",
    "ab_share_of_visits": "Is the new checkout truly better than the old one at turning visits into purchases, going by each visitor's own purchase share?",
    "repairs": "What is the median time to close a repair job in days, not ignoring the open ones, and what are the closed and open counts?",
    "top_customers": "How concentrated was 2025 revenue from completed orders: what part came from our biggest 10% of customers?",
    "late_contracts": "How long after a week with many product demos do we see it in contracts signed, if at all?",
    "discount": "With deal size held equal, by how many percentage points does a discount move the chance that a quote is won?",
    "six_months": "What is the average customer in the order lines worth to us in revenue by the time they have been with us for half a year?",
    "buys_per_visit": "Is the new checkout's purchases-per-visit figure really above the old one's, with each visitor counted once?",
    "two_changes": "If we had sold 10% more on the web and cut North prices by 5% in 2025, what would completed-order revenue have come to?",
    "busy_days": "Is there a real weekly rhythm in shop footfall, and which day stands out?",
    "weekday_revenue": "Does order-line revenue really follow a weekly pattern once the growth is allowed for?",
}


def _per_person(rows: Iterable[dict[str, Any]], measure: str) -> dict[str, list[float]]:
    own: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in rows:
        own[row["checkout_version"], row["visitor_id"]].append(row[measure])
    groups: dict[str, list[float]] = defaultdict(list)
    for (version, _), values in own.items():
        groups[version].append(fmean(values))
    return groups


def _verdict(one: Sequence[float], other: Sequence[float]) -> str:
    if min(len(one), len(other)) < 10:
        return "too little data"
    margin = ODDS * sqrt(variance(one) / len(one) + variance(other) / len(other))
    return "real difference" if abs(fmean(one) - fmean(other)) > margin else "no clear difference"


def _compared(rows: Iterable[dict[str, Any]], measure: str, version: str) -> ResultTable:
    groups = _per_person(rows, measure)
    one, other = groups[version], groups["old"]
    return ResultTable(
        ("version", "average", "old_average", "difference", "visitors", "verdict"),
        ((version, fmean(one), fmean(other), fmean(one) - fmean(other), len(one), _verdict(one, other)),),
        keys=1,
        extra_rows=True,
    )


def _changes(values: list[float]) -> list[float]:
    return [later - earlier for earlier, later in zip(values, values[1:])]


def _waited_until(share: float, waits: list[tuple[int, bool]]) -> int:
    left = 1.0
    for day in sorted({days for days, done in waits if done}):
        left *= 1 - sum(done and days == day for days, done in waits) / sum(days >= day for days, _ in waits)
        if left <= 1 - share + 1e-9:
            return day
    raise ValueError("The share is never reached")


def _scores(values: dict[str, Any]) -> dict[str, int]:
    below = Counter(values.values())
    lower, running = {}, 0
    for value in sorted(below):
        lower[value] = running
        running += below[value]
    return {name: min(5, 1 + 5 * lower[value] // (len(values) - 1)) for name, value in values.items()}


def _segment(recent: int, size: int) -> str:
    if recent >= 4:
        return "best customers" if size >= 8 else "recent smaller buyers"
    buyers = "big buyers" if size >= 8 else "smaller buyers"
    return f"{buyers} slowing down" if recent == 3 else f"{buyers} gone quiet"


def _segments(lines: list[dict[str, Any]]) -> ResultTable:
    last: dict[str, date] = {}
    orders: dict[str, set[str]] = defaultdict(set)
    spent: dict[str, float] = defaultdict(float)
    for row in lines:
        who = row["customer_id"]
        last[who] = max(last.get(who, date.min), row["ordered_on"])
        orders[who].add(row["order_id"])
        spent[who] += row["amount"]
    recent, often, much = _scores(last), _scores({who: len(found) for who, found in orders.items()}), _scores(dict(spent))
    counted = Counter(_segment(recent[who], often[who] + much[who]) for who in last)
    return ResultTable(("segment", "customers"), tuple(sorted(counted.items())), keys=1)


def _lift(lines: list[dict[str, Any]]) -> float:
    baskets: dict[str, set[str]] = defaultdict(set)
    for row in lines:
        baskets[row["order_id"]].add(row["product"])
    pairs = Counter(pair for items in baskets.values() for pair in combinations(sorted(items), 2))
    single = Counter(item for items in baskets.values() for item in items)
    return pairs[PAIR] * len(baskets) / (single[PAIR[0]] * single[PAIR[1]])


def _second_orders(lines: list[dict[str, Any]]) -> list[tuple[int, bool]]:
    orders: dict[str, dict[str, date]] = defaultdict(dict)
    for row in lines:
        orders[row["customer_id"]][row["order_id"]] = row["ordered_on"]
    waits = []
    for found in orders.values():
        days = sorted(found.values())
        waits.append(((days[1] - days[0]).days, True) if len(days) > 1 else ((LAST_DAY - days[0]).days, False))
    return waits


def _new_and_lost(lines: list[dict[str, Any]]) -> ResultTable:
    months: dict[str, set[date]] = defaultdict(set)
    for row in lines:
        months[row["customer_id"]].add(row["ordered_on"].replace(day=1))
    rows = []
    for month in (2, 3, 4):
        here, before = date(2026, month, 1), date(2026, month - 1, 1)
        rows.append((here, sum(min(seen) == here for seen in months.values()), sum(before in seen and here not in seen for seen in months.values())))
    return ResultTable(("month", "new", "lost"), tuple(rows), keys=1)


def _same_months(lines: list[dict[str, Any]]) -> ResultTable:
    def total(year: int, month: int, until: int = 31) -> float:
        return fsum(row["amount"] for row in lines if (row["ordered_on"].year, row["ordered_on"].month) == (year, month) and row["ordered_on"].day <= until)

    rows = [(date(2026, month, 1), total(2026, month), total(2025, month, LAST_DAY.day if month == LAST_DAY.month else 31)) for month in (4, 5, 6)]
    return ResultTable(("month", "revenue", "year_ago"), tuple(rows), keys=1)


def _top_share(orders: list[dict[str, Any]]) -> ResultTable:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for row in orders:
        if row["status"].casefold() == "completed" and row["order_date"].year == 2025:
            totals[row["customer_id"]] += row["amount"]
    ranked = sorted(totals.values(), reverse=True)
    return ResultTable(("share",), ((sum(ranked[: ceil(len(ranked) / 10)], Decimal(0)) / sum(ranked, Decimal(0)),),), percent=("share",), among_others=True)


def _more_chat(tickets: list[dict[str, Any]]) -> ResultTable:
    weights = [(1.5 if row["channel"] == "chat" else 1.0, row["resolved_first_contact"]) for row in tickets]
    return ResultTable(("rate",), ((sum(w * solved for w, solved in weights) / sum(w for w, _ in weights),),), percent=("rate",), among_others=True)


def _delayed(first: list[float], second: list[float], delay: int) -> float:
    return correlation(_changes(first)[:-delay], _changes(second)[delay:])


def _same_size(quotes: list[dict[str, Any]], column: str, value: str) -> float:
    groups: dict[str, dict[bool, list[int]]] = defaultdict(lambda: defaultdict(list))
    for row in quotes:
        groups[row["deal_size"]][row[column] == value].append(row["won"])
    weights = [(len(found[True]) * len(found[False]) / (len(found[True]) + len(found[False])), fmean(found[True]) - fmean(found[False])) for found in groups.values()]
    return fsum(weight * gap for weight, gap in weights) / fsum(weight for weight, _ in weights)


def _held_equal(difference: float, verdict: str) -> ResultTable:
    return ResultTable(("difference", "verdict"), ((difference, verdict),), percent=("difference",), among_others=True)


def _months_between(start: date, end: date) -> int:
    ends_month = (end + timedelta(days=1)).month != end.month
    return (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day and not ends_month)


def _worth(lines: list[dict[str, Any]], months: int) -> float:
    first: dict[str, date] = {}
    for row in lines:
        first[row["customer_id"]] = min(row["ordered_on"], first.get(row["customer_id"], date.max))
    followed = {who: _months_between(day, LAST_DAY + timedelta(days=1)) for who, day in first.items()}
    spent: dict[int, float] = defaultdict(float)
    for row in lines:
        who = row["customer_id"]
        age = _months_between(first[who], row["ordered_on"])
        if age < followed[who]:
            spent[age] += row["amount"]
    return fsum(spent[age] / sum(reached > age for reached in followed.values()) for age in range(months))


def _per_visit(visits: list[dict[str, Any]]) -> ResultTable:
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in visits:
        totals[row["checkout_version"]][0] += row["bought"]
        totals[row["checkout_version"]][1] += 1
    rate = {version: bought / visits for version, (bought, visits) in totals.items()}
    return ResultTable(("value", "baseline_value", "verdict"), ((rate["new"], rate["old"], "no clear difference"),), among_others=True)


def _both_changes(orders: list[dict[str, Any]]) -> ResultTable:
    total = sum(
        (
            row["amount"] * (Decimal("1.1") if row["channel"] == "web" else 1) * (Decimal("0.95") if row["region"] == "North" else 1)
            for row in orders
            if row["status"].casefold() == "completed" and row["order_date"].year == 2025
        ),
        Decimal(0),
    )
    return ResultTable(("scenario",), ((total,),), among_others=True)


def skill_cases(warehouse: Warehouse) -> tuple[Case, ...]:
    visits, lines, jobs, weeks = (warehouse.rows(name) for name in ("checkout_visits", "order_lines", "repair_jobs", "weekly_growth"))
    spend, signups = ([float(row[name]) for row in weeks] for name in ("ad_spend", "signups"))
    demos, contracts = ([float(row[name]) for row in warehouse.rows("sales_weeks")] for name in ("product_demos", "contracts_signed"))
    quotes = warehouse.rows("quotes")
    until = max(day for row in jobs for day in (row["opened_on"], row["closed_on"]) if day is not None)
    repairs = [(((row["closed_on"] or until) - row["opened_on"]).days, row["closed_on"] is not None) for row in jobs]
    closed = sum(done for _, done in repairs)
    build: dict[str, tuple[Trap, Callable[[], ResultTable]]] = {
        "ab_share_of_visits": (Trap.REPEATED_PEOPLE, lambda: _compared(visits, "bought", "new")),
        "ab_seconds": (Trap.REAL_EFFECT, lambda: _compared(visits, "checkout_seconds", "new")),
        "ab_too_few": (Trap.THIN_DATA, lambda: _compared(visits, "checkout_seconds", "express")),
        "spurious_ads": (
            Trap.SHARED_TREND,
            lambda: ResultTable(("weeks", "correlation", "verdict"), ((len(weeks) - 1, correlation(_changes(spend), _changes(signups)), "only a shared trend"),)),
        ),
        "top_customers": (Trap.CUT_LIST, lambda: _top_share(warehouse.rows("orders"))),
        "segments": (Trap.LINES_AS_ORDERS, lambda: _segments(lines)),
        "pair": (Trap.POPULARITY, lambda: ResultTable(("item", "other", "lift"), ((*PAIR, _lift(lines)),), keys=2, among_others=True)),
        "repairs": (Trap.STILL_OPEN, lambda: ResultTable(("days", "closed", "open"), ((_waited_until(0.5, repairs), closed, len(repairs) - closed),))),
        "second_order": (Trap.LINES_AS_ORDERS, lambda: ResultTable(("days",), ((_waited_until(0.5, _second_orders(lines)),),))),
        "new_and_lost": (Trap.HIDDEN_HISTORY, lambda: _new_and_lost(lines)),
        "more_chat": (Trap.MOVED_MIX, lambda: _more_chat(warehouse.rows("support_tickets"))),
        "same_month": (Trap.PART_PERIOD, lambda: _same_months(lines)),
        "late_contracts": (
            Trap.LATE_EFFECT,
            lambda: ResultTable(("correlation", "verdict"), ((_delayed(demos, contracts, CONTRACT_DELAY), "strong, same direction"),), among_others=True),
        ),
        "discount": (Trap.MIXED_UP_CAUSES, lambda: _held_equal(_same_size(quotes, "discounted", "yes"), "real difference")),
        "partners": (Trap.MIXED_UP_CAUSES, lambda: _held_equal(_same_size(quotes, "sold_through", "partner"), "no clear difference")),
        "six_months": (Trap.SHORT_HISTORY, lambda: ResultTable(("value",), ((_worth(lines, 6),),), among_others=True)),
        "buys_per_visit": (Trap.REPEATED_PEOPLE, lambda: _per_visit(visits)),
        "two_changes": (Trap.OVERLAPPING_CHANGES, lambda: _both_changes(warehouse.rows("orders"))),
        "busy_days": (Trap.REAL_EFFECT, lambda: ResultTable(("part", "verdict"), (("Saturday", "real pattern"),), keys=1, among_others=True)),
        "weekday_revenue": (Trap.SHARED_TREND, lambda: ResultTable(("verdict",), (("no clear pattern",),), among_others=True)),
    }
    cases = [Case(f"skill_{name}", trap, (QUESTIONS[name],), expect(), False) for name, (trap, expect) in build.items()]
    by_id = {case.case_id: case for case in cases}
    again = [
        replace(by_id[f"skill_{name}"], case_id=f"skill_{name}__reworded1", turns=(question,), variant_of=f"skill_{name}") for name, question in REWORDED.items()
    ]
    return (*cases, *again)
