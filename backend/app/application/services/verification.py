import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable, Iterator

from app.application.services.text_utils import CITATION_GROUP_RE as _CITATION, EVIDENCE_ID_RE as _EVIDENCE_ID
from app.domain.models import CriterionResult, RunOutcome

GROUNDING_CRITERION = "Every figure in the answer matches the evidence it cites"
NO_EVIDENCE_DETAIL = "No query results were collected, so the answer could not be checked against data"
UNREVIEWED_DETAIL = "Not independently reviewed; only Deep mode runs an evidence review"

_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b")
_LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
_CURRENCY = r"[$€£₹¥]|(?i:rs)\.?|INR|USD|EUR|GBP"
_NUMBER = re.compile(
    r"(?<![\w.])"
    rf"(?:([-−])(?={_CURRENCY}))?"  # a sign before the symbol: -₹1,200
    rf"({_CURRENCY})?\s?"
    r"([-−]?)"  # or after it: ₹-1,200, -1,200, −4.5% (U+2212)
    r"((?:\d{1,3}(?:,\d{3})+|[1-9]\d?(?:,\d{2})*,\d{3}|\d+)(?:\.\d+)?)"
    r"\s?(%|[KMB]\b|k\b|(?i:lakhs?|lacs?|crores?|cr|million|mn|billion|bn)\b)?"
)
_CONTEXT_CHARS = 48  # how far the year/ordinal/list checks look around a number; keeps the scan linear
_SEGMENT = re.compile(r"(?<=[.!?;:])\s+|\n+")
_MONTHS = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
YEAR_MIN, YEAR_MAX = Decimal(1900), Decimal(2100)
_YEAR_BEFORE = re.compile(
    r"\b(?:in|since|during|from|to|until|till|by|of|for|year|years|fy|cy|before|after|through|between|and|early|late|mid|calendar|fiscal)\s*$",
    re.IGNORECASE,
)
_MONTH_OR_QUARTER_BEFORE = re.compile(rf"\b(?:{_MONTHS}|q[1-4]|h[12])[\s,.-]*$", re.IGNORECASE)
_MONTH_AFTER = re.compile(rf"^\s*(?:{_MONTHS})\b", re.IGNORECASE)
_YEAR_RANGE_AFTER = re.compile(r"^\s*[-–/]\s*\d{2,4}\b")
_YEAR_RANGE_BEFORE = re.compile(r"\b(?:19|20)\d{2}\s*[-–/]\s*$")
_STRUCTURAL_BEFORE = re.compile(
    r"(?:\b(?:top|bottom|first|last|step|steps|stage|phase|rank|ranked|no\.|number|version|v|page|part|tier|level|"
    r"quarter|week|day|days|month|months)\s*#?|#)\s*$",
    re.IGNORECASE,
)
_ORDINAL_AFTER = re.compile(r"^(?:st|nd|rd|th)\b", re.IGNORECASE)
_MONTH_BEFORE = re.compile(rf"\b{_MONTHS}\.?\s+$", re.IGNORECASE)
_DURATION_AFTER = re.compile(r"^[\s-]*(?:days?|weeks?|months?|quarters?|years?|yrs?|hours?|hrs?|minutes?|mins?)\b", re.IGNORECASE)
_DIRECTION_TAIL = r"(?:\s+by)?(?:\s+(?:about|around|nearly|almost|roughly|over|just|some))?\s*$"
_FALL_BEFORE = re.compile(
    r"\b(?:fell|falls?|falling|dropped|drops|declined|declines|declining|decreased|decreases|shrank|shrunk|slipped|slid|down|lower)"
    + _DIRECTION_TAIL,
    re.IGNORECASE,
)
_RISE_BEFORE = re.compile(
    r"\b(?:rose|rises?|rising|grew|grows|growing|increased|increases|climbed|jumped|up|higher)" + _DIRECTION_TAIL,
    re.IGNORECASE,
)
_ROUNDINGS = (ROUND_HALF_UP, ROUND_HALF_EVEN)
_LEADING_YEAR = re.compile(r"^(\d{4})-\d{2}")
_SCALE = {
    "k": Decimal(1_000),
    "K": Decimal(1_000),
    "M": Decimal(1_000_000),
    "B": Decimal(1_000_000_000),
    "bn": Decimal(1_000_000_000),
    "billion": Decimal(1_000_000_000),
    "million": Decimal(1_000_000),
    "mn": Decimal(1_000_000),
    "lakh": Decimal(100_000),
    "lakhs": Decimal(100_000),
    "lac": Decimal(100_000),
    "lacs": Decimal(100_000),
    "crore": Decimal(10_000_000),
    "crores": Decimal(10_000_000),
    "cr": Decimal(10_000_000),
}


