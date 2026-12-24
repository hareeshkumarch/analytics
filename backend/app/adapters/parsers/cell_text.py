from typing import NamedTuple

from app.domain.formats import digits_end

CURRENCY_MARKS = (
    ("₹", "INR"),
    ("rs.", "INR"),
    ("rs", "INR"),
    ("inr", "INR"),
    ("us$", "USD"),
    ("usd", "USD"),
    ("$", "USD"),
    ("€", "EUR"),
    ("eur", "EUR"),
    ("£", "GBP"),
    ("gbp", "GBP"),
)
DATE_SEPARATORS = ("/", ".", "-")
MAX_OFFSET_HOURS = 14
MINUTES_PER_HOUR = 60
MAX_MICROS_DIGITS = 6


class AmountParts(NamedTuple):
    signs: int
    currency: str
    integer: str
    fraction: str
    accounting: bool
    percent: bool = False


class DateParts(NamedTuple):
    year: str
    month: str
    day: str
    first: str
    second: str
    loose_year: str
    hour: str
    minute: str
    sec: str
    micros: str
    offset_minutes: int | None = None


def _ascii_one_to_nine(character: str) -> bool:
    return "1" <= character <= "9"


def _grouped(integer: str, head_most: int, middle: int) -> bool:
    parts = integer.split(",")
    head, last, middle_parts = parts[0], parts[-1], parts[1:-1]
    if len(parts) < 2 or not 1 <= len(head) <= head_most or not _ascii_one_to_nine(head[0]):
        return False
    return len(last) == 3 and all(len(part) == middle for part in middle_parts) and all(part.isdecimal() for part in parts)


def is_grouped_integer(integer: str) -> bool:
    return integer.isdecimal() or _grouped(integer, 3, 3) or _grouped(integer, 2, 2)


def amount_parts(text: str) -> AmountParts | None:
    accounting = text.startswith("(") and text.endswith(")") and len(text) >= 2 and "(" not in text[1:-1] and ")" not in text[1:-1]
    body = text[1:-1].strip() if accounting else text
    signs = 0
    if body.startswith("-"):
        signs, body = 1, body[1:]
    percent = body.endswith("%")
    if percent:
        body = body[:-1].rstrip()
    lowered = body.lower()
    mark, currency = next(((m, code) for m, code in CURRENCY_MARKS if lowered.startswith(m)), ("", ""))
    if mark:
        body = body[len(mark) :].lstrip()
        if mark == "rs" and body.startswith("."):
            return None
    if percent and mark:
        return None
    if body.startswith("-"):
        signs, body = signs + 1, body[1:]
    integer, dot, fraction = body.partition(".")
    if not integer or not is_grouped_integer(integer) or (dot and not fraction.isdecimal()):
        return None
    return AmountParts(signs, currency, integer, fraction, accounting, percent)


def _time_parts(text: str, at: int) -> tuple[str, str, str, str] | None:
    if at == len(text):
        return "", "", "", ""
    if text[at] not in ("T", " "):
        return None
    hour_end = digits_end(text, at + 1, 2)
    if hour_end == at + 1 or text[hour_end : hour_end + 1] != ":":
        return None
    minute_end = digits_end(text, hour_end + 1, 2)
    if minute_end - hour_end - 1 != 2:
        return None
    hour, minute = text[at + 1 : hour_end], text[hour_end + 1 : minute_end]
    if minute_end == len(text):
        return hour, minute, "", ""
    if text[minute_end] != ":":
        return None
    sec_end = digits_end(text, minute_end + 1, 2)
    if sec_end - minute_end - 1 != 2:
        return None
    sec = text[minute_end + 1 : sec_end]
    if sec_end == len(text):
        return hour, minute, sec, ""
    micros_end = digits_end(text, sec_end + 1, MAX_MICROS_DIGITS)
    if text[sec_end] != "." or micros_end == sec_end + 1 or micros_end != len(text):
        return None
    return hour, minute, sec, text[sec_end + 1 : micros_end]


def _iso_day(text: str) -> tuple[str, str, str, int] | None:
    year_end = digits_end(text, 0, 4)
    if year_end != 4 or text[4:5] != "-" or digits_end(text, 5, 2) != 7 or text[7:8] != "-" or digits_end(text, 8, 2) != 10:
        return None
    return text[:4], text[5:7], text[8:10], 10


def _loose_day(text: str) -> tuple[str, str, str, int] | None:
    first_end = digits_end(text, 0, 2)
    separator = text[first_end : first_end + 1]
    if first_end == 0 or separator not in DATE_SEPARATORS:
        return None
    second_end = digits_end(text, first_end + 1, 2)
    if second_end == first_end + 1 or text[second_end : second_end + 1] != separator:
        return None
    year_end = digits_end(text, second_end + 1, 4)
    if year_end - second_end - 1 != 4:
        return None
    return text[:first_end], text[first_end + 1 : second_end], text[second_end + 1 : year_end], year_end


def _offset_minutes(sign: str, digits: str) -> int | None:
    if sign not in ("+", "-") or not digits.isdecimal() or len(digits) not in (2, 4):
        return None
    hours, minutes = int(digits[:2]), int(digits[2:] or 0)
    if hours > MAX_OFFSET_HOURS or minutes >= MINUTES_PER_HOUR:
        return None
    return (hours * MINUTES_PER_HOUR + minutes) * (1 if sign == "+" else -1)


def _without_offset(text: str, day_end: int) -> tuple[str, int | None]:
    clock = text[day_end + 1 :]
    if len(text) <= day_end or text[day_end] not in ("T", " ") or ":" not in clock:
        return text, None
    if text.endswith(("Z", "z")):
        return text[:-1].rstrip(), 0
    for size in (6, 5, 3):
        sign, tail = text[-size : -size + 1], text[-size + 1 :]
        if size == 6 and tail[2:3] != ":":
            continue
        offset = _offset_minutes(sign, tail.replace(":", "", 1) if size == 6 else tail)
        if offset is not None and len(text) - size > day_end + 1:
            return text[:-size].rstrip(), offset
    return text, None


def date_parts(text: str) -> DateParts | None:
    iso = _iso_day(text)
    if iso is not None:
        body, offset = _without_offset(text, iso[3])
        if (clock := _time_parts(body, iso[3])) is not None:
            return DateParts(iso[0], iso[1], iso[2], "", "", "", *clock, offset)
    loose = _loose_day(text)
    if loose is not None:
        body, offset = _without_offset(text, loose[3])
        if (clock := _time_parts(body, loose[3])) is not None:
            return DateParts("", "", "", loose[0], loose[1], loose[2], *clock, offset)
    return None

