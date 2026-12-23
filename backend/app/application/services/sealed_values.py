"""Values the data policy keeps from the model reach the person: the model writes a placeholder, the app fills it in."""

from collections.abc import Iterable
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from app.application.services.text_scan import Token, replace_tokens

PLACEHOLDER_OPEN = "{{"
MAX_OPEN_PLACEHOLDER_CHARS = 240
NOT_AVAILABLE = "(value not available)"
NO_VALUE = "(no value)"
_CENTS = Decimal("0.01")


def sealed_cell(evidence: dict[str, dict[str, Any]], evidence_id: str, row: int, column: str) -> tuple[bool, Any]:
    item = evidence.get(evidence_id)
    columns, rows = (item.get("columns") or [], item.get("rows") or []) if item else ([], [])
    if column not in columns or not 0 <= row < len(rows):
        return False, None
    return True, rows[row][columns.index(column)]


def shown_value(value: Any) -> str:
    if value is None:
        return NO_VALUE
    if isinstance(value, (bool, str)) or not isinstance(value, (int, float, Decimal)):
        return str(value)
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return str(value)
    if not number.is_finite():
        return str(value)
    if number == number.to_integral_value():
        return f"{int(number):,}"
    return f"{number.quantize(_CENTS, rounding=ROUND_HALF_UP):,}" if abs(number) >= 1 else f"{number.normalize():f}"


def fill_sealed(text: str, evidence: Iterable[dict[str, Any]]) -> str:
    if PLACEHOLDER_OPEN not in text:
        return text
    by_id = {str(item.get("evidence_id")): item for item in evidence}

    def _value(token: Token) -> str:
        found, value = sealed_cell(by_id, token.ids[0], token.row, token.column)
        return shown_value(value) if found else NOT_AVAILABLE

    return replace_tokens(text, ("sealed",), _value)


def open_placeholder_at(text: str) -> int:
    """Where a placeholder starts that the text does not close yet, or the text's length."""
    start = text.rfind(PLACEHOLDER_OPEN)
    if start < 0 or "}}" in text[start:] or len(text) - start > MAX_OPEN_PLACEHOLDER_CHARS:
        return len(text) - 1 if text.endswith("{") else len(text)
    return start
