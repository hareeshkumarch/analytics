import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.application.ports.storage import ArtifactStore

logger = logging.getLogger(__name__)

ORPHAN_GRACE_SECONDS = 3600
SWEEP_INTERVAL_SECONDS = 3600
DISCARDED_KEEP_SECONDS = 7 * 24 * 3600


class ArtifactIndex(Protocol):
    def expired_exports(self, now: datetime) -> list[str]: ...
    def delete_exports(self, artifact_ids: list[str]) -> None: ...
    def referenced_artifact_ids(self) -> set[str]: ...
    def installation_id(self) -> str | None: ...
    def claim_installation(self, installation_id: str) -> str: ...


@dataclass(frozen=True, slots=True)
class SweepResult:
    expired_exports: int
    orphans: int
    purged: int = 0
    skipped: str = ""


def pairing_problem(artifacts: ArtifactStore, index: ArtifactIndex) -> str:
    """Why this database and this data folder may not belong together, or "" when they do; pairs a fresh install."""
    stored, recorded = artifacts.installation_id(), index.installation_id()
    if stored and recorded:
        return "" if stored == recorded else "the data folder belongs to another database"
    if stored:
        return "the database does not know the data folder's installation; it may be a new or wrong database"
    has_files = bool(artifacts.list_published())
    if recorded:
        if has_files:
            return "the data folder holds files but no installation mark; it may belong to another database"
        artifacts.claim_installation(recorded)
        return ""
    if has_files and not index.referenced_artifact_ids():
        return "the database knows none of the stored files; it may be a new or wrong database"
    artifacts.claim_installation(index.claim_installation(f"inst_{uuid.uuid4().hex}"))
    return "" if artifacts.installation_id() == index.installation_id() else "the installation marks could not be written"


def sweep_artifacts(
    artifacts: ArtifactStore,
    index: ArtifactIndex,
    now: datetime,
    orphan_grace_seconds: float = ORPHAN_GRACE_SECONDS,
    discarded_keep_seconds: float = DISCARDED_KEEP_SECONDS,
) -> SweepResult:
    problem = pairing_problem(artifacts, index)
    if problem:
        logger.error("Artifact sweep skipped, nothing was removed: %s", problem)
        return SweepResult(expired_exports=0, orphans=0, skipped=problem)
    expired = index.expired_exports(now)
    for artifact_id in expired:
        artifacts.delete(artifact_id)
    index.delete_exports(expired)
    referenced = index.referenced_artifact_ids()
    orphans = [a for a in artifacts.list_published(older_than_seconds=orphan_grace_seconds) if a not in referenced]
    if len(orphans) > 1 and len(orphans) * 2 > len(artifacts.list_published()):
        problem = f"{len(orphans)} stored files are unknown to the database, most of what is stored; it may be an old or wrong database"
        logger.error("Artifact sweep kept every file: %s", problem)
        return SweepResult(expired_exports=len(expired), orphans=0, skipped=problem)
    for artifact_id in orphans:
        artifacts.discard(artifact_id)
        logger.warning("Set aside orphaned artifact %s; it is removed for good after %s seconds", artifact_id, discarded_keep_seconds)
    purged = artifacts.purge_discarded(discarded_keep_seconds)
    return SweepResult(expired_exports=len(expired), orphans=len(orphans), purged=purged)
