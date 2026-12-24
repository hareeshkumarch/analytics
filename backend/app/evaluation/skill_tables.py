import random
from datetime import date, timedelta

import pyarrow as pa

LAST_DAY = date(2026, 6, 17)
ORDERS_FIRST_DAY = date(2025, 1, 1)
VISITORS = 380
FEW_VISITORS = 7
POPULAR = (("carry bag", 0.62), ("coffee beans", 0.55), ("filter papers", 0.3), ("mug", 0.2))
OTHER_PRODUCTS = ("grinder", "kettle", "milk frother", "scale", "storage jar", "syrup", "tea tin", "tumbler")
PAIR = ("descaler", "espresso machine")
SITES = ("Chennai", "Pune")
CONTRACT_DELAY = 4
DEAL_SIZES = (("small", 0.55, 0.15, 0.15), ("medium", 0.34, 0.4, 0.35), ("large", 0.1, 0.8, 0.7))
DISCOUNT_EFFECT = 0.12
FOOTFALL_FIRST_DAY = date(2025, 6, 2)
WEEKEND_LIFT = {5: 160.0, 6: 110.0}
FOOTFALL_ECHO = 0.5


def _checkout_visits(rng: random.Random) -> pa.Table:
    rows = []
    for version, visitors in (("old", VISITORS), ("new", VISITORS), ("express", FEW_VISITORS)):
        for number in range(visitors):
            loyal = rng.random() < 0.2
            pace = rng.gauss(74 if version == "old" else 66, 14)
            for _ in range(rng.randint(20, 90) if loyal else rng.randint(1, 9)):
                rows.append((f"{version[0].upper()}{number:04d}", version, int(rng.random() < (0.7 if loyal else 0.05)), round(max(5.0, rng.gauss(pace, 9)), 1)))
    rng.shuffle(rows)
    return pa.table(
        {
            "visit_id": [f"V{number:06d}" for number in range(1, len(rows) + 1)],
            "visitor_id": [row[0] for row in rows],
            "checkout_version": [row[1] for row in rows],
            "bought": pa.array([row[2] for row in rows], pa.int64()),
            "checkout_seconds": pa.array([row[3] for row in rows], pa.float64()),
        }
    )


def _basket(rng: random.Random, bulk: bool) -> list[str]:
    items = [name for name, share in POPULAR if rng.random() < share]
    items += rng.sample(OTHER_PRODUCTS, rng.choice((0, 1, 1, 2)))
    if rng.random() < 0.035:
        items += [PAIR[1], *([PAIR[0]] if rng.random() < 0.55 else [])]
    elif rng.random() < 0.012:
        items.append(PAIR[0])
    items = items or ["coffee beans"]
    return items * 3 if bulk else items


def _order_lines(rng: random.Random) -> pa.Table:
    rows, order = [], 0
    span = (LAST_DAY - ORDERS_FIRST_DAY).days
    for number in range(1, 901):
        customer, bulk = f"B{number:04d}", rng.random() < 0.12
        day = rng.randrange(span - 5)
        gap = rng.choice((18, 35, 60, 120, 400))
        while day <= span:
            order += 1
            on = ORDERS_FIRST_DAY + timedelta(days=day)
            rows += [(f"R{order:06d}", customer, on, item, round(rng.uniform(80, 900), 2)) for item in _basket(rng, bulk)]
            day += 1 + int(rng.expovariate(1 / gap))
    return pa.table(
        {
            "line_id": [f"L{number:06d}" for number in range(1, len(rows) + 1)],
            "order_id": [row[0] for row in rows],
            "customer_id": [row[1] for row in rows],
            "ordered_on": pa.array([row[2] for row in rows], pa.date32()),
            "product": [row[3] for row in rows],
            "amount": pa.array([row[4] for row in rows], pa.float64()),
        }
    )


