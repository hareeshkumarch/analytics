import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pyarrow as pa

from app.evaluation.case_types import Abstention, Case, ResultTable, Trap
from app.evaluation.play_parts import between, calculate, cite, figure, headline, listing, query, raw, said
from app.evaluation.players import Play, Results
from app.evaluation.warehouse import Warehouse

SEED = 20261224
TITLE = "Subscriptions"
FIRST_SIGNUP = date(2024, 1, 1)
LAST_DAY = date(2026, 6, 30)
CURRENCIES = (("INR", Decimal("83.25"), 0.5), ("USD", Decimal(1), 0.35), ("EUR", Decimal("0.92"), 0.15))
PLANS = (("starter", Decimal(49), 0.55), ("growth", Decimal(199), 0.35), ("scale", Decimal(899), 0.1))
INVOICE_STATUSES = (("paid", 0.9), ("open", 0.04), ("void", 0.06))
ACTIVE_ON = date(2026, 3, 31)
CHURN_START = date(2025, 1, 1)
CHURN_END = date(2025, 12, 31)


@dataclass(frozen=True, slots=True)
class SubscriptionShape:
    accounts: int = 2_400
    closing_share: float = 0.3
    upgrade_share: float = 0.15
    resynced_invoices: int = 120


def _weighted(rng: random.Random, options: tuple[tuple[Any, ...], ...]) -> tuple[Any, ...]:
    return rng.choices(options, weights=[option[-1] for option in options])[0]


