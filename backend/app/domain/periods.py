import calendar
import re
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from typing import Any

MONTHS_IN = {"month": 1, "quarter": 3, "year": 12}
UNITS_IN_YEAR = {"week": 52, "month": 12, "quarter": 4, "year": 1}
CALENDAR_UNITS = ("month", "quarter", "year", "week")


def shift_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def shift_units(day: date, unit: str, count: int) -> date:
    if unit in MONTHS_IN:
        return shift_months(day, count * MONTHS_IN[unit])
    return day + timedelta(days=count * (7 if unit == "week" else 1))


def unit_start(day: date, unit: str) -> date:
    if unit == "week":
        return day - timedelta(days=day.weekday())
    if unit in MONTHS_IN:
        size = MONTHS_IN[unit]
        return date(day.year, (day.month - 1) // size * size + 1, 1)
    return day


def shift_range(start: date, end: date, unit: str, count: int, *, finished: bool) -> tuple[date, date]:
    """The same range `count` units earlier. Whole months stay whole; an unfinished one keeps its number of days."""
    following = end + timedelta(days=1)
    if finished and unit in MONTHS_IN and following.day == 1:
        moved = shift_units(following, unit, -count) - timedelta(days=1)
    else:
        moved = shift_units(end, unit, -count)
    return shift_units(start, unit, -count), moved


def year_earlier(start: date, end: date, unit: str, *, finished: bool) -> tuple[date, date]:
    if unit == "week":
        return shift_range(start, end, "week", UNITS_IN_YEAR["week"], finished=finished)
    return shift_range(start, end, "year", 1, finished=finished)


def range_step(start: date, end: date) -> tuple[str, int]:
    """How far apart such ranges follow each other: 3 months for 1 Jan – 31 Mar and for 1 Jan – 15 Mar, 10 days for 5–14 May."""
    days = (end - start).days + 1
    if start.day == 1 and days > 1:
        return "month", (end.year - start.year) * 12 + end.month - start.month + 1
    return ("week", days // 7) if days % 7 == 0 and start.weekday() == 0 else ("day", days)


def describe_range(start: date, end: date) -> str:
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if start.day == 1 and end == shift_months(start, months) - timedelta(days=1):
        if months == 12 and start.month == 1:
            return str(start.year)
        if months == 3 and start.month % 3 == 1:
            return f"Q{(start.month + 2) // 3} {start.year}"
        first = f"{start:%b}" if start.year == end.year else f"{start:%b %Y}"
        return f"{end:%b %Y}" if months == 1 else f"{first} – {end:%b %Y}"
    last = f"{end.day} {end:%b %Y}"
    if start == end:
        return last
    if months == 1:
        return f"{start.day}–{last}"
    return f"{start.day} {start:%b} – {last}" if start.year == end.year else f"{start.day} {start:%b %Y} – {last}"


def describe_unit(day: date, unit: str) -> str:
    if unit == "week":
        return f"week of {describe_range(day, day)}"
    return describe_range(day, shift_units(day, unit, 1) - timedelta(days=1))


@dataclass(frozen=True, slots=True)
class DateBoundary:
    unit: str = "day"
    offset: int = 0
    edge: str = "same"
    days: int = 0

    def resolve(self, today: date) -> date:
        day = shift_units(today, self.unit, self.offset)
        if self.edge != "same":
            day = unit_start(day, self.unit)
        if self.edge == "end":
            day = shift_units(day, self.unit, 1) - timedelta(days=1)
        return day + timedelta(days=self.days)

    def back(self, unit: str, count: int) -> "DateBoundary":
        if self.unit == unit:
            return replace(self, offset=self.offset - count)
        if self.unit == "day":
            return DateBoundary(unit, -count, "same", self.offset + self.days)
        return replace(self, offset=self.offset - count * UNITS_IN_YEAR[self.unit])


@dataclass(frozen=True, slots=True)
class RelativePeriod:
    label: str
    start: DateBoundary
    end: DateBoundary

    def resolve(self, today: date) -> tuple[date, date]:
        start = self.start.resolve(today)
        return start, max(start, self.end.resolve(today))

    def back(self, unit: str, count: int, label: str) -> "RelativePeriod":
        return RelativePeriod(label, self.start.back(unit, count), self.end.back(unit, count))

    @property
    def step(self) -> tuple[str, int] | None:
        unit, last = self.start.unit, self.end.offset if self.end.unit == self.start.unit else 0
        count = last - self.start.offset + (1 if unit == "day" or self.start.edge == "start" else 0)
        return (unit, count) if count > 0 and self.end.unit in (unit, "day") else None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RelativePeriod":
        return cls(str(data["label"]), DateBoundary(**data["start"]), DateBoundary(**data["end"]))


@dataclass(frozen=True, slots=True)
class DateWording:
    relative: bool = False
    absolute: bool = False
    units: frozenset[str] = frozenset()
    numbers: frozenset[int] = frozenset()
    days: frozenset[str] = frozenset()

    @property
    def rolls_forward(self) -> bool:
        return self.relative and not self.absolute


_UNIT_WORDS = {
    "day": r"days?|daily|today|yesterday|dod",
    "week": r"weeks?|weekly|wtd|wow",
    "month": r"months?|monthly|mtd|mom",
    "quarter": r"quarters?|quarterly|qtd|qoq",
    "year": r"years?|yearly|annual(?:ly)?|ytd|yoy",
}
_UNIT = re.compile(r"\b(?:" + "|".join(f"(?P<{unit}>{words})" for unit, words in _UNIT_WORDS.items()) + r")\b", re.IGNORECASE)
_NUMBER_WORDS = {
    word: number
    for number, word in enumerate(("two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"), start=2)
}
_NUMBER = re.compile(r"\b(\d{1,3}|" + "|".join(_NUMBER_WORDS) + r")\b", re.IGNORECASE)
_RELATIVE = re.compile(
    r"\b(?:this|last|past|previous|prior|current|recent|trailing|rolling)\s+(?:[\w-]+\s+){0,2}?(?:days?|weeks?|months?|quarters?|years?)\b"
    r"|\b(?:today|yesterday|recently|currently|right now|so far|to date|[wmqy]td|dod|wow|mom|qoq|yoy|ago)\b"
    r"|\b(?:day|week|month|quarter|year)[\s-](?:over|on)[\s-](?:day|week|month|quarter|year)\b",
    re.IGNORECASE,
)
_ABSOLUTE = re.compile(
    r"\b(?:(?:19|20)\d{2}|q[1-4]|h[12]|fy\s?\d{2,4}|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|\b(?:in|since|during|for|from|until|through|of|last)\s+may\b",
    re.IGNORECASE,
)
_NAMED_DAY = re.compile(r"\b(?:today|yesterday)\b", re.IGNORECASE)
_MAY = re.compile(r"\bMay\b(?!\s+(?:I|we|you)\b)")


def read_date_wording(text: str) -> DateWording:
    numbers = {int(n) if n.isdigit() else _NUMBER_WORDS[n.lower()] for n in _NUMBER.findall(text)}
    return DateWording(
        relative=_RELATIVE.search(text) is not None,
        absolute=_ABSOLUTE.search(text) is not None or _MAY.search(text) is not None,
        units=frozenset(str(match.lastgroup) for match in _UNIT.finditer(text)),
        numbers=frozenset(n for n in numbers if n > 0),
        days=frozenset(word.lower() for word in _NAMED_DAY.findall(text)),
    )


@dataclass(frozen=True, slots=True)
class PeriodCandidate:
    unit: str
    count: int
    period: RelativePeriod
    comparisons: tuple[RelativePeriod, ...]


_CALENDAR_COUNTS = {"month": 36, "quarter": 12, "year": 10, "week": 53}
_ROLLING_COUNTS = frozenset({1, 2, 3, 4, 6, 12, 18, 24})
_COMMON_DAYS = frozenset({1, 7, 14, 28, 30, 60, 90, 180, 365})
MAX_NAMED_COUNT = 120
MAX_NAMED_DAYS = 1100
_LAST_DAYS = (("today", 0), ("yesterday", -1))


def _comparisons(period: RelativePeriod, unit: str, count: int) -> tuple[RelativePeriod, ...]:
    before = f"the {unit} before" if count == 1 else f"the {count} {unit}s before"
    return (period.back(unit, count, before), period.back("year", 1, "a year earlier"))


def _calendar_candidates(unit: str, counts: Iterable[int]) -> Iterator[PeriodCandidate]:
    start, end = DateBoundary(unit, 0, "start"), DateBoundary(unit, 0, "end")
    last_unit = RelativePeriod(f"last {unit}", start.back(unit, 1), end.back(unit, 1))
    for count in counts:
        full = RelativePeriod(f"last {unit}" if count == 1 else f"last {count} {unit}s", start.back(unit, count), end.back(unit, 1))
        yield PeriodCandidate(unit, count, full, _comparisons(full, unit, count))
    current = RelativePeriod(f"this {unit}", start, end)
    yield PeriodCandidate(unit, 1, current, _comparisons(current, unit, 1))
    for label, offset in ((f"{unit} to date", 0), (f"{unit} to date, through yesterday", -1)):
        to_date = RelativePeriod(label, start, DateBoundary("day", offset))
        yield PeriodCandidate(unit, 1, to_date, (*_comparisons(to_date, unit, 1), last_unit))
    for count in counts:
        if count == 1:
            continue
        running = RelativePeriod(f"last {count} {unit}s, including this one", start.back(unit, count - 1), end)
        yield PeriodCandidate(unit, count, running, _comparisons(running, unit, count))
        for name, offset in _LAST_DAYS:
            so_far = RelativePeriod(f"last {count} {unit}s, up to {name}", running.start, DateBoundary("day", offset))
            yield PeriodCandidate(unit, count, so_far, _comparisons(so_far, unit, count))


def _rolling_candidates(unit: str, counts: Iterable[int]) -> Iterator[PeriodCandidate]:
    for count in counts:
        span = unit if count == 1 else f"{count} {unit}s"
        for name, offset in _LAST_DAYS:
            for extra in (0, 1):
                start = DateBoundary(unit, -count, "same", offset + extra)
                period = RelativePeriod(f"the {span} up to {name}", start, DateBoundary("day", offset))
                earlier, year_earlier = _comparisons(period, unit, count)
                adjacent = replace(earlier, end=replace(start, days=start.days - 1))
                yield PeriodCandidate(unit, count, period, (adjacent, earlier, year_earlier))


def _day_candidates(counts: Iterable[int]) -> Iterator[PeriodCandidate]:
    for count in counts:
        for name, offset in _LAST_DAYS:
            label = name if count == 1 else f"last {count} days" if offset == 0 else f"last {count} days, through yesterday"
            period = RelativePeriod(label, DateBoundary("day", offset - count + 1), DateBoundary("day", offset))
            week_earlier = (period.back("day", 7, "a week earlier"),) if count < 7 else ()
            yield PeriodCandidate("day", count, period, (*_comparisons(period, "day", count), *week_earlier))


def _candidates(wording: DateWording) -> Iterator[PeriodCandidate]:
    named = {n for n in wording.numbers if n <= MAX_NAMED_COUNT}
    for unit in CALENDAR_UNITS:
        yield from _calendar_candidates(unit, sorted({*range(1, _CALENDAR_COUNTS[unit] + 1), *named, *(n + 1 for n in named)}))
    for unit in ("month", "year"):
        yield from _rolling_candidates(unit, sorted(_ROLLING_COUNTS | named))
    asked_days = {days for n in wording.numbers for days in (n, 7 * n) if days <= MAX_NAMED_DAYS}
    yield from _day_candidates(sorted({n + extra for n in _COMMON_DAYS | asked_days for extra in (0, 1)}))


def _up_to(period: RelativePeriod) -> RelativePeriod:
    if period.end.edge == "end":
        return replace(period, label=f"up to the end of {period.label}")
    return replace(period, label="up to today" if period.end.offset == 0 else "up to yesterday")


def match_period(start: date | None, end: date | None, today: date, wording: DateWording) -> list[PeriodCandidate]:
    found: list[PeriodCandidate] = []
    for candidate in _candidates(wording):
        first, last = candidate.period.resolve(today)
        if start is None:
            if last == end and candidate.count == 1:
                found.append(replace(candidate, period=_up_to(candidate.period)))
        elif first == start and (last == end if end is not None else last >= today):
            found.append(candidate)
    counts = wording.numbers | {1}
    return sorted(found, key=lambda c: (c.period.label not in wording.days, c.unit not in wording.units, c.count not in counts))


def match_comparison(
    current: tuple[date | None, date | None], previous: tuple[date | None, date | None], today: date, wording: DateWording
) -> tuple[RelativePeriod, RelativePeriod] | None:
    for candidate in match_period(*current, today, wording):
        earlier = matching_comparison(candidate, previous, today)
        if earlier is not None:
            return candidate.period, earlier
    return None


def matching_comparison(candidate: PeriodCandidate, earlier: tuple[date | None, date | None], today: date) -> RelativePeriod | None:
    return next((period for period in candidate.comparisons if period.resolve(today) == earlier), None)