def _scale_of(suffix: str) -> Decimal:
    return _SCALE.get(suffix) or _SCALE.get(suffix.lower()) or Decimal(1)


@dataclass(frozen=True, slots=True)
class StatedFigure:
    text: str
    mantissa: Decimal
    decimals: int
    scale: Decimal
    percent: bool
    sign: int = 0


def _plain_integer(symbol: str, suffix: str, digits: str) -> bool:
    return not (symbol or suffix or "," in digits or "." in digits)


def _is_identifier(digits: str) -> bool:
    unsigned = digits.lstrip("-")
    return len(unsigned) > 1 and unsigned.startswith("0")


def _is_year(value: Decimal, before: str, after: str) -> bool:
    return YEAR_MIN <= value <= YEAR_MAX and bool(
        _YEAR_BEFORE.search(before) or _MONTH_OR_QUARTER_BEFORE.search(before) or _YEAR_RANGE_AFTER.match(after) or _MONTH_AFTER.match(after)
    )


def _is_date_or_duration(value: Decimal, before: str, after: str) -> bool:
    day = 1 <= value <= 31 and bool(_MONTH_BEFORE.search(before) or _MONTH_AFTER.match(after))
    return day or bool(_DURATION_AFTER.match(after))


def _stated_sign(negative: bool, percent: bool, before: str) -> int:
    if negative:
        return -1
    if not percent:
        return 0
    return -1 if _FALL_BEFORE.search(before) else 1 if _RISE_BEFORE.search(before) else 0


def _figures(segment: str) -> list[StatedFigure]:
    figures: list[StatedFigure] = []
    for match in _NUMBER.finditer(segment):
        sign = match.group(1) or match.group(3)
        symbol, digits, suffix = match.group(2) or "", match.group(4), match.group(5) or ""
        before = segment[max(0, match.start() - _CONTEXT_CHARS) : match.start()]
        after = segment[match.end() : match.end() + _CONTEXT_CHARS]
        if _ORDINAL_AFTER.match(after):
            continue
        mantissa = Decimal(digits.replace(",", ""))
        # "-₹1,200", "−4.5%" and the accounting "(₹300)" are negative; a percent in brackets is just an aside.
        negative = bool(sign or (symbol and before.endswith("(") and after.startswith(")")))
        if negative:
            mantissa = -mantissa
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        if _plain_integer(symbol, suffix, digits) and (
            _is_identifier(digits)
            or _is_year(mantissa, before, after)
            or _is_date_or_duration(mantissa, before, after)
            or _STRUCTURAL_BEFORE.search(before)
            or _YEAR_RANGE_BEFORE.search(before)
        ):
            continue
        percent = suffix == "%"
        figures.append(
            StatedFigure(match.group(0).strip(), mantissa, decimals, _scale_of(suffix), percent, _stated_sign(negative, percent, before))
        )
    return figures


