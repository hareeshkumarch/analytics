import asyncio
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

logger = logging.getLogger(__name__)

CHANNEL = "stitch_workspace_changes"
RECONNECT_SECONDS = (1.0, 2.0, 5.0, 10.0, 30.0)
WAIT_SECONDS = 1.0

Waiter = tuple[asyncio.AbstractEventLoop, asyncio.Event]


class DashboardChanges:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._waiting: dict[str, set[Waiter]] = {}

    @contextmanager
    def watching(self, workspace_id: str) -> Iterator[asyncio.Event]:
        waiter = (asyncio.get_running_loop(), asyncio.Event())
        with self._lock:
            self._waiting.setdefault(workspace_id, set()).add(waiter)
        try:
            yield waiter[1]
        finally:
            with self._lock:
                left = self._waiting.get(workspace_id, set())
                left.discard(waiter)
                if not left:
                    self._waiting.pop(workspace_id, None)

    def notify(self, workspace_id: str) -> None:
        with self._lock:
            waiters = list(self._waiting.get(workspace_id, ()))
        for loop, woken in waiters:
            try:
                loop.call_soon_threadsafe(woken.set)
            except RuntimeError:
                pass


class PgChangeListener:
    def __init__(self, conninfo: str, changes: DashboardChanges) -> None:
        self._conninfo = conninfo
        self._changes = changes
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._listen, name="dashboard-changes", daemon=True)

    async def start(self) -> None:
        self._thread.start()

    async def stop(self) -> None:
        self._stopped.set()
        await asyncio.to_thread(self._thread.join, WAIT_SECONDS * 3)

    def _listen(self) -> None:
        failures = 0
        while not self._stopped.is_set():
            try:
                with psycopg.connect(self._conninfo, autocommit=True) as conn:
                    conn.execute(f"LISTEN {CHANNEL}")
                    failures = 0
                    while not self._stopped.is_set():
                        for note in conn.notifies(timeout=WAIT_SECONDS):
                            self._changes.notify(note.payload)
            except psycopg.Error:
                pause = RECONNECT_SECONDS[min(failures, len(RECONNECT_SECONDS) - 1)]
                failures += 1
                logger.warning("Listening for dashboard changes stopped; trying again in %.0f s", pause, exc_info=True)
                self._stopped.wait(pause)
