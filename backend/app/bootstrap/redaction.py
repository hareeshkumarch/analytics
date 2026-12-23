from collections.abc import Callable

REDACTED = "[REDACTED]"
KEY_PREFIXES = ("sk-ant", "sk-proj", "nvapi", "xai", "gsk", "sk", "pk", "rk")
GOOGLE_KEY_PREFIX = "AIza"
SECRET_NAMES = ("bearer", "token", "api_key", "api-key", "apikey", "password", "secret")
MIN_KEY_CHARS = 8
MIN_GOOGLE_KEY_CHARS = 20
MIN_SECRET_CHARS = 6
MAX_REQUEST_ID_CHARS = 64
_VALUE_STOPS = frozenset("'\"\\,;&}")
_QUOTES = ("'", '"')


def _word(character: str) -> bool:
    return character.isalnum() or character == "_"


def _starts_word(text: str, at: int) -> bool:
    return at == 0 or not _word(text[at - 1])


def _run(text: str, at: int, allowed: Callable[[str], bool]) -> int:
    while at < len(text) and allowed(text[at]):
        at += 1
    return at


def _key_char(character: str) -> bool:
    return character.isascii() and (character.isalnum() or character in "_.-")


def _google_char(character: str) -> bool:
    return character.isascii() and (character.isalnum() or character in "_-")


def _secret_char(character: str) -> bool:
    return not character.isspace() and character not in _VALUE_STOPS


def _sweep(text: str, find: Callable[[str, int], tuple[int, int] | None]) -> str:
    pieces: list[str] = []
    start = at = 0
    while at < len(text):
        found = find(text, at)
        if found is None:
            at += 1
            continue
        keep, end = found
        pieces.append(text[start:keep])
        pieces.append(REDACTED)
        start = at = end
    pieces.append(text[start:])
    return "".join(pieces)


def _provider_key(text: str, at: int) -> tuple[int, int] | None:
    if not _starts_word(text, at):
        return None
    for prefix in KEY_PREFIXES:
        separator = at + len(prefix)
        if text.startswith(prefix, at) and text[separator : separator + 1] in ("-", "_"):
            end = _run(text, separator + 1, _key_char)
            if end - separator - 1 >= MIN_KEY_CHARS:
                return at, end
    return None


def _google_key(text: str, at: int) -> tuple[int, int] | None:
    if not (_starts_word(text, at) and text.startswith(GOOGLE_KEY_PREFIX, at)):
        return None
    end = _run(text, at + len(GOOGLE_KEY_PREFIX), _google_char)
    return (at, end) if end - at - len(GOOGLE_KEY_PREFIX) >= MIN_GOOGLE_KEY_CHARS else None


def _quote_end(text: str, at: int) -> int:
    if text[at : at + 1] == "\\" and text[at + 1 : at + 2] in _QUOTES:
        return at + 2
    return at + 1 if text[at : at + 1] in _QUOTES else at


def _assigned_at(text: str, at: int) -> int | None:
    cursor = _run(text, _quote_end(text, at), str.isspace)
    if text[cursor : cursor + 1] not in ("=", ":"):
        return None
    return _quote_end(text, _run(text, cursor + 1, str.isspace))


def _named_secret(text: str, at: int) -> tuple[int, int] | None:
    if not _starts_word(text, at):
        return None
    for name in SECRET_NAMES:
        after = at + len(name)
        if text[at:after].lower() != name:
            continue
        starts = [_assigned_at(text, after)]
        if name == "bearer":
            spaced = _run(text, after, str.isspace)
            starts.append(_quote_end(text, spaced) if spaced > after else None)
        for value in starts:
            if value is not None and _run(text, value, _secret_char) - value >= MIN_SECRET_CHARS:
                return value, _run(text, value, _secret_char)
    return None


def _url_password(text: str, at: int) -> tuple[int, int] | None:
    if not text.startswith("://", at):
        return None
    user_end = _run(text, at + 3, lambda c: c not in ":/@" and not c.isspace())
    if user_end == at + 3 or text[user_end : user_end + 1] != ":":
        return None
    password_end = _run(text, user_end + 1, lambda c: c not in "@/" and not c.isspace())
    if password_end == user_end + 1 or text[password_end : password_end + 1] != "@":
        return None
    return user_end + 1, password_end


def redact_secrets(text: str) -> str:
    for find in (_provider_key, _google_key, _named_secret, _url_password):
        text = _sweep(text, find)
    return text


def is_safe_request_id(raw: str) -> bool:
    return 0 < len(raw) <= MAX_REQUEST_ID_CHARS and all(c.isascii() and (c.isalnum() or c in "._-") for c in raw)
