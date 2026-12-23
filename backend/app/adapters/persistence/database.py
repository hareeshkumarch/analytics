import os
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import uuid
from typing import Any
from sqlalchemy import create_engine, inspect, pool, select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.orm_models import Base, ConversationRow, DashboardRow, WorkspaceRow
from app.domain.run_errors import RunError, RunErrorCode

LOCK_TIMEOUT_MS = 5_000
STATEMENT_TIMEOUT_MS = 30_000


POOL_TIMEOUT_SECONDS = 5
POOL_SIZE = 10
POOL_MAX_OVERFLOW = 20


def run_error(exc: BaseException) -> RunError:
    if isinstance(exc, (OperationalError, InterfaceError, PoolTimeoutError)):
        return RunError(RunErrorCode.DATABASE_UNAVAILABLE, "The app's database stopped responding.")
    return RunError.of(exc)


def create_db_engine(database_url: str | None = None) -> Any:
    url = database_url
    if url is None:
        if os.environ.get("TESTING") == "1":
            url = f"sqlite:///{Path(tempfile.mkdtemp(prefix='stitch-test-')) / 'test.db'}"
        else:
            url = os.environ.get("DATABASE_URL")

    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Point it at the PostgreSQL instance, or set TESTING=1 to use a throwaway "
            "SQLite database."
        )
    if url.startswith("sqlite"):
        shared_connection = {"poolclass": pool.StaticPool} if ":memory:" in url or url == "sqlite://" else {}
        engine = create_engine(url, connect_args={"check_same_thread": False}, **shared_connection)
        Base.metadata.create_all(engine)
        if "runs" in inspect(engine).get_table_names():
            columns = {column["name"] for column in inspect(engine).get_columns("runs")}
            if "orchestration_json" not in columns:
                with engine.begin() as connection:
                    connection.execute(
                        text("ALTER TABLE runs ADD COLUMN orchestration_json JSON NOT NULL DEFAULT '{}' ")
                    )
        return engine

    return create_engine(
        url,
        connect_args={"options": f"-c lock_timeout={LOCK_TIMEOUT_MS} -c statement_timeout={STATEMENT_TIMEOUT_MS}"},
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=POOL_MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT_SECONDS,
    )


def create_session_factory(engine: Any = None) -> sessionmaker[Session]:
    eng = engine or create_db_engine()
    return sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)


def _insert_if_missing(db: Session, row_type: type[Base], values: dict[str, Any]) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(postgresql.insert(row_type).values(**values).on_conflict_do_nothing())
    else:
        db.execute(sqlite.insert(row_type).values(**values).on_conflict_do_nothing())


def ensure_workspace(db: Session, workspace_id: str, name: str = "Default Workspace") -> WorkspaceRow:
    ws = db.get(WorkspaceRow, workspace_id)
    if not ws:
        _insert_if_missing(db, WorkspaceRow, {"workspace_id": workspace_id, "name": name})
        ws = db.get(WorkspaceRow, workspace_id)
    assert ws is not None
    return ws


def ensure_conversation(
    db: Session, workspace_id: str, conversation_id: str, title: str = "Default Conversation"
) -> ConversationRow:
    ensure_workspace(db, workspace_id)
    conv = db.get(ConversationRow, conversation_id)
    if not conv:
        _insert_if_missing(
            db, ConversationRow, {"conversation_id": conversation_id, "workspace_id": workspace_id, "title": title}
        )
        conv = db.get(ConversationRow, conversation_id)
    assert conv is not None
    return conv


def new_dashboard_id() -> str:
    return f"dash_{uuid.uuid4().hex[:10]}"


def ensure_default_dashboard(db: Session, workspace_id: str) -> str:
    ensure_workspace(db, workspace_id)
    default = select(DashboardRow.dashboard_id).where(DashboardRow.workspace_id == workspace_id, DashboardRow.is_default)
    found = db.scalar(default)
    if found is None:
        values = {"dashboard_id": new_dashboard_id(), "workspace_id": workspace_id, "name": "Dashboard", "is_default": True}
        _insert_if_missing(db, DashboardRow, values)
        found = db.scalar(default)
    assert found is not None
    return found


def aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
