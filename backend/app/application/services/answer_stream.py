import time
from collections.abc import Callable
from typing import Any

from app.domain.events import EventType

FLUSH_CHARS = 120
FLUSH_SECONDS = 0.25


class AnswerStream:
    """Shows an answer while a model writes it, and leaves the page with exactly the final text."""

    def __init__(self, emit: Callable[[EventType, dict[str, Any]], None]) -> None:
        self._emit = emit
        self._shown = ""
        self._pending = ""
        self._page_is_clear = False
        self._flushed_at = time.monotonic()

    def write(self, piece: str) -> None:
        if not self._page_is_clear:
            self._clear_page()
        self._pending += piece
        if len(self._pending) >= FLUSH_CHARS or time.monotonic() - self._flushed_at >= FLUSH_SECONDS:
            self._flush()

    def rewrite(self) -> None:
        self._page_is_clear = False

    def restart(self) -> None:
        self._pending = ""
        if self._shown:
            self._clear_page()

    def finish(self, text: str) -> None:
        self._flush()
        if self._shown.strip() != text:
            self._clear_page()
            self._pending = text
            self._flush()

    def _clear_page(self) -> None:
        self._emit(EventType.ANSWER_RESET, {})
        self._shown = ""
        self._page_is_clear = True

    def _flush(self) -> None:
        if self._pending:
            self._emit(EventType.ANSWER_DELTA, {"text": self._pending, "draft_id": "final_answer"})
            self._shown += self._pending
            self._pending = ""
        self._flushed_at = time.monotonic()
