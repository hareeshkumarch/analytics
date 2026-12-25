from collections.abc import Callable, Iterable
from typing import Any

from app.application.services.sealed_values import fill_sealed, sealed_cell
from app.application.services.tool_evidence import cell_number
from app.domain.errors import ValidationError
from app.domain.events import EventType, RunEvent
from app.domain.models import Answer, RunStatus


class AnswerDelivery:
    def __init__(self, progress: Callable[[RunEvent], None]) -> None:
        self._progress = progress
        self._finish: dict[str, Any] = {}

    def emit(self, event: RunEvent) -> None:
        if event.type in (EventType.ANSWER_DELTA, EventType.ANSWER_RESET):
            return
        if event.type == EventType.RUN_FINISHED:
            self._finish = dict(event.payload)
            return
        self._progress(event)

    def finish(self, answer: Answer) -> dict[str, Any]:
        status = self._finish.get("status", RunStatus.COMPLETED.value)
        if status not in (RunStatus.COMPLETED.value, RunStatus.FAILED.value, RunStatus.CANCELLED.value):
            raise ValidationError("Invalid answer status.")
        return {**self._finish, "status": status, "answer_id": answer.answer_id, "route": answer.route}


def verify_answer_cells(answer: Answer, evidence: Iterable[dict[str, Any]]) -> None:
    by_id = {item["evidence_id"]: item for item in evidence}
    if answer.sealed_markdown and fill_sealed(answer.sealed_markdown, by_id.values()) != answer.summary_markdown:
        raise ValidationError("The rendered answer no longer matches its evidence.")
    for figure in answer.figures:
        found, cell = sealed_cell(by_id, figure.evidence_id, figure.row, figure.column)
        value = cell_number(cell)
        if not found or value is None or value != cell_number(figure.value):
            raise ValidationError("A figure does not match its cited evidence cell.")
