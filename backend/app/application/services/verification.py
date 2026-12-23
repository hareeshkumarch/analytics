import unicodedata
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable, Iterator

from app.application.services.text_scan import (
    Token,
    bold_spans,
    is_word_char,
    evidence_ids_in,
    line_body_start,
    segments,
    tokens,
    tokens_of,
    without_citations,
)

_ROUNDINGS = (ROUND_HALF_UP, ROUND_HALF_EVEN)
COMPACT_POWERS = (3, 6, 9)
YEAR_MIN, YEAR_MAX = 1900, 2100
YEAR_DIGITS = 4
MAX_CODE_LETTERS = 3
_MINUS_SIGNS = "-−"
_PERCENT_SIGNS = ("%", "％", "٪")
_RUPEE_CODES = ("RS", "INR")


@dataclass(frozen=True, slots=True)
class StatedFigure:
    text: str
    mantissa: Decimal
    decimals: int
    percent: bool
    sign: int = 0
    power: int | None = None
    tail: str = ""

    def style(self, power: int) -> str:
        return self.text + (self.tail if power else "")

    @property
    def powers(self) -> tuple[int, ...]:
        if self.power is not None:
            return (self.power,)
        return COMPACT_POWERS if len(self.tail) == 1 else (0,)


@dataclass(frozen=True, slots=True)
class Match:
    factor: int
    power: int


def _is_currency(character: str) -> bool:
    return unicodedata.category(character) == "Sc"


def _prefix_start(text: str, at: int) -> int:
    start = at
    if start > 0 and text[start - 1] in _MINUS_SIGNS:
        start -= 1
    if start > 1 and text[start - 1] == " " and _is_currency(text[start - 2]):
        start -= 1
    if start > 0 and _is_currency(text[start - 1]):
        start -= 1
        if start > 0 and text[start - 1] in _MINUS_SIGNS:
            start -= 1
    if start > 0 and (is_word_char(text[start - 1]) or text[start - 1] == "."):
        return at
    return start


def _code_start(text: str, start: int, token: Token) -> int:
    if not any(mark in token.text for mark in ",."):
        return start
    cursor = start - 1 if text[start - 1 : start] == "." else start
    letters = cursor
    while letters > 0 and text[letters - 1].isalpha() and cursor - letters < MAX_CODE_LETTERS:
        letters -= 1
    if letters == cursor or (letters > 0 and is_word_char(text[letters - 1])):
        return start
    return letters


def _tail(text: str, end: int) -> str:
    cursor = end + 1 if text[end : end + 1] == " " else end
    letters = cursor
    while letters < len(text) and text[letters].isalpha():
        letters += 1
    return text[end:letters] if letters > cursor else ""


def _plain_digits(token: Token) -> str:
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else "" if c == "," else c for c in token.text)


def written_style(text: str, token: Token) -> tuple[str, str]:
    """A number as written, with its currency, sign and percent sign, and the word after it that may scale it."""
    start = _prefix_start(text, token.start)
    if start == token.start:
        start = _code_start(text, start, token)
    after = text[token.end : token.end + 2].lstrip(" ")[:1]
    if after in _PERCENT_SIGNS:
        return text[start : text.index(after, token.end) + 1].strip(), ""
    return text[start : token.end].strip(), _tail(text, token.end)


def _figure(text: str, token: Token, line_start: int) -> StatedFigure | None:
    if token.start < line_start:
        return None
    digits = _plain_digits(token)
    if not all(c.isdecimal() or c == "." for c in digits) or digits.count(".") > 1:
        return None
    whole = digits.partition(".")[0]
    style, tail = written_style(text, token)
    prefix = style[: style.index(token.text)]
    symbol = any(_is_currency(c) for c in prefix)
    percent = style.endswith(_PERCENT_SIGNS)
    plain = not (symbol or percent or "," in token.text or "." in token.text)
    in_word = token.start > 0 and text[token.start - 1].isalpha()
    if plain and (in_word or (len(whole) > 1 and whole.startswith("0")) or (len(whole) == YEAR_DIGITS and YEAR_MIN <= int(whole) <= YEAR_MAX)):
        return None
    start = token.start - len(prefix)
    bracketed = symbol and text[start - 1 : start] == "(" and text[token.end : token.end + 1] == ")"
    negative = any(c in _MINUS_SIGNS for c in prefix) or bracketed
    mantissa = -Decimal(digits) if negative else Decimal(digits)
    return StatedFigure(style, mantissa, len(digits.partition(".")[2]), percent, -1 if negative else 0, None, tail)


def _figures(text: str) -> list[StatedFigure]:
    found: list[StatedFigure] = []
    line_start = 0
    for line in text.split("\n"):
        body = line_start + line_body_start(line)
        for token in tokens_of(line, "sealed", "citation", "day", "number"):
            if token.kind == "number":
                figure = _figure(text, Token(token.kind, line_start + token.start, line_start + token.end, token.text), body)
                if figure is not None:
                    found.append(figure)
        line_start += len(line) + 1
    return found


def stated_figure(text: str) -> StatedFigure | None:
    figures = _figures(text)
    return figures[0] if figures else None


def figure_match(figure: StatedFigure, value: Decimal) -> Match | None:
    quantum = Decimal(1).scaleb(-figure.decimals)
    stated = abs(figure.mantissa)
    for power in figure.powers:
        for factor in (1, 100) if figure.percent else (1,):
            candidate = value * factor
            if figure.sign * candidate < 0:
                continue
            scaled = abs(candidate).scaleb(-power)
            if any(scaled.quantize(quantum, rounding=rounding) == stated for rounding in _ROUNDINGS):
                return Match(factor, power)
    return None


