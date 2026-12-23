import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.adapters.persistence.database import create_db_engine, create_session_factory
from app.adapters.persistence.orm_models import OutboxJobRow, RunRow
from app.adapters.persistence.repositories.runs import MAX_RUN_REQUEUES, STRANDED_RUN_ERROR, PgEventLog, PgRunRepository
from app.bootstrap.container import build_container
from app.domain.events import EventType
from app.domain.providers import ProviderId
from app.jobs import runner
from app.jobs.outbox import dispatch_pending, requeue_stranded
from tests.test_run_fencing import _Gateway


class TestStrandedRuns(unittest.TestCase):
    def setUp(self) -> None:
        self.sf = create_session_factory(create_db_engine())
        self.runs, self.events = PgRunRepository(self.sf), PgEventLog(self.sf)

    def _create(self, run_id: str, *, enqueue: bool = False) -> None:
        self.runs.create_run(run_id=run_id, workspace_id="ws1", conversation_id=f"c_{run_id}", mode="quick", status="queued", question="q", enqueue=enqueue)

    def _expire_lease(self, run_id: str) -> None:
        with self.sf() as db, db.begin():
            db.get(RunRow, run_id).lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    def _jobs(self) -> list[str]:
        with self.sf() as db:
            return [str(p["run_id"]) for p in db.scalars(select(OutboxJobRow.payload_json)).all()]

    def test_a_claimed_run_whose_worker_stopped_renewing_is_queued_again(self) -> None:
        self._create("run_dead")
        fence = self.runs.claim_run("run_dead")
        assert fence is not None
        self.assertEqual(self.runs.requeue_stranded_runs(), ([], []))
        self._expire_lease("run_dead")
        self.assertEqual(requeue_stranded(self.runs), 1)
        run = self.runs.get_run("run_dead")
        self.assertEqual(run["status"], "queued")
        self.assertEqual(self._jobs(), ["run_dead"])
        self.assertEqual(self.events.list_after("run_dead", 0)[-1].payload, {"status": "queued"})
        self.assertEqual(self.runs.requeue_stranded_runs(), ([], []))
        self.assertIsNotNone(self.runs.claim_run("run_dead"))

    def test_a_published_job_that_never_reached_a_worker_is_queued_again(self) -> None:
        self._create("run_lost", enqueue=True)
        self.assertEqual(dispatch_pending(self.runs, publish=lambda job: None), 1)
        self.assertEqual(self._jobs(), [])
        self.assertEqual(self.runs.requeue_stranded_runs(), ([], []))
        self._expire_lease("run_lost")
        self.assertEqual(self.runs.requeue_stranded_runs(), (["run_lost"], []))
        self.assertEqual(self._jobs(), ["run_lost"])

    def test_runs_with_a_job_or_never_leased_are_left_alone(self) -> None:
        self._create("run_waiting", enqueue=True)
        self._expire_lease("run_waiting")
        self._create("run_inline")
        self.runs.update_status("run_inline", "running")
        self.assertEqual(self.runs.requeue_stranded_runs(), ([], []))
        self.assertEqual(self._jobs(), ["run_waiting"])

    def test_a_run_that_keeps_stranding_is_failed_with_a_finish_event(self) -> None:
        self._create("run_poison")
        for _ in range(MAX_RUN_REQUEUES):
            self.runs.claim_run("run_poison")
            self._expire_lease("run_poison")
            self.assertEqual(self.runs.requeue_stranded_runs(), (["run_poison"], []))
            with self.sf() as db, db.begin():
                db.query(OutboxJobRow).delete()
        self.runs.claim_run("run_poison")
        self._expire_lease("run_poison")
        self.assertEqual(self.runs.requeue_stranded_runs(), ([], ["run_poison"]))
        run = self.runs.get_run("run_poison")
        told = {"error": STRANDED_RUN_ERROR.message, "error_code": "interrupted"}
        self.assertEqual({key: run[key] for key in ("status", *told)}, {"status": "failed", **told})
        finishes = [e.payload for e in self.events.list_after("run_poison", 0) if e.type == EventType.RUN_FINISHED]
        self.assertEqual(finishes, [{"status": "failed", **told}])
        self.assertEqual(self._jobs(), [])

    def test_only_the_current_claim_renews_the_lease(self) -> None:
        self._create("run_lease")
        old = self.runs.claim_run("run_lease")
        new = self.runs.claim_run("run_lease")
        assert old is not None and new is not None
        self._expire_lease("run_lease")
        self.assertFalse(self.runs.renew_lease("run_lease", old))
        self.assertEqual(self.runs.requeue_stranded_runs(), (["run_lease"], []))
        self.assertTrue(self.runs.renew_lease("run_lease", self.runs.claim_run("run_lease")))
        self.assertEqual(self.runs.requeue_stranded_runs(), ([], []))

    def test_the_worker_keeps_renewing_while_it_holds_the_run(self) -> None:
        self._create("run_beat")
        fence = self.runs.claim_run("run_beat")
        assert fence is not None
        self._expire_lease("run_beat")
        with patch.object(runner, "RUN_LEASE_SECONDS", 0.2), runner._LeaseKeeper() as lease:
            lease.keep(self.runs, "run_beat", fence)
            time.sleep(0.3)
            self.assertEqual(self.runs.requeue_stranded_runs(), ([], []))


class TestWorkerErrorRightAfterTheClaim(unittest.TestCase):
    def test_the_run_finishes_failed_instead_of_staying_running(self) -> None:
        sf = create_session_factory(create_db_engine())
        runs, events = PgRunRepository(sf), PgEventLog(sf)
        runs.create_run(run_id="run_e", workspace_id="ws1", conversation_id="c", mode="quick", status="queued", question="Fees?")
        artifacts = tempfile.TemporaryDirectory()
        self.addCleanup(artifacts.cleanup)

        def build():
            c = build_container(artifact_root=artifacts.name)
            c.providers.register(_Gateway())
            c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            return c

        def unreachable(*args, **kwargs):
            raise OperationalError("SELECT", {}, Exception("server closed the connection unexpectedly"))

        with patch.object(runner, "get_worker_session_factory", return_value=sf), patch.object(runner, "build_container", build):
            runner.reset_worker_container()
            with patch.object(PgEventLog, "list_after", unreachable):
                result = runner.execute_persisted_run("run_e")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(runs.get_run("run_e")["status"], "failed")
        finishes = [e.payload["status"] for e in events.list_after("run_e", 0) if e.type == EventType.RUN_FINISHED]
        self.assertEqual(finishes, ["failed"])


if __name__ == "__main__":
    unittest.main()
