from collections.abc import Callable, Iterator
from dataclasses import dataclass

EVIDENCE_PREFIX = "ev_"
EVIDENCE_HEX_CHARS = 12
EVIDENCE_ID_CHARS = len(EVIDENCE_PREFIX) + EVIDENCE_HEX_CHARS
MAX_SEALED_ROW_DIGITS = 4
MAX_SEALED_COLUMN_CHARS = 200
NUMBER_MARKS = frozenset(".,'’٫٬\u00a0\u202f\u2009")
_HEX = frozenset("0123456789abcdef")


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    start: int
    end: int
    text: str
    ids: tuple[str, ...] = ()
    row: int = 0
    column: str = ""


def is_word_char(character: str) -> bool:
    return character.isalnum() or character == "_"


def _digits_end(text: str, at: int, most: int | None = None) -> int:
    end = at
    while end < len(text) and text[end].isdecimal() and (most is None or end - at < most):
        end += 1
    return end


def evidence_id_at(text: str, at: int) -> str:
    if not text.startswith(EVIDENCE_PREFIX, at):
        return ""
    candidate = text[at : at + EVIDENCE_ID_CHARS]
    return candidate if len(candidate) == EVIDENCE_ID_CHARS and all(c in _HEX for c in candidate[len(EVIDENCE_PREFIX) :]) else ""


def is_evidence_id(text: str) -> bool:
    return len(text) == EVIDENCE_ID_CHARS and evidence_id_at(text, 0) == text


def evidence_ids_in(text: str) -> list[str]:
    found: list[str] = []
    at = text.find(EVIDENCE_PREFIX)
    while at >= 0:
        evidence_id = evidence_id_at(text, at)
        if evidence_id:
            found.append(evidence_id)
            at += EVIDENCE_ID_CHARS
        else:
            at += 1
        at = text.find(EVIDENCE_PREFIX, at)
    return found


def _skip_spaces(text: str, at: int) -> int:
    while at < len(text) and text[at].isspace():
        at += 1
    return at


def _citation_at(text: str, at: int) -> Token | None:
    if text[at : at + 1] != "[":
        return None
    ids: list[str] = []
    cursor = at + 1
    while True:
        evidence_id = evidence_id_at(text, cursor)
        if not evidence_id:
            return None
        ids.append(evidence_id)
        cursor += EVIDENCE_ID_CHARS
        after = _skip_spaces(text, cursor)
        if text[cursor : cursor + 1] == "]":
            return Token("citation", at, cursor + 1, text[at : cursor + 1], tuple(ids))
        if text[after : after + 1] != ",":
            return None
        cursor = _skip_spaces(text, after + 1)


def _sealed_at(text: str, at: int) -> Token | None:
    if not text.startswith("{{", at):
        return None
    evidence_id = evidence_id_at(text, at + 2)
    cursor = at + 2 + EVIDENCE_ID_CHARS
    if not evidence_id or not text.startswith(".r", cursor):
        return None
    row_end = _digits_end(text, cursor + 2, MAX_SEALED_ROW_DIGITS)
    if row_end == cursor + 2 or text[row_end : row_end + 1] != ".":
        return None
    column_start = row_end + 1
    end = column_start
    while end < len(text) and end - column_start < MAX_SEALED_COLUMN_CHARS and text[end] not in "{}\n":
        end += 1
    if end == column_start or not text.startswith("}}", end):
        return None
    row = int(text[cursor + 2 : row_end])
    return Token("sealed", at, end + 2, text[at : end + 2], (evidence_id,), row, text[column_start:end])


def _day_at(text: str, at: int) -> Token | None:
    shape = (4, 2, 2)
    cursor = at
    for index, width in enumerate(shape):
        end = _digits_end(text, cursor, width)
        if end - cursor != width:
            return None
        cursor = end
        if index < len(shape) - 1:
            if text[cursor : cursor + 1] != "-":
                return None
            cursor += 1
    if cursor < len(text) and text[cursor].isdecimal():
        return None
    return Token("day", at, cursor, text[at:cursor])


def _space_grouped_at(text: str, at: int) -> Token | None:
    if at > 0 and (is_word_char(text[at - 1]) or text[at - 1] in ".,"):
        return None
    head = _digits_end(text, at, 3)
    if head == at or (head < len(text) and text[head].isdecimal()):
        return None
    group_ends: list[int] = []
    cursor = head
    while text[cursor : cursor + 1] == " " and _digits_end(text, cursor + 1, 4) - cursor - 1 == 3:
        cursor += 4
        group_ends.append(cursor)
    for end in reversed(group_ends):
        fraction = _digits_end(text, end + 1) if text[end : end + 1] in (".", ",") else end
        for candidate in (fraction, end) if fraction > end + 1 else (end,):
            if candidate >= len(text) or not is_word_char(text[candidate]):
                return Token("number", at, candidate, text[at:candidate])
    return None


def _plain_number_at(text: str, at: int) -> Token | None:
    cursor = _digits_end(text, at)
    if cursor == at:
        return None
    while cursor < len(text) and text[cursor] in NUMBER_MARKS:
        following = _digits_end(text, cursor + 1)
        if following == cursor + 1:
            break
        cursor = following
    return Token("number", at, cursor, text[at:cursor])