def _numbers(rows: Iterable[Iterable[Any]]) -> list[Decimal]:
    found: list[Decimal] = []
    for row in rows:
        for cell in row:
            if isinstance(cell, bool) or cell is None:
                continue
            year = _LEADING_YEAR.match(str(cell))
            if year:
                found.append(Decimal(year.group(1)))
            try:
                number = Decimal(str(cell))
            except InvalidOperation:
                continue
            if number.is_finite():
                found.append(number)
    return found


def _row_counts(item: dict[str, Any]) -> list[Decimal]:
    rows = item.get("rows") or []
    return [*{Decimal(len(rows))} | ({Decimal(int(item["row_count"]))} if isinstance(item.get("row_count"), int) else set())]


def figure_factor(figure: StatedFigure, value: Decimal) -> int | None:
    quantum = Decimal(1).scaleb(-figure.decimals)
    stated = abs(figure.mantissa)
    for factor in (1, 100) if figure.percent else (1,):
        candidate = value * factor
        if figure.sign * candidate < 0:
            continue
        scaled = abs(candidate) / figure.scale
        if any(scaled.quantize(quantum, rounding=rounding) == stated for rounding in _ROUNDINGS):
            return factor
    return None


def _matches(figure: StatedFigure, value: Decimal) -> bool:
    return figure_factor(figure, value) is not None


def stated_figures(markdown: str) -> list[str]:
    """The figures a text states, read the same way as the grounding check: dates, years, list numbers and
    evidence ids don't count."""
    text = _LIST_MARKER.sub(" ", _DATE.sub(" ", markdown))
    found = [figure.text for segment in _SEGMENT.split(text) for figure in _figures(_CITATION.sub(" ", segment))]
    return list(dict.fromkeys(found))


def cited_figures(markdown: str) -> Iterator[tuple[StatedFigure, tuple[str, ...]]]:
    text = _LIST_MARKER.sub(" ", _DATE.sub(" ", markdown))
    for segment in _SEGMENT.split(text):
        ids = tuple(_EVIDENCE_ID.findall(" ".join(_CITATION.findall(segment))))
        for figure in _figures(_CITATION.sub(" ", segment)):
            yield figure, ids


def ungrounded_figures(markdown: str, evidence: list[dict[str, Any]]) -> list[str]:
    values_by_id = {str(e.get("evidence_id")): _numbers(e.get("rows") or []) for e in evidence}
    counts_by_id = {str(e.get("evidence_id")): _row_counts(e) for e in evidence}
    missing: list[str] = []
    for figure, cited in cited_figures(markdown):
        ids = cited or tuple(values_by_id)
        pool = [v for eid in ids for v in values_by_id.get(eid, [])]
        if not figure.percent:
            pool += [v for eid in ids for v in counts_by_id.get(eid, [])]
        if not any(_matches(figure, value) for value in pool):
            missing.append(figure.text)
    return list(dict.fromkeys(missing))


def assess_answer(
    *,
    answer_markdown: str,
    evidence: list[dict[str, Any]],
    criteria: Iterable[str],
    review_approved: bool | None,
    review_contradictions: bool,
    steps_failed: bool,
    stopped_early: bool,
) -> tuple[str, tuple[CriterionResult, ...]]:
    cited = tuple(dict.fromkeys(_EVIDENCE_ID.findall(answer_markdown)))
    missing = ungrounded_figures(answer_markdown, evidence)
    if missing:
        grounding = CriterionResult(GROUNDING_CRITERION, "failed", cited, f"Not found in the cited evidence: {', '.join(missing[:5])}")
    elif not evidence:
        # Nothing was queried, so there is nothing the answer could have been checked against.
        grounding = CriterionResult(GROUNDING_CRITERION, "blocked", cited, NO_EVIDENCE_DETAIL)
    else:
        grounding = CriterionResult(GROUNDING_CRITERION, "verified", cited)
    incomplete = steps_failed or stopped_early
    planned_detail = ""
    if missing or review_contradictions:
        planned_status = "failed"
    elif review_approved is False or incomplete:
        planned_status = "blocked"
    elif review_approved is None:
        # No evidence review ran (Quick mode), so nothing checked these criteria one by one.
        # Say so instead of reporting them as verified.
        planned_status, planned_detail = "unreviewed", UNREVIEWED_DETAIL
    else:
        planned_status = "verified"
    results = (
        grounding,
        *(CriterionResult(text, planned_status, cited, planned_detail) for text in dict.fromkeys(criteria)),
    )
    if any(r.status == "failed" for r in results):
        outcome = RunOutcome.NEEDS_REVIEW
    elif any(r.status == "blocked" for r in results):
        outcome = RunOutcome.PARTIAL_SUCCESS
    else:
        outcome = RunOutcome.SUCCESS
    return outcome.value, results


