from typing import Literal

ColumnKind = Literal["number", "date", "boolean", "text"]

NUMERIC_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("uint", ("8", "16", "32", "64", "")),
    ("int", ("8", "16", "32", "64", "")),
    ("halffloat", ("",)),
    ("float", ("16", "32", "64", "")),
    ("double", ("",)),
    ("decimal", ("32", "64", "128", "256", "")),
    ("numeric", ("",)),
    ("real", ("",)),
)
TEMPORAL_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (("date", ("32", "64", "")), ("timestamp", ("",)))
DICTIONARY_PREFIX = "dictionary<values="


def _word_char(character: str) -> bool:
    return character.isalnum() or character == "_"


def _starts_with_type(name: str, families: tuple[tuple[str, tuple[str, ...]], ...]) -> bool:
    for family, widths in families:
        for width in widths:
            head = family + width
            if name.startswith(head) and not (len(name) > len(head) and _word_char(name[len(head)])):
                return True
    return False


def plain_type(arrow_type: str) -> str:
    name = arrow_type.lower().strip()
    if not name.startswith(DICTIONARY_PREFIX):
        return name
    values = name[len(DICTIONARY_PREFIX) :]
    end = 0
    while end < len(values) and values[end] not in ",>":
        end += 1
    return values[:end].strip() if end else name


def column_kind(arrow_type: str) -> ColumnKind:
    name = plain_type(arrow_type)
    if _starts_with_type(name, NUMERIC_TYPES):
        return "number"
    if _starts_with_type(name, TEMPORAL_TYPES):
        return "date"
    return "boolean" if name.startswith("bool") else "text"