def figure_factor(figure: StatedFigure, value: Decimal) -> int | None:
    found = figure_match(figure, value)
    return found.factor if found else None


def stated_figures(markdown: str) -> list[str]:
    """The figures a text states. Dates, four-digit years, list numbers and evidence ids don't count."""
    return list(dict.fromkeys(figure.text for figure in _figures(without_citations(markdown, " "))))


def cited_figures(markdown: str) -> Iterator[tuple[StatedFigure, tuple[str, ...]]]:
    for segment in segments(markdown):
        ids = tuple(i for token in tokens_of(segment, "citation") for i in token.ids)
        for figure in _figures(without_citations(segment, " ")):
            yield figure, ids


def mentions_value(markdown: str, value: Decimal) -> bool:
    return any(figure_match(figure, value) is not None for figure in _figures(without_citations(markdown, " ")))


def _numbers(rows: Iterable[Iterable[Any]]) -> list[Decimal]:
    found: list[Decimal] = []
    for row in rows:
        for cell in row:
            if isinstance(cell, bool) or cell is None:
                continue
            text = str(cell)
            if text[:YEAR_DIGITS].isdecimal() and text[YEAR_DIGITS : YEAR_DIGITS + 1] == "-" and text[YEAR_DIGITS + 1 : YEAR_DIGITS + 3].isdecimal():
                found.append(Decimal(text[:YEAR_DIGITS]))
            try:
                number = Decimal(text)
            except InvalidOperation:
                continue
            if number.is_finite():
                found.append(number)
    return found


def evidence_has_value(evidence: list[dict[str, Any]], value: Decimal) -> bool:
    return any(abs(number - value) < Decimal("0.005") for e in evidence for number in _numbers(e.get("rows") or []))


def headline_figure(markdown: str) -> tuple[StatedFigure, tuple[str, ...]] | None:
    text = markdown or ""
    for start, end in bold_spans(text):
        figure = stated_figure(without_citations(text[start:end], " "))
        if figure is not None:
            sentence = text[start:end] + segments(text[end + 2 :])[0]
            return figure, tuple(evidence_ids_in(" ".join(t.text for t in tokens(sentence, ("citation",)))))
    return None


def _lead(answer: dict[str, Any]) -> dict[str, Any] | None:
    return next((figure for figure in answer.get("figures") or [] if figure.get("bold")), None)


def answer_headline(answer: dict[str, Any]) -> StatedFigure | None:
    """The figure the answer leads with, as the check tied it to a cell, or else the first bold figure in its text."""
    lead = _lead(answer)
    if lead is not None:
        written = stated_figure(str(lead.get("text") or ""))
        return replace(written, power=int(lead.get("power") or 0)) if written else None
    found = headline_figure(str(answer.get("summary_markdown") or ""))
    return found[0] if found else None


def headline_value(answer: dict[str, Any]) -> Decimal | None:
    """The figure an answer leads with: the first bold figure the check tied to a cell, else an unscaled bold figure."""
    lead = _lead(answer)
    if lead is None:
        found = headline_figure(str(answer.get("summary_markdown") or ""))
        return found[0].mantissa if found and not found[0].tail else None
    try:
        return Decimal(str(lead["value"]))
    except InvalidOperation:
        return None


def _group_digits(number: Decimal, indian: bool) -> str:
    whole, _, fraction = f"{number:f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    if indian and head:
        pairs = [head[max(0, end - 2) : end] for end in range(len(head), 0, -2)]
        whole = ",".join([*reversed(pairs), tail])
    else:
        whole = f"{int(whole):,}"
    return f"{whole}.{fraction}" if fraction else whole


def _groups(whole: str) -> list[int]:
    return [len(part) for part in whole.split(",")]


def _indian_groups(whole: str) -> bool:
    sizes = _groups(whole)
    return len(sizes) >= 3 and 1 <= sizes[0] <= 2 and sizes[-1] == 3 and all(size == 2 for size in sizes[1:-1])


def _western_groups(whole: str) -> bool:
    sizes = _groups(whole)
    return sizes == [3, 3] or (len(sizes) >= 3 and 1 <= sizes[0] <= 3 and all(size == 3 for size in sizes[1:]))


def _rupees(prefix: str) -> bool:
    return "₹" in prefix or prefix.strip(" .").upper() in _RUPEE_CODES


def restate_figure(style: str, value: Decimal, *, signed: bool = False, power: int = 0) -> str:
    number_token = next(iter(tokens_of(style, "number")), None)
    if number_token is None:
        return f"{value:,f}"
    digits = number_token.text
    prefix = "".join(c for c in style[: number_token.start] if c not in _MINUS_SIGNS)
    tail = style[number_token.end :]
    whole, _, fraction = digits.partition(".")
    scale, decimals = Decimal(1).scaleb(power), len(fraction)
    if power == 0 and any(c.isalpha() for c in tail):
        tail, decimals = "", 0
    if power and abs(value) < scale:
        scale, decimals, tail, power = Decimal(1), 0, "", 0
    rounded = abs(value / scale).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    if "," not in whole and len(whole) > 3:
        number = f"{rounded:f}"
    else:
        rupees = power in (5, 7) or _rupees(prefix)
        number = _group_digits(rounded, _indian_groups(whole) or (rupees and not _western_groups(whole)))
    sign = "" if not rounded else "-" if value < 0 else "+" if signed else ""
    return f"{sign}{prefix}{number}{tail}"