_READERS: tuple[tuple[str, Callable[[str, int], Token | None]], ...] = (
    ("sealed", _sealed_at),
    ("citation", _citation_at),
    ("day", _day_at),
    ("number", _space_grouped_at),
    ("number", _plain_number_at),
)
ALL_KINDS = ("sealed", "citation", "day", "number")


def tokens(text: str, kinds: tuple[str, ...] = ALL_KINDS) -> Iterator[Token]:
    readers = [read for kind, read in _READERS if kind in kinds]
    at = 0
    while at < len(text):
        found = next((token for read in readers if (token := read(text, at)) is not None), None)
        if found is None:
            at += 1
            continue
        yield found
        at = found.end


def tokens_of(text: str, *kinds: str) -> list[Token]:
    return list(tokens(text, kinds))


def replace_tokens(text: str, kinds: tuple[str, ...], replacement: Callable[[Token], str]) -> str:
    pieces: list[str] = []
    end = 0
    for token in tokens(text, kinds):
        pieces.append(text[end : token.start])
        pieces.append(replacement(token))
        end = token.end
    pieces.append(text[end:])
    return "".join(pieces)


def without_citations(text: str, gap: str = "") -> str:
    return replace_tokens(text, ("citation",), lambda _: gap)


def bold_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    at = text.find("**")
    while at >= 0:
        close = text.find("**", at + 3)
        if close < 0:
            break
        spans.append((at + 2, close))
        at = text.find("**", close + 2)
    return spans


def collapse_spaces(text: str) -> str:
    return " ".join(text.split())


def collapse_line_breaks(text: str) -> str:
    pieces: list[str] = []
    in_break = False
    for character in text:
        breaks = character in "\r\n\t"
        if not (breaks and in_break):
            pieces.append(" " if breaks else character)
        in_break = breaks
    return "".join(pieces)


_LIST_MARKS = "-*+•>"
_SENTENCE_MARKS = ".!?।؟"
_CLOSING_MARKS = "。！？"
_TIGHT_MARKS = ".,:;!?"
MAX_HEADING_LEVEL = 6
MAX_LIST_NUMBER_DIGITS = 3


def _marker_end(line: str, at: int) -> int:
    if line[at : at + 1] in tuple(_LIST_MARKS) and line[at + 1 : at + 2].isspace():
        return at + 1
    hashes = at
    while hashes < len(line) and line[hashes] == "#" and hashes - at < MAX_HEADING_LEVEL:
        hashes += 1
    if hashes > at and line[hashes : hashes + 1].isspace():
        return hashes
    cursor = at
    while cursor < len(line) and line[cursor] == "*" and cursor - at < 2:
        cursor += 1
    digits = _digits_end(line, cursor, MAX_LIST_NUMBER_DIGITS)
    if digits == cursor or line[digits : digits + 1] not in (".", ")"):
        return -1
    end = digits + 1
    while end < len(line) and line[end] == "*" and end - digits - 1 < 2:
        end += 1
    return end if line[end : end + 1].isspace() else -1


def line_body_start(line: str) -> int:
    at = _skip_spaces(line, 0)
    while (end := _marker_end(line, at)) >= 0:
        at = _skip_spaces(line, end)
    return at


def sentences(text: str) -> list[str]:
    pieces: list[str] = []
    start = at = 0
    while at < len(text):
        if at > 0 and text[at - 1] in _CLOSING_MARKS:
            pieces.append(text[start:at])
            start = at
        if at > 0 and text[at - 1] in _SENTENCE_MARKS and text[at].isspace():
            end = _skip_spaces(text, at)
            following = text[end : end + 1]
            if following and not (("a" <= following <= "z") or ("0" <= following <= "9") or following == "["):
                pieces.append(text[start:at])
                start = at = end
                continue
            at = end
            continue
        at += 1
    if text and text[-1] in _CLOSING_MARKS and start < len(text):
        pieces.append(text[start:])
        start = len(text)
    pieces.append(text[start:])
    return pieces


def has_word(text: str, word: str) -> bool:
    if not word:
        return False
    lowered = word.lower()
    for at in range(len(text) - len(word) + 1):
        if text[at : at + len(word)].lower() != lowered:
            continue
        end = at + len(word)
        if (at == 0 or not is_word_char(text[at - 1])) and (end == len(text) or not is_word_char(text[end])):
            return True
    return False


def tighten_spaces(text: str) -> str:
    pieces: list[str] = []
    at = 0
    while at < len(text):
        if not text[at].isspace():
            pieces.append(text[at])
            at += 1
            continue
        end = _skip_spaces(text, at)
        if text[end : end + 1] not in tuple(_TIGHT_MARKS):
            pieces.append(text[end - 1])
        at = end
    return "".join(pieces)


_SEGMENT_MARKS = ".!?;:"


def segments(text: str) -> list[str]:
    pieces: list[str] = []
    start = at = 0
    while at < len(text):
        if at > 0 and text[at - 1] in _SEGMENT_MARKS and text[at].isspace():
            end = _skip_spaces(text, at)
        elif text[at] == "\n":
            end = at
            while end < len(text) and text[end] == "\n":
                end += 1
        else:
            at += 1
            continue
        pieces.append(text[start:at])
        start = at = end
    pieces.append(text[start:])
    return pieces
