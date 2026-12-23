import time
from collections.abc import Callable
from typing import Any

from app.application.services.sealed_values import open_placeholder_at
from app.domain.events import EventType

FLUSH_CHARS = 120
FLUSH_SECONDS = 0.25


def _as_written(text: str) -> str:
    return text


class AnswerStream:
    """Shows an answer while a model writes it, and leaves the page with exactly the final text.

    `fill` turns the model's text into what the person sees; a placeholder is held back until it is complete.
    """

    def __init__(self, emit: Callable[[EventType, dict[str, Any]], None], fill: Callable[[str], str] = _as_written) -> None:
        self._emit = emit
        self._fill = fill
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
        self._flush(whole=True)
        if self._shown.strip() != self._fill(text):
            self._clear_page()
            self._pending = text
            self._flush(whole=True)

    def _clear_page(self) -> None:
        self._emit(EventType.ANSWER_RESET, {})
        self._shown = ""
        self._page_is_clear = True

    def _flush(self, *, whole: bool = False) -> None:
        cut = len(self._pending) if whole else open_placeholder_at(self._pending)
        ready, self._pending = self._pending[:cut], self._pending[cut:]
        if ready:
            shown = self._fill(ready)
            self._emit(EventType.ANSWER_DELTA, {"text": shown, "draft_id": "final_answer"})
            self._shown += shown
        self._flushed_at = time.monotonic()