def mentions_value(markdown: str, value: Decimal) -> bool:
    text = _LIST_MARKER.sub(" ", _DATE.sub(" ", _CITATION.sub(" ", markdown)))
    return any(_matches(figure, value) for figure in _figures(text))


def evidence_has_value(evidence: list[dict[str, Any]], value: Decimal) -> bool:
    return any(abs(number - value) < Decimal("0.005") for e in evidence for number in _numbers(e.get("rows") or []))


_BOLD = re.compile(r"\*\*(.+?)\*\*", re.DOTALL)


def headline_figure(markdown: str) -> tuple[StatedFigure, tuple[str, ...]] | None:
    text = _DATE.sub(" ", markdown or "")
    for bold in _BOLD.finditer(text):
        figures = _figures(_CITATION.sub(" ", bold.group(1)))
        if figures:
            sentence = bold.group(1) + _SEGMENT.split(text[bold.end() :], maxsplit=1)[0]
            return figures[0], tuple(_EVIDENCE_ID.findall(" ".join(_CITATION.findall(sentence))))
    return None


def headline_value(markdown: str) -> Decimal | None:
    """The figure an answer leads with: the first number in bold. The dashboard shows it large, and alerts compare it."""
    headline = headline_figure(markdown)
    return headline[0].mantissa * headline[0].scale if headline else None


_RUPEE = re.compile(r"₹|\brs\b|inr", re.IGNORECASE)
_INDIAN_GROUPS = re.compile(r"\d{1,2}(?:,\d{2})+,\d{3}")
_WESTERN_GROUPS = re.compile(r"\d{3},\d{3}|\d{1,3}(?:,\d{3}){2,}")


def _group_digits(number: Decimal, indian: bool) -> str:
    whole, _, fraction = f"{number:f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    if indian and head:
        pairs = [head[max(0, end - 2) : end] for end in range(len(head), 0, -2)]
        whole = ",".join([*reversed(pairs), tail])
    else:
        whole = f"{int(whole):,}"
    return f"{whole}.{fraction}" if fraction else whole


def restate_figure(style: str, value: Decimal, *, signed: bool = False) -> str:
    match = _NUMBER.search(style)
    if match is None:
        return f"{value:,f}"
    digits, suffix = match.group(4), match.group(5) or ""
    prefix, tail = re.sub(r"[-−]", "", style[: match.start(4)]), style[match.end(4) :]
    whole, _, fraction = digits.partition(".")
    scale, decimals = _scale_of(suffix), len(fraction)
    if scale > 1 and abs(value) < scale:
        scale, decimals, tail = Decimal(1), 0, ""
    rounded = abs(value / scale).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    if "," not in whole and len(whole) > 3:
        number = f"{rounded:f}"
    else:
        rupees = scale.adjusted() in (5, 7) or _RUPEE.search(prefix) is not None
        number = _group_digits(rounded, bool(_INDIAN_GROUPS.fullmatch(whole)) or (rupees and not _WESTERN_GROUPS.fullmatch(whole)))
    sign = "" if not rounded else "-" if value < 0 else "+" if signed else ""
    return f"{sign}{prefix}{number}{tail}"
