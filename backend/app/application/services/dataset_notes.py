import uuid
from collections.abc import Callable
from typing import Any, Protocol

from app.domain.limits import MAX_DATASET_NOTES


class DatasetNoteStore(Protocol):
    def add_dataset_note(self, workspace_id: str, source_id: str, note_id: str, text: str, limit: int) -> dict[str, Any] | None: ...


def new_note_id() -> str:
    return f"note_{uuid.uuid4().hex[:12]}"


def note_keeper(store: DatasetNoteStore, workspace_id: str, source_id: str) -> Callable[[str], dict[str, Any] | None]:
    """Saves what a person asked to keep about a data source; None when it already holds as many notes as it may."""

    def keep(text: str) -> dict[str, Any] | None:
        return store.add_dataset_note(workspace_id, source_id, new_note_id(), text, MAX_DATASET_NOTES)

    return keep