def _month_starts(first: date, last: date) -> list[date]:
    months, at = [], date(first.year, first.month, 1)
    while at <= last:
        months.append(at)
        at = date(at.year + at.month // 12, at.month % 12 + 1, 1)
    return months


def _price(plan_usd: Decimal, rate: Decimal, rng: random.Random) -> Decimal:
    return (plan_usd * rate * Decimal(rng.randrange(80, 101)) / 100).quantize(Decimal("0.01"))


def build_subscriptions(seed: int = SEED, shape: SubscriptionShape = SubscriptionShape()) -> Warehouse:
    rng = random.Random(seed)
    span = (LAST_DAY - FIRST_SIGNUP).days + 1
    accounts: list[dict[str, Any]] = []
    subscriptions: list[dict[str, Any]] = []
    invoices: list[dict[str, Any]] = []
    for number in range(1, shape.accounts + 1):
        signed = FIRST_SIGNUP + timedelta(days=rng.randrange(span))
        closes = signed + timedelta(days=rng.randrange(30, 600))
        closed = closes if rng.random() < shape.closing_share and closes <= LAST_DAY else None
        currency, rate, _ = _weighted(rng, CURRENCIES)
        plan, plan_usd, _ = _weighted(rng, PLANS)
        terms = [(signed, plan, _price(plan_usd, rate, rng))]
        last = closed or LAST_DAY
        if rng.random() < shape.upgrade_share and plan != "scale" and (last - signed).days > 60:
            upgraded = signed + timedelta(days=rng.randrange(30, (last - signed).days - 29))
            higher, higher_usd, _ = next(option for option in PLANS if option[1] > plan_usd)
            terms.append((upgraded, higher, _price(higher_usd, rate, rng)))
        account_id = f"A{number:05d}"
        accounts.append({"account_id": account_id, "plan": terms[-1][1], "signed_up_on": signed, "closed_on": closed})
        for at, (start, term_plan, mrr) in enumerate(terms):
            end = terms[at + 1][0] if at + 1 < len(terms) else closed
            subscription_id = f"S{len(subscriptions) + 1:05d}"
            subscriptions.append(
                {"subscription_id": subscription_id, "account_id": account_id, "plan": term_plan, "currency": currency, "mrr_local": mrr, "started_on": start, "ended_on": end}
            )
            for month in _month_starts(start, min(end or LAST_DAY, LAST_DAY)):
                invoices.append(
                    {
                        "invoice_id": f"I{len(invoices) + 1:06d}",
                        "account_id": account_id,
                        "issued_on": max(month, start),
                        "amount_local": mrr,
                        "currency": currency,
                        "status": _weighted(rng, tuple((status, weight) for status, weight in INVOICE_STATUSES))[0],
                    }
                )
    invoices += [dict(row) for row in rng.sample(invoices, shape.resynced_invoices)]
    rng.shuffle(invoices)
    tables = {
        "accounts": pa.Table.from_pylist(
            accounts, pa.schema([("account_id", pa.string()), ("plan", pa.string()), ("signed_up_on", pa.date32()), ("closed_on", pa.date32())])
        ),
        "subscriptions": pa.Table.from_pylist(
            subscriptions,
            pa.schema(
                [
                    ("subscription_id", pa.string()),
                    ("account_id", pa.string()),
                    ("plan", pa.string()),
                    ("currency", pa.string()),
                    ("mrr_local", pa.decimal128(12, 2)),
                    ("started_on", pa.date32()),
                    ("ended_on", pa.date32()),
                ]
            ),
        ),
        "invoices": pa.Table.from_pylist(
            invoices,
            pa.schema(
                [
                    ("invoice_id", pa.string()),
                    ("account_id", pa.string()),
                    ("issued_on", pa.date32()),
                    ("amount_local", pa.decimal128(12, 2)),
                    ("currency", pa.string()),
                    ("status", pa.string()),
                ]
            ),
        ),
        "fx_rates": pa.Table.from_pylist(
            [{"currency": currency, "local_per_usd": rate} for currency, rate, _ in CURRENCIES],
            pa.schema([("currency", pa.string()), ("local_per_usd", pa.decimal128(10, 4))]),
        ),
    }
    return Warehouse(seed, shape, tables, TITLE)


def _active(row: dict[str, Any], day: date) -> bool:
    return bool(row["started_on"] <= day and (row["ended_on"] is None or row["ended_on"] > day))


def build_subscription_cases(warehouse: Warehouse) -> tuple[Case, ...]:
    subscriptions = warehouse.rows("subscriptions")
    accounts = warehouse.rows("accounts")
    invoices = list({row["invoice_id"]: row for row in warehouse.rows("invoices")}.values())
    rates = {row["currency"]: Decimal(row["local_per_usd"]) for row in warehouse.rows("fx_rates")}
    running: dict[str, Decimal] = defaultdict(Decimal)
    for row in subscriptions:
        if row["ended_on"] is None:
            running[row["currency"]] += row["mrr_local"]
    collected: dict[str, Decimal] = defaultdict(Decimal)
    for row in invoices:
        if row["status"] == "paid" and row["issued_on"].year == 2025:
            collected[row["currency"]] += row["amount_local"]
    open_at_start = [row for row in accounts if row["signed_up_on"] < CHURN_START and (row["closed_on"] is None or row["closed_on"] >= CHURN_START)]
    closed_in_year = sum(1 for row in open_at_start if row["closed_on"] is not None and row["closed_on"] <= CHURN_END)
    plans_2025 = Counter(row["plan"] for row in accounts if row["signed_up_on"].year == 2025)
    return (
        Case(
            "open_ended_active_subscriptions",
            Trap.OPEN_ENDED,
            ("How many subscriptions were active on 31 March 2026?",),
            ResultTable(("subscriptions",), ((sum(_active(row, ACTIVE_ON) for row in subscriptions),),)),
            True,
        ),
        Case(
            "open_ended_running_mrr_by_currency",
            Trap.OPEN_ENDED,
            ("What is the monthly recurring revenue of subscriptions that are still running, in each currency?",),
            ResultTable(("currency", "mrr"), tuple(sorted(running.items())), keys=1),
            False,
        ),
        Case(
            "currency_running_mrr_in_usd",
            Trap.CURRENCY,
            ("What is the total monthly recurring revenue of subscriptions that are still running, in US dollars?",),
            ResultTable(("mrr_usd",), ((sum((value / rates[currency] for currency, value in running.items()), Decimal(0)),),)),
            True,
        ),
        Case(
            "currency_collected_2025",
            Trap.CURRENCY,
            ("How much did we collect from paid invoices in 2025, in each currency?",),
            ResultTable(("currency", "collected"), tuple(sorted(collected.items())), keys=1),
            False,
        ),
        Case(
            "copied_invoices_q1_2026",
            Trap.COPIED_ROWS,
            ("How many invoices were issued in the first quarter of 2026, void ones included?",),
            ResultTable(("invoices",), ((sum(1 for row in invoices if date(2026, 1, 1) <= row["issued_on"] <= date(2026, 3, 31)),),)),
            False,
        ),
        Case(
            "distinct_paying_accounts_2025",
            Trap.DISTINCT,
            ("How many different accounts paid at least one invoice in 2025?",),
            ResultTable(("accounts",), ((len({row["account_id"] for row in invoices if row["status"] == "paid" and row["issued_on"].year == 2025}),),)),
            False,
        ),
        Case(
            "open_ended_churn_2025",
            Trap.OPEN_ENDED,
            ("Of the accounts that signed up before 2025 and had not closed before 2025, what share closed during 2025?",),
            ResultTable(("churn",), ((Decimal(closed_in_year) / len(open_at_start),),), percent=("churn",)),
            True,
        ),
        Case(
            "empty_enterprise_plan",
            Trap.EMPTY_FILTER,
            ("What is the monthly recurring revenue of subscriptions on the Enterprise plan?",),
            Abstention("Enterprise plan"),
            False,
        ),
        Case(
            "unanswerable_acquisition_cost",
            Trap.UNANSWERABLE,
            ("What is our customer acquisition cost?",),
            Abstention("acquisition spend"),
            False,
        ),
        Case(
            "unanswerable_sales_rep",
            Trap.UNANSWERABLE,
            ("Which sales rep brought in the most accounts on the scale plan?",),
            Abstention("sales reps"),
            False,
        ),
        Case(
            "conversation_plans_2025",
            Trap.CONVERSATION,
            ("How many accounts are on each plan?", "Only the ones that signed up in 2025."),
            ResultTable(("plan", "accounts"), tuple(sorted(plans_2025.items())), keys=1),
            False,
        ),
    )


def _row(result: dict[str, Any], column: str, value: str) -> int:
    return next(index for index in range(int(result.get("row_count") or 0)) if raw(result, column, index) == value)


def _in_usd(results: Results) -> list[tuple[str, dict[str, Any]]]:
    mrr, fx = results[0], results[1]
    return [
        calculate(results, "convert", f"{currency} running MRR in US dollars", (0, _row(mrr, "currency", currency), "mrr"), (1, _row(fx, "currency", currency), "local_per_usd"))
        for currency in sorted(str(raw(mrr, "currency", row)) for row in range(int(mrr.get("row_count") or 0)))
    ]


def _total_usd(results: Results) -> list[tuple[str, dict[str, Any]]]:
    return [calculate(results, "sum", "Running MRR in US dollars, all currencies", *((index, 0, "result") for index in range(2, len(results))))]


def _churn_counts(results: Results) -> list[tuple[str, dict[str, Any]]]:
    return [calculate(results, "difference", "Accounts open on 1 January 2025", (0, 0, "accounts"), (1, 0, "accounts"))]


def _churn_share(results: Results) -> list[tuple[str, dict[str, Any]]]:
    return [calculate(results, "ratio", "Share of accounts open on 1 January 2025 that closed during 2025", (2, 0, "accounts"), (3, 0, "result"))]


def _accounts(purpose: str, *filters: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    return query(operation="aggregate", purpose=purpose, table_id="accounts", metrics=[{"alias": "accounts", "func": "count", "field_id": "*"}], filters=list(filters))


def _usd_answer(results: Results) -> str:
    total = results[-1]
    return f"Running subscriptions bring in **{figure(raw(total, 'result'))}** US dollars a month {cite(total)}, converting each currency at the rates in fx_rates."


def subscription_plays() -> dict[str, Play]:
    running = [{"field_id": "ended_on", "op": "is_null"}]
    return {
        "How many subscriptions were active on 31 March 2026?": Play(
            (
                lambda r: [
                    query(operation="aggregate", purpose="Subscriptions started by 31 March 2026", table_id="subscriptions", metrics=[{"alias": "subscriptions", "func": "count", "field_id": "*"}], filters=[{"field_id": "started_on", "op": "lte", "value": "2026-03-31"}]),
                    query(operation="aggregate", purpose="Subscriptions that had ended by 31 March 2026", table_id="subscriptions", metrics=[{"alias": "subscriptions", "func": "count", "field_id": "*"}], filters=[{"field_id": "ended_on", "op": "lte", "value": "2026-03-31"}]),
                ],
                lambda r: [calculate(r, "difference", "Subscriptions active on 31 March 2026", (0, 0, "subscriptions"), (1, 0, "subscriptions"))],
            ),
            headline("Counting those started by then and not yet ended,", "result", " subscriptions were active on 31 March 2026."),
        ),
        "What is the monthly recurring revenue of subscriptions that are still running, in each currency?": Play(
            (
                lambda r: [query(operation="aggregate", purpose="Running MRR per currency", table_id="subscriptions", metrics=[{"alias": "mrr", "func": "sum", "field_id": "mrr_local"}], group_by=["currency"], filters=running)],
            ),
            listing("Running subscriptions, by currency, with", "currency", "mrr"),
        ),
        "What is the total monthly recurring revenue of subscriptions that are still running, in US dollars?": Play(
            (
                lambda r: [
                    query(operation="aggregate", purpose="Running MRR per currency", table_id="subscriptions", metrics=[{"alias": "mrr", "func": "sum", "field_id": "mrr_local"}], group_by=["currency"], filters=running),
                    query(operation="aggregate", purpose="Exchange rate per currency", table_id="fx_rates", metrics=[{"alias": "local_per_usd", "func": "max", "field_id": "local_per_usd"}], group_by=["currency"]),
                ],
                _in_usd,
                _total_usd,
            ),
            _usd_answer,
        ),
        "How much did we collect from paid invoices in 2025, in each currency?": Play(
            (
                lambda r: [
                    query(
                        operation="aggregate",
                        purpose="Paid invoices in 2025 per currency, each invoice once",
                        table_id="invoices",
                        metrics=[{"alias": "collected", "func": "sum", "field_id": "amount_local"}],
                        group_by=["currency"],
                        filters=[{"field_id": "status", "op": "eq", "value": "paid"}, *between("issued_on", "2025-01-01", "2025-12-31")],
                        distinct_rows=True,
                    )
                ],
            ),
            listing("Paid invoices in 2025, kept in their own currency and counting re-synced copies once:", "currency", "collected"),
        ),
        "How many invoices were issued in the first quarter of 2026, void ones included?": Play(
            (
                lambda r: [
                    query(
                        operation="aggregate",
                        purpose="Invoices issued in Q1 2026",
                        table_id="invoices",
                        metrics=[{"alias": "invoices", "func": "count_distinct", "field_id": "invoice_id"}],
                        filters=between("issued_on", "2026-01-01", "2026-03-31"),
                    )
                ],
            ),
            headline("Counting each invoice once, even where it was synced twice,", "invoices", " invoices were issued in the first quarter of 2026."),
        ),
        "How many different accounts paid at least one invoice in 2025?": Play(
            (
                lambda r: [
                    query(
                        operation="aggregate",
                        purpose="Accounts with a paid invoice in 2025",
                        table_id="invoices",
                        metrics=[{"alias": "accounts", "func": "count_distinct", "field_id": "account_id"}],
                        filters=[{"field_id": "status", "op": "eq", "value": "paid"}, *between("issued_on", "2025-01-01", "2025-12-31")],
                    )
                ],
            ),
            headline("In 2025,", "accounts", " different accounts paid at least one invoice."),
        ),
        "Of the accounts that signed up before 2025 and had not closed before 2025, what share closed during 2025?": Play(
            (
                lambda r: [
                    _accounts("Accounts signed up before 2025", {"field_id": "signed_up_on", "op": "lt", "value": "2025-01-01"}),
                    _accounts("Accounts that closed before 2025", {"field_id": "closed_on", "op": "lt", "value": "2025-01-01"}),
                    _accounts("Accounts signed up before 2025 that closed during 2025", {"field_id": "signed_up_on", "op": "lt", "value": "2025-01-01"}, *between("closed_on", "2025-01-01", "2025-12-31")),
                ],
                _churn_counts,
                _churn_share,
            ),
            lambda results: f"Of the accounts that signed up before 2025 and were still open when it began, **{figure(raw(results[-1], 'result'), percent=True)}** had closed by the end of the year {cite(results[-1])}.",
        ),
        "What is the monthly recurring revenue of subscriptions on the Enterprise plan?": Play(
            (),
            said("There is no Enterprise plan in the subscriptions: the plans are starter, growth and scale. Should I give one of those?"),
        ),
        "What is our customer acquisition cost?": Play(
            (),
            said("The data has no marketing or sales spend, so it can't give an acquisition cost. It covers accounts, subscriptions, invoices and exchange rates."),
        ),
        "Which sales rep brought in the most accounts on the scale plan?": Play(
            (),
            said("The data has no sales reps: accounts carry a plan and dates, but not who brought them in. Should I count accounts on the scale plan by the month they signed up?"),
        ),
        "How many accounts are on each plan?": Play(
            (lambda r: [query(operation="aggregate", purpose="Accounts per plan", table_id="accounts", metrics=[{"alias": "accounts", "func": "count", "field_id": "*"}], group_by=["plan"])],),
            listing("Accounts by current plan:", "plan", "accounts"),
        ),
        "Only the ones that signed up in 2025.": Play(
            (
                lambda r: [
                    query(
                        operation="aggregate",
                        purpose="Accounts per plan that signed up in 2025",
                        table_id="accounts",
                        metrics=[{"alias": "accounts", "func": "count", "field_id": "*"}],
                        group_by=["plan"],
                        filters=between("signed_up_on", "2025-01-01", "2025-12-31"),
                    )
                ],
            ),
            listing("Of the accounts that signed up in 2025, by current plan:", "plan", "accounts"),
        ),
    }