def _repair_jobs(rng: random.Random) -> pa.Table:
    rows = []
    for _ in range(1_400):
        opened = LAST_DAY - timedelta(days=int(rng.triangular(0, 150, 20)))
        closed = opened + timedelta(days=1 + int(rng.expovariate(1 / 38)))
        rows.append((opened, closed if closed <= LAST_DAY else None, rng.choice(SITES)))
    return pa.table(
        {
            "job_id": [f"J{number:05d}" for number in range(1, len(rows) + 1)],
            "opened_on": pa.array([row[0] for row in rows], pa.date32()),
            "closed_on": pa.array([row[1] for row in rows], pa.date32()),
            "site": [row[2] for row in rows],
        }
    )


def _weekly_growth(rng: random.Random) -> pa.Table:
    first = date(2024, 12, 30)
    weeks = range((LAST_DAY - first).days // 7)
    return pa.table(
        {
            "week_start": pa.array([first + timedelta(days=7 * week) for week in weeks], pa.date32()),
            "ad_spend": pa.array([round(20_000 + 420 * week + rng.gauss(0, 1_500), 2) for week in weeks], pa.float64()),
            "signups": pa.array([round(300 + 9 * week + rng.gauss(0, 34)) for week in weeks], pa.int64()),
        }
    )


def _shop_footfall(rng: random.Random) -> pa.Table:
    days = [FOOTFALL_FIRST_DAY + timedelta(days=at) for at in range((LAST_DAY - FOOTFALL_FIRST_DAY).days + 1)]
    counts, noise = [], 0.0
    for at, day in enumerate(days):
        noise = FOOTFALL_ECHO * noise + rng.gauss(0, 40)
        counts.append(round(400 + 0.3 * at + WEEKEND_LIFT.get(day.weekday(), 0.0) + noise))
    return pa.table({"day": pa.array(days, pa.date32()), "visitors": pa.array(counts, pa.int64())})


def _sales_weeks(rng: random.Random) -> pa.Table:
    first = date(2024, 1, 1)
    weeks = range((LAST_DAY - first).days // 7)
    demos = [round(80 + 1.1 * week + rng.gauss(0, 11)) for week in range(-CONTRACT_DELAY, len(weeks))]
    contracts = [round(4 + 0.12 * week + 0.42 * (demos[week] - 1.1 * (week - CONTRACT_DELAY)) + rng.gauss(0, 2.6)) for week in weeks]
    return pa.table(
        {
            "week_start": pa.array([first + timedelta(days=7 * week) for week in weeks], pa.date32()),
            "product_demos": pa.array(demos[CONTRACT_DELAY:], pa.int64()),
            "contracts_signed": pa.array(contracts, pa.int64()),
        }
    )


def _quotes(rng: random.Random) -> pa.Table:
    rows = []
    for _ in range(3_000):
        size, base, discounted_share, partner_share = rng.choice(DEAL_SIZES)
        discounted = rng.random() < discounted_share
        partner = rng.random() < partner_share
        rows.append((size, "partner" if partner else "direct", "yes" if discounted else "no", int(rng.random() < base + DISCOUNT_EFFECT * discounted)))
    return pa.table(
        {
            "quote_id": [f"Q{number:05d}" for number in range(1, len(rows) + 1)],
            "deal_size": [row[0] for row in rows],
            "sold_through": [row[1] for row in rows],
            "discounted": [row[2] for row in rows],
            "won": pa.array([row[3] for row in rows], pa.int64()),
        }
    )


def skill_tables(seed: int) -> dict[str, pa.Table]:
    rng = random.Random(seed + 1)
    return {
        "checkout_visits": _checkout_visits(random.Random(seed + 7)),
        "order_lines": _order_lines(rng),
        "quotes": _quotes(random.Random(seed + 11)),
        "repair_jobs": _repair_jobs(rng),
        "sales_weeks": _sales_weeks(random.Random(seed + 13)),
        "shop_footfall": _shop_footfall(random.Random(seed + 17)),
        "weekly_growth": _weekly_growth(rng),
    }
