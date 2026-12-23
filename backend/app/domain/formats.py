from collections.abc import Callable, Sequence

DAY_TEXT_CHARS = 10


def digits_end(text: str, at: int, most: int | None = None) -> int:
    end = at
    while end < len(text) and text[end].isdecimal() and (most is None or end - at < most):
        end += 1
    return end


def _exact_digits(text: str, at: int, count: int) -> int | None:
    end = digits_end(text, at, count)
    return end if end - at == count and not (end < len(text) and text[end].isdecimal()) else None


def _shaped(text: str, at: int, shape: Sequence[tuple[int, str]]) -> int | None:
    cursor = at
    for count, after in shape:
        end = _exact_digits(text, cursor, count)
        if end is None:
            return None
        cursor = end
        if after:
            if text[cursor : cursor + 1] != after:
                return None
            cursor += 1
    return cursor


def _fraction_end(text: str, at: int, allowed: Callable[[str], bool] = str.isdecimal) -> int:
    if text[at : at + 1] != ".":
        return at
    end = at + 1
    while end < len(text) and allowed(text[end]):
        end += 1
    return end if end > at + 1 else at


def _clock_end(text: str, at: int, *, seconds_optional: bool = True) -> int | None:
    if text[at : at + 1] not in ("T", " "):
        return None
    minutes = _shaped(text, at + 1, ((2, ":"), (2, "")))
    if minutes is None:
        return None
    seconds = _shaped(text, minutes + 1, ((2, ""),)) if text[minutes : minutes + 1] == ":" else None
    if seconds is None:
        return minutes if seconds_optional else None
    return _fraction_end(text, seconds)


def date_bound(text: str) -> tuple[str, str] | None:
    """An ISO date, optionally with a time: ("2026-03-01", " 10:30:00.5")."""
    day = _shaped(text, 0, ((4, "-"), (2, "-"), (2, "")))
    if day is None:
        return None
    if day == len(text):
        return text[:day], ""
    clock = _clock_end(text, day)
    return (text[:day], text[day:]) if clock == len(text) else None


def _clock_is(clock: str, hour: str, minute: str, second: str, fraction: Callable[[str], bool]) -> bool:
    if clock[:1] not in ("T", " ") or clock[1:6] != f"{hour}:{minute}":
        return False
    rest = clock[6:]
    if not rest:
        return True
    if rest[:3] != f":{second}":
        return False
    tail = rest[3:]
    return not tail or (tail[0] == "." and len(tail) > 1 and all(fraction(c) for c in tail[1:]))


def is_midnight(clock: str) -> bool:
    return _clock_is(clock, "00", "00", "00", lambda c: c == "0")


def is_end_of_day(clock: str) -> bool:
    return _clock_is(clock, "23", "59", "59", str.isdecimal)


def is_iso_moment(text: str) -> bool:
    """A year and month, a date, or a date and time as ISO writes them: 2026-03, 2026-03-01, 2026-03-01T10:30:15.5."""
    month = _shaped(text, 0, ((4, "-"), (2, "")))
    if month is None:
        return False
    if month == len(text):
        return True
    cursor = month
    if text[cursor : cursor + 1] == "-":
        day = _shaped(text, cursor + 1, ((2, ""),))
        if day is None:
            return False
        cursor = day
    if cursor == len(text):
        return True
    clock = _clock_end(text, cursor)
    return clock == len(text)


def is_zero_date(text: str) -> bool:
    if not text.startswith("0000-00-00"):
        return False
    clock = text[DAY_TEXT_CHARS:]
    return not clock or (clock[:1] in ("T", " ") and clock[1:9] == "00:00:00" and (len(clock) == 9 or is_midnight(clock)))


def is_decimal_text(text: str) -> bool:
    """-12, 3.5 or 1.2e-3: a number as a program writes it."""
    body = text[1:] if text.startswith("-") else text
    whole = digits_end(body, 0)
    if whole == 0:
        return False
    cursor = _fraction_end(body, whole)
    if cursor < len(body) and body[cursor] in "eE":
        sign = cursor + 2 if body[cursor + 1 : cursor + 2] in ("+", "-") else cursor + 1
        end = digits_end(body, sign)
        cursor = end if end > sign else cursor
    return cursor == len(body)


def without_control_runs(text: str, replacement: str = " ") -> str:
    pieces: list[str] = []
    in_run = False
    for character in text:
        control = ord(character) < 0x20 or ord(character) == 0x7F
        if not (control and in_run):
            pieces.append(replacement if control else character)
        in_run = control
    return "".join(pieces)


def replace_outside(text: str, keep: Callable[[str], bool], replacement: str, *, collapse: bool = False) -> str:
    pieces: list[str] = []
    in_run = False
    for character in text:
        kept = keep(character)
        if kept or not (collapse and in_run):
            pieces.append(character if kept else replacement)
        in_run = not kept
    return "".join(pieces)


def ascii_word_char(character: str) -> bool:
    return character.isascii() and (character.isalnum() or character == "_")
