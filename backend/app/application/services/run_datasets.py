from typing import Any, Protocol

from app.domain.errors import NotFoundError, VersionConflictError


class RunDatasetStore(Protocol):
    def list_snapshots(self, workspace_id: str) -> list[dict[str, Any]]: ...

    def get_snapshot(self, snapshot_id: str) -> dict[str, Any] | None: ...

    def get_semantics(self, snapshot_id: str) -> dict[str, Any] | None: ...

    def get_semantic_version(
        self, workspace_id: str, snapshot_id: str, semantic_version_id: str
    ) -> dict[str, Any] | None: ...

    def list_dataset_notes(self, workspace_id: str, source_id: str) -> list[dict[str, Any]]: ...


class RunDatasets:
    def __init__(self, store: RunDatasetStore) -> None:
        self._store = store

    def _snapshot(self, workspace_id: str, snapshot_id: str) -> dict[str, Any]:
        snapshot = self._store.get_snapshot(snapshot_id)
        if not snapshot or snapshot["workspace_id"] != workspace_id:
            raise NotFoundError("Snapshot not found in this workspace")
        if missing := snapshot.get("unavailable_tables"):
            raise VersionConflictError(
                f"This dataset is missing files for {', '.join(missing)} after a restore. "
                "Re-import it on the Data page."
            )
        return snapshot

    def resolve(
        self, workspace_id: str, snapshot_id: str | None, semantic_version_id: str | None
    ) -> tuple[str, str]:
        if not snapshot_id:
            if semantic_version_id:
                raise VersionConflictError("Select the dataset for this definition version.")
            for snapshot in self._store.list_snapshots(workspace_id):
                if snapshot.get("approved") and not snapshot.get("unavailable_tables"):
                    return snapshot["snapshot_id"], snapshot["semantic_version_id"]
            return "", ""

        self._snapshot(workspace_id, snapshot_id)
        requested = None
        if semantic_version_id:
            requested = self._store.get_semantic_version(
                workspace_id, snapshot_id, semantic_version_id
            )
            if not requested:
                raise NotFoundError("Definition version not found for this dataset.")
            if requested["approved"]:
                return snapshot_id, semantic_version_id

        latest = self._store.get_semantics(snapshot_id)
        if not latest or not latest["approved"]:
            raise VersionConflictError(
                "This dataset's definitions are not approved yet. Review and approve them on the Data page first."
            )
        if requested and not _is_approved_copy(requested, latest):
            raise VersionConflictError("The selected definition version is no longer approved.")
        return snapshot_id, latest["semantic_version_id"]

    def load(
        self, workspace_id: str, snapshot_id: str, semantic_version_id: str, *, include_notes: bool = True
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        if not snapshot_id and not semantic_version_id:
            return None, None
        snapshot = self._snapshot(workspace_id, snapshot_id)
        semantics = self._store.get_semantic_version(workspace_id, snapshot_id, semantic_version_id)
        if not semantics or not semantics["approved"]:
            raise VersionConflictError(
                "The definitions saved for this run are unavailable or no longer approved. "
                "Start a new run with approved definitions."
            )
        if not include_notes:
            return snapshot, semantics
        notes = self._store.list_dataset_notes(workspace_id, snapshot["source_id"])
        return {**snapshot, "dataset_notes": [note["text"] for note in notes]}, semantics


def _is_approved_copy(draft: dict[str, Any], approved: dict[str, Any]) -> bool:
    return approved == {
        **draft,
        "semantic_version_id": approved["semantic_version_id"],
        "version": draft["version"] + 1,
        "approved": True,
    }
