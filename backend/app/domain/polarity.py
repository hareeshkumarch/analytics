import re
from typing import Literal

Polarity = Literal["higher_is_better", "lower_is_better", "neutral"]

_SET_ASIDE = re.compile(r"\b(?:after|excluding|except|without|before|minus|less|net of)\b.*", re.IGNORECASE | re.DOTALL)
_UNWANTED = re.compile(
    r"\b(?:refund(?:s|ed)?|returns|returned|churn(?:ed)?|cancel(?:s|led|ed|lations?)?|costs?|expenses?|chargebacks?|disputed?s?|"
    r"complaints?|defects?|defective|errors?|fail(?:ed|ures?)|bounced?s?|overdue|late|delay(?:s|ed)?|loss(?:es)?|lost|shortages?|"
    r"debts?|waste|downtime|latency|fraud(?:ulent)?|unpaid|outstanding|reject(?:ed|ions?)|declined|abandon(?:ed|ment)|"
    r"penalt(?:y|ies)|shrinkage|backlog|unresolved|escalations?|incidents?|stockouts?|write[- ]offs?|"
    r"(?:delivery|response|resolution|wait(?:ing)?|cycle|lead|handling|processing) (?:time|days|hours)|(?:time|days|hours|minutes) to)\b",
    re.IGNORECASE,
)
_WANTED = re.compile(
    r"\b(?:revenues?|sales?|sold|income|profits?|margins?|earnings?|orders?|bookings?|customers?|users?|sign[- ]?ups?|subscribers?|"
    r"subscriptions?|members?|conversions?|converted|retention|retained|gmv|mrr|arr|aov|nps|roi|roas|ratings?|satisfaction|"
    r"collected|settled|paid|won|delivered|completed|active|visits?|visitors?|sessions?|leads?|growth|repeat)\b",
    re.IGNORECASE,
)
_GENERIC = re.compile(
    r"\b(?:amounts?|values?|totals?|sum|net|gross|numbers?|counts?|rows?|average|avg|quantity|qty|units?|inr|usd|eur|gbp|of|the|in)\b"
    r"|[^a-z]+",
    re.IGNORECASE,
)


def _words(text: str) -> str:
    return _SET_ASIDE.sub("", text.replace("_", " "))


def names_something_unwanted(text: str) -> bool:
    return _UNWANTED.search(_words(text)) is not None


def read_polarity(name: str, table: str = "") -> Polarity:
    """Whether a rise is good news, read from what a metric is called. "Total amount" takes after its table: orders or refunds."""
    subject = _words(table)
    own = re.sub(rf"\b{re.escape(subject)}\b", " ", _words(name), flags=re.IGNORECASE) if subject else _words(name)
    if _UNWANTED.search(own) or _UNWANTED.search(subject):
        return "lower_is_better"
    return "higher_is_better" if _WANTED.search(own if _GENERIC.sub("", own) else subject) else "neutral"
