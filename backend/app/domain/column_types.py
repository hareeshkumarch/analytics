import re
from typing import Literal

ColumnKind = Literal["number", "date", "boolean", "text"]

NUMERIC_TYPE = re.compile(r"^(u?int(8|16|32|64)?|halffloat|float(16|32|64)?|double|decimal(32|64|128|256)?|numeric|real)\b")
TEMPORAL_TYPE = re.compile(r"^(date(32|64)?|timestamp)\b")
_DICTIONARY_TYPE = re.compile(r"^dictionary<values=([^,>]+)")


def plain_type(arrow_type: str) -> str:
    name = arrow_type.lower().strip()
    dictionary = _DICTIONARY_TYPE.match(name)
    return dictionary.group(1).strip() if dictionary else name


def column_kind(arrow_type: str) -> ColumnKind:
    name = plain_type(arrow_type)
    if NUMERIC_TYPE.match(name):
        return "number"
    if TEMPORAL_TYPE.match(name):
        return "date"
    return "boolean" if name.startswith("bool") else "text"
