import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations

from app.application.services.text_scan import tokens_of

CLOSE_ENOUGH = Decimal("0.05")
MAX_DATES = 8

_SPACES = " \u00a0\u202f\u2009"
_DECIMAL_MARKS = ".,٫"
_MINUS_SIGNS = ("-", "−", "–")


@dataclass(frozen=True, slots=True)
class Figure:
    """A number as it stands in a text. Where the separators leave it open, `readings` holds every value it can mean."""

    text: str
    readings: tuple[tuple[Decimal, int], ...]
    digits: tuple[int, ...]
    minus: bool = False
    bracketed: bool = False
    percent: bool = False
    in_word: bool = False

    def is_among(self, known: set[Decimal]) -> bool:
        return any(value in known for value, _ in self.readings) or all(Decimal(run) in known for run in self.digits)

    def rounds(self, size: Decimal, power: int = 0) -> bool:
        for value, decimals in self.readings:
            step = Decimal(1).scaleb(power - decimals)
            gap = abs(value.scaleb(power) - size)
            if power == 0 and 2 * gap <= step:
                return True
            round_to = step if decimals else step.scaleb(_trailing_zeros(value))
            if gap <= CLOSE_ENOUGH * size and 2 * gap <= round_to:
                return True
        return False


def _trailing_zeros(value: Decimal) -> int:
    written = str(int(value))
    return len(written) - len(written.rstrip("0"))


def _digit_runs(text: str) -> tuple[list[str], list[str]]:
    runs: list[str] = []
    marks: list[str] = []
    current = ""
    for character in text:
        if character.isdigit():
            current += str(unicodedata.digit(character))
            continue
        if current:
            runs.append(current)
            current = ""
        marks.append(character)
    if current:
        runs.append(current)
    return runs, marks


def _clock_hours(text: str) -> list[int]:
    hours: list[int] = []
    at = text.find(":")
    taken = 0
    while at >= 0:
        hour, minute = text[max(taken, at - 2) : at], text[at + 1 : at + 3]
        valid_hour = len(hour) == 2 and hour[1].isdecimal() and (hour[0] in "01" or (hour[0] == "2" and hour[1] in "0123"))
        alone = at - 3 < 0 or not text[at - 3].isdecimal()
        if valid_hour and alone and len(minute) == 2 and minute[0] in "012345" and minute[1].isdecimal():
            hours.append(int(hour[0]) * 10 + int(unicodedata.decimal(hour[1])))
            taken = at + 3
        at = text.find(":", at + 1)
    return hours


def _is_grouped(runs: list[str]) -> bool:
    head, *rest = runs
    if not rest:
        return True
    western = len(head) <= 3 and all(len(run) == 3 for run in rest)
    indian = len(head) <= 2 and len(rest[-1]) == 3 and all(len(run) == 2 for run in rest[:-1])
    return head != "0" and (western or indian)


def _readings(text: str) -> tuple[tuple[Decimal, int], ...]:
    runs, marks = _digit_runs(text)
    whole, fraction = runs[:-1], runs[-1]
    found: list[tuple[Decimal, int]] = []
    if len(set(marks)) <= 1 and _is_grouped(runs):
        found.append((Decimal("".join(runs)), 0))
    if whole and marks[-1] in _DECIMAL_MARKS and marks[-1] not in marks[:-1] and len(set(marks[:-1])) <= 1 and _is_grouped(whole):
        found.append((Decimal(f"{''.join(whole)}.{fraction}"), len(fraction)))
    return tuple(found)


def figure_at(text: str, start: int, end: int) -> Figure:
    token, before, after = text[start:end], text[:start], text[end:]
    head = before.rstrip(_SPACES)
    head = head[:-1] if head and unicodedata.category(head[-1]) == "Sc" else before
    if head.rstrip(_SPACES).endswith("−"):
        head = head.rstrip(_SPACES)
    return Figure(
        text=token,
        readings=() if "-" in token else _readings(token),
        digits=tuple(int(run) for run in _digit_runs(token)[0]),
        minus=head[-1:] in _MINUS_SIGNS and not head[-2:-1].isalnum(),
        bracketed=head.endswith("(") and after.startswith(")"),
        percent=after.lstrip(f"{_SPACES}*")[:1] in ("%", "％", "٪"),
        in_word=before[-1:].isalpha() or after[:1].isalpha() or (before[-1:] == "-" and before[-2:-1].isalpha()),
    )


def dates_in(text: str) -> list[date]:
    found = []
    for token in tokens_of(text, "sealed", "citation", "day", "number"):
        if token.kind == "day":
            try:
                found.append(date.fromisoformat(token.text))
            except ValueError:
                continue
    return found


def date_numbers(days: Iterable[date]) -> set[Decimal]:
    known: set[int] = set()
    for named in days:
        for day in (named - timedelta(days=1), named, named + timedelta(days=1)):
            known |= {day.year, day.year % 100, day.month, day.day, (day.month + 2) // 3, (day.month + 5) // 6, day.isocalendar().week}
    return {Decimal(number) for number in known}


def lengths_between(days: Iterable[date]) -> set[Decimal]:
    known: set[int] = set()
    for first, last in combinations(sorted(set(days))[:MAX_DATES], 2):
        gap = (last - first).days
        months = (last.year - first.year) * 12 + last.month - first.month
        known |= {gap, gap + 1, months, months + 1}
        known |= {total // 7 for total in (gap, gap + 1) if total % 7 == 0}
        known |= {total // size for total in (months, months + 1) for size in (3, 12) if total % size == 0}
    return {Decimal(number) for number in known}


def numbers_in(text: str) -> set[Decimal]:
    known = date_numbers(dates_in(text)) | {Decimal(hour % 12 or 12) for hour in _clock_hours(text)}
    for token in tokens_of(text, "sealed", "citation", "day", "number"):
        if token.kind == "number":
            values = {value for value, _ in _readings(token.text)}
            known |= values | {value * 100 for value in values if 0 < value < 1}
            known |= {Decimal(int(run)) for run in _digit_runs(token.text)[0]}
    return known
