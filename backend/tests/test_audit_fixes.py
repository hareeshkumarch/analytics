"""The five fixes from the backend audit: cross-site writes, bounded run caches, the worker container, pinned
follow-ups and busy providers."""

import base64
import tempfile
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.api.bounded_store import BoundedRunStore
from app.api.main import create_app, is_foreign_origin, is_workspace_id, workspace_in_path
from app.application.ports.clock import SystemClock
from app.application.ports.providers import ModelRequest
from app.application.services.budget_service import AtomicBudgetLedger
from app.application.services.orchestration_service import PRIOR_TURNS, context_turns_for
from app.application.services.routing_service import (
    BUSY_WAIT_MAX_SECONDS,
    BUSY_WAIT_SECONDS,
    CircuitBreakerManager,
    RoutingService,
)
from app.adapters.providers.registry import ProviderRegistry
from app.bootstrap.container import build_container
from app.domain.errors import ProviderBusyError
from app.domain.providers import (
    AgentRole,
    ApiProfile,
    ModelCapabilities,
    ModelProfile,
    ProviderId,
    ProviderProfile,
    RoutingPolicy,
    RoutingPreset,
)
from app.jobs import runner

B = "/api/v1/workspaces/ws1"
EVIL = "https://evil.example"


class TestCrossSiteWritesAreRefused(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(build_container(artifact_root=self._td.name)), base_url="http://127.0.0.1:8000")

    def tearDown(self) -> None:
        self._td.cleanup()

    def _upload(self, origin: str | None) -> int:
        headers = {"Content-Type": "text/plain"}
        if origin is not None:
            headers["Origin"] = origin
        return self.client.post("/api/v1/workspaces/default/uploads", content=b"a,b\n1,2\n", headers=headers).status_code

    def test_a_page_on_another_site_cannot_upload_or_import(self) -> None:
        response = self.client.post(
            "/api/v1/workspaces/default/uploads", content=b"a,b\n1,2\n", headers={"Origin": EVIL, "Content-Type": "text/plain"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "forbidden_origin")
        sample = self.client.post("/api/v1/workspaces/default/samples/anything/import", headers={"Origin": EVIL})
        self.assertEqual(sample.status_code, 403)
        # Sandboxed frames and file:// pages send the literal origin "null".
        self.assertEqual(self._upload("null"), 403)

    def test_the_app_itself_scripts_and_reads_still_work(self) -> None:
        self.assertEqual(self._upload("http://127.0.0.1:3000"), 201)
        self.assertEqual(self._upload("http://localhost:8080/"), 201)
        self.assertEqual(self._upload(None), 201)
        # Reading is CORS's job; a foreign page cannot see the response anyway.
        self.assertEqual(self.client.get("/api/v1/health", headers={"Origin": EVIL}).status_code, 200)

    def test_origin_matching(self) -> None:
        allowed = frozenset({"http://127.0.0.1:3000"})
        self.assertFalse(is_foreign_origin(None, allowed))
        self.assertFalse(is_foreign_origin("http://127.0.0.1:3000/", allowed))
        self.assertTrue(is_foreign_origin("http://127.0.0.1:3001", allowed))
        self.assertTrue(is_foreign_origin("https://app.internal", allowed))

    def test_workspace_ids_in_paths(self) -> None:
        self.assertEqual(workspace_in_path("/api/v1/workspaces/ws1/runs"), "ws1")
        self.assertEqual(workspace_in_path("/api/v1/workspaces/"), "")
        self.assertIsNone(workspace_in_path("/api/v1/health"))
        for good in ("default", "a", "ws_1.b-2", "x" * 64):
            self.assertTrue(is_workspace_id(good), good)
        for bad in ("", "_ws", "-ws", "wé", "a b", "x" * 65, "ws/1"):
            self.assertFalse(is_workspace_id(bad), bad)


class TestRunCachesStayBounded(unittest.TestCase):
    def test_oldest_entries_go_but_running_ones_stay(self) -> None:
        store: BoundedRunStore[str, dict] = BoundedRunStore(2, keep=lambda _k, v: v.get("status") == "running")
        store["a"] = {"status": "running"}
        store["b"] = {"status": "completed"}
        store["c"] = {"status": "completed"}
        self.assertEqual(list(store), ["a", "c"])
        store.setdefault("d", {"status": "completed"}).update(seen=True)
        self.assertEqual(list(store), ["a", "d"])
        self.assertTrue(store["d"]["seen"])
        # Writing an entry again makes it the newest.
        store["a"] = {"status": "completed"}
        store["e"] = {"status": "completed"}
        self.assertEqual(list(store), ["a", "e"])

    def test_a_finished_run_leaves_no_event_log_in_memory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = create_app(build_container(artifact_root=td))
            with TestClient(app) as client:
                run_id = client.post(f"{B}/runs", json={"question": "Total sales?", "execute_inline": True}).json()["run_id"]
                self.assertNotIn(run_id, app.state.events)
                self.assertTrue(app.state.repo_events.list_after(run_id, 0), "events are still in the database")
                # The record may have been evicted from the cache; publishing must read it back, not fail.
                app.state.runs.pop(run_id, None)
                app.state.api_context.publish_api_event(run_id, "run.status", {"status": "completed"})
                self.assertEqual(app.state.repo_events.list_after(run_id, 0)[-1].type.value, "run.status")


class TestWorkerKeepsOneContainer(unittest.TestCase):
    def test_the_container_is_built_once_per_worker_process(self) -> None:
        built = MagicMock(side_effect=lambda: MagicMock())
        session_factory = MagicMock()
        with patch.object(runner, "build_container", built):
            first = runner.get_worker_container(session_factory)
            second = runner.get_worker_container(session_factory)
            self.assertIs(first, second)
            self.assertEqual(built.call_count, 1)
            # Another database means other ledgers, so a new container.
            self.assertIsNot(runner.get_worker_container(MagicMock()), first)

    def test_disposing_the_session_factory_drops_the_container(self) -> None:
        with patch.object(runner, "build_container", MagicMock(side_effect=lambda: MagicMock())):
            runner.get_worker_container(MagicMock())
        runner.dispose_worker_session_factory()
        self.assertIsNone(runner._worker_container)

    def test_saved_keys_are_replaced_per_workspace(self) -> None:
        routing = build_container().routing_service
        routing.set_workspace_key("ws1", ProviderId.OPENAI, "sk-old")
        routing.set_workspace_key("ws1", ProviderId.ANTHROPIC, "ant-old")
        routing.set_workspace_key("ws2", ProviderId.OPENAI, "sk-other")
        routing.replace_workspace_keys("ws1", {ProviderId.ANTHROPIC: "ant-new"})
        self.assertEqual(routing._workspace_keys.get(("ws1", ProviderId.OPENAI)), None, "a key removed in Settings must go")
        self.assertEqual(routing._workspace_keys[("ws1", ProviderId.ANTHROPIC)], "ant-new")
        self.assertEqual(routing._workspace_keys[("ws2", ProviderId.OPENAI)], "sk-other")


class TestPinnedFollowUpsKeepTheirContext(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.app = create_app(build_container(artifact_root=self._td.name))
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_a_pinned_follow_up_reruns_with_the_turns_before_it(self) -> None:
        raw = base64.b64encode(b"order_id,amount,region\n1,10,North\n").decode("ascii")
        res = self.client.post(
            f"{B}/connectors/extract",
            json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": raw}, "selected_tables": ["orders"]},
        ).json()
        snapshot_id = res["snapshot"]["snapshot_id"]
        self.client.post(f"{B}/semantics/{snapshot_id}/approve", json={"expected_version": res["semantics"]["version"]})
        repo = self.app.state.repo_runs
        repo.create_run(
            run_id="run_first", workspace_id="ws1", conversation_id="conv_1", mode="quick", status="completed",
            question="Total amount by month?", snapshot_id=snapshot_id,
        )
        repo.create_run(
            run_id="run_follow", workspace_id="ws1", conversation_id="conv_1", mode="quick", status="completed",
            question="and by region?", snapshot_id=snapshot_id,
        )
        # The client sends its own copy of the question; the pin keeps what the run actually answered.
        pin = self.client.post(f"{B}/pins", json={"title": "By region", "question_text": "something else", "run_id": "run_follow"}).json()
        self.assertEqual(pin["question_text"], "and by region?")

        refreshed = self.client.post(f"{B}/pins/{pin['pin_id']}/refresh").json()
        rerun_id = refreshed["refresh_run_id"]
        self.assertEqual(self.client.get(f"{B}/runs/{rerun_id}").json()["question"], "and by region?")
        state = repo.get_orchestration_state(rerun_id)
        self.assertEqual([t["question"] for t in context_turns_for(state)], ["Total amount by month?"])

    def test_context_turns_are_read_defensively(self) -> None:
        self.assertEqual(context_turns_for({}), [])
        self.assertEqual(context_turns_for({"context_turns": "not a list"}), [])
        turns = [{"question": f"q{i}", "answer": "a"} for i in range(PRIOR_TURNS + 2)] + [{"question": "  "}, "junk"]
        # Blank and malformed entries are dropped first; then the newest PRIOR_TURNS are kept.
        self.assertEqual([t["question"] for t in context_turns_for({"context_turns": turns})], [f"q{i}" for i in range(2, PRIOR_TURNS + 2)])


class _RecordingPool:
    def __init__(self) -> None:
        self.waits: list[float] = []

    def acquire(self, key: str, max_concurrent: int, timeout: float = 2.0) -> bool:
        self.waits.append(timeout)
        return False

    def release(self, key: str) -> None:
        pass


class TestBusyProviders(unittest.TestCase):
    def test_busy_models_give_a_clear_error_and_the_last_one_waits_longer(self) -> None:
        caps = ModelCapabilities(True, True, True, True, False)
        models = {
            name: ModelProfile(name, ProviderId.OPENAI, ApiProfile.OPENAI_RESPONSES, (AgentRole.PLANNER,), 128000, 4096, caps, Decimal("1"), Decimal("1"), "2026-11-17")
            for name in ("gpt-a", "gpt-b")
        }
        pool = _RecordingPool()
        routing = RoutingService(
            providers=ProviderRegistry(),
            provider_profiles={ProviderId.OPENAI: ProviderProfile(ProviderId.OPENAI, ApiProfile.OPENAI_RESPONSES, "oa", "https://api.openai.com/v1")},
            model_profiles=models,
            circuit_breakers=CircuitBreakerManager(SystemClock()),
            budget_ledger=AtomicBudgetLedger(),
            api_keys={ProviderId.OPENAI: "sk-test"},
            semaphores=pool,  # type: ignore[arg-type]
        )
        policy = RoutingPolicy(1, RoutingPreset.BALANCED, True, {AgentRole.PLANNER: ("gpt-a", "gpt-b")}, (ProviderId.OPENAI,))
        request = ModelRequest("r1", "run1", AgentRole.PLANNER, "", ({"role": "user", "content": "hi"},), timeout_seconds=90)
        with self.assertRaises(ProviderBusyError) as caught:
            routing.execute_step(request=request, policy=policy, estimated_input_tokens=50)
        self.assertEqual(caught.exception.code, "provider_busy")
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(pool.waits, [BUSY_WAIT_SECONDS, BUSY_WAIT_MAX_SECONDS])


if __name__ == "__main__":
    unittest.main()
