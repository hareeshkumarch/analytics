from collections.abc import Callable

MAX_HEADING_LEVEL = 6
MIN_RULE_DASHES = 2
CITATION_PREFIXES = ("ev_", "claim_")


def _rest_after_space(text: str, at: int) -> str | None:
    if at >= len(text) or not text[at].isspace():
        return None
    rest = text[at:].lstrip()
    return rest or None


def heading(line: str) -> tuple[int, str] | None:
    level = len(line) - len(line.lstrip("#"))
    if not 1 <= level <= MAX_HEADING_LEVEL:
        return None
    rest = _rest_after_space(line, level)
    return (level, rest) if rest is not None else None


def bullet_item(line: str) -> str | None:
    return _rest_after_space(line, 1) if line[:1] in ("-", "*", "+") else None


def numbered_item(line: str) -> str | None:
    digits = 0
    while digits < len(line) and line[digits].isdecimal():
        digits += 1
    if digits == 0 or line[digits : digits + 1] != ".":
        return None
    return _rest_after_space(line, digits + 1)


def _is_rule_cell(cell: str) -> bool:
    body = cell.strip()
    body = body[1:] if body.startswith(":") else body
    body = body[:-1] if body.endswith(":") else body
    return len(body) >= MIN_RULE_DASHES and set(body) == {"-"}


def is_table_rule(line: str) -> bool:
    body = line.strip()
    body = body[1:] if body.startswith("|") else body
    cells = body.split("|")
    if len(cells) < 2 or not all(_is_rule_cell(cell) for cell in cells[:-1]):
        return False
    return not cells[-1].strip() or _is_rule_cell(cells[-1])


def is_plain_number(text: str) -> bool:
    body = text[1:] if text[:1] in ("+", "-") else text
    mantissa, exponent = body, None
    for mark in ("e", "E"):
        if mark in body:
            mantissa, _, exponent = body.partition(mark)
            break
    whole, dot, fraction = mantissa.partition(".")
    if whole:
        readable = whole.isdecimal() and (not fraction or fraction.isdecimal())
    else:
        readable = bool(dot) and fraction.isdecimal()
    if not readable or exponent is None:
        return readable
    power = exponent[1:] if exponent[:1] in ("+", "-") else exponent
    return power.isdecimal()


def code_spans(text: str) -> list[tuple[bool, str]]:
    pieces: list[tuple[bool, str]] = []
    start = at = 0
    while at < len(text):
        if text[at] == "`":
            close = at + 1
            while close < len(text) and text[close] not in "`\n":
                close += 1
            if close < len(text) and text[close] == "`" and close > at + 1:
                pieces.append((False, text[start:at]))
                pieces.append((True, text[at : close + 1]))
                start = at = close + 1
                continue
        at += 1
    pieces.append((False, text[start:]))
    return pieces


def _replace_spans(text: str, find: Callable[[str, int], tuple[int, int, int] | None], render: Callable[[str], str]) -> str:
    pieces: list[str] = []
    start = at = 0
    while at < len(text):
        found = find(text, at)
        if found is None:
            at += 1
            continue
        inner_start, inner_end, end = found
        pieces.append(text[start:at])
        pieces.append(render(text[inner_start:inner_end]))
        start = at = end
    pieces.append(text[start:])
    return "".join(pieces)


def _bold_at(text: str, at: int) -> tuple[int, int, int] | None:
    if not text.startswith("**", at):
        return None
    close = text.find("**", at + 3)
    newline = text.find("\n", at + 2)
    if close < 0 or (0 <= newline < close):
        return None
    return at + 2, close, close + 2


def _italic_at(text: str, at: int) -> tuple[int, int, int] | None:
    if text[at] != "*" or (at > 0 and text[at - 1] == "*"):
        return None
    close = at + 1
    while close < len(text) and text[close] not in "*\n":
        close += 1
    if close == at + 1 or close >= len(text) or text[close] != "*" or text[close + 1 : close + 2] == "*":
        return None
    return at + 1, close, close + 1


def _citation_at(text: str, at: int) -> tuple[int, int, int] | None:
    if text[at] != "[":
        return None
    for prefix in CITATION_PREFIXES:
        if text.startswith(prefix, at + 1):
            end = at + 1 + len(prefix)
            while end < len(text) and (text[end].isascii() and (text[end].isalnum() or text[end] == "_")):
                end += 1
            if end > at + 1 + len(prefix) and text[end : end + 1] == "]":
                return at + 1, end, end + 1
    return None


def replace_bold(text: str, render: Callable[[str], str]) -> str:
    return _replace_spans(text, _bold_at, render)


def replace_italic(text: str, render: Callable[[str], str]) -> str:
    return _replace_spans(text, _italic_at, render)


def replace_citations(text: str, render: Callable[[str], str]) -> str:
    return _replace_spans(text, _citation_at, render)
