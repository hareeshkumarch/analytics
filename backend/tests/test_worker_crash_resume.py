import base64
import os
import tempfile
import time
import unittest
import uuid
from collections import Counter
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.adapters.persistence.orm_models import Base
from app.adapters.persistence.pg_repositories import PgEventLog, PgRunRepository
from app.api.main import create_app
from app.application.ports.providers import ModelRequest, ModelResponse
from app.bootstrap.container import build_container
from app.domain.events import EventType
from app.domain.providers import AgentRole, ModelProfile, ProviderId, ProviderProfile
from app.jobs import runner
from app.application.services.text_scan import without_citations
from tests.support import played_check
from tests.test_direct_answers import ScriptedAnalyst, month

PG_URL = os.environ.get("TEST_POSTGRES_URL", "")


class WorkerKilled(BaseException):
    pass


class CountingGateway:
    provider_id = ProviderId.OPENAI

    def __init__(self, die_on: AgentRole | None = None) -> None:
        self.calls: Counter[str] = Counter()
        self.die_on = die_on

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        self.calls[request.role.value] += 1
        if request.role == self.die_on:
            raise WorkerKilled()
        return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text="Fees were 100.", input_tokens=5, output_tokens=2)


class CorrectingGateway:
    provider_id = ProviderId.OPENAI

    def __init__(self, *, dies: bool) -> None:
        self.dies = dies
        self.requests: list[ModelRequest] = []

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        if check := played_check(request, model_profile):
            return check
        self.requests.append(request)
        told = "No result shows 100" in str(request.messages[-1]["content"])
        if told and self.dies:
            raise WorkerKilled()
        text = "The data has no fees." if told else "Fees were 100."
        return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text=text, input_tokens=5, output_tokens=2)


@unittest.skipUnless(PG_URL, "set TEST_POSTGRES_URL to run against a real PostgreSQL")
class TestWorkerDiesAfterAStepSucceeded(unittest.TestCase):
    def _deliver_twice(self, mode: str, first: Any, second: Any) -> dict[str, Any]:
        engine = create_engine(PG_URL)
        Base.metadata.create_all(engine)
        sf = sessionmaker(bind=engine)
        runs, events = PgRunRepository(sf), PgEventLog(sf)
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        runs.create_run(run_id=run_id, workspace_id="ws_crash", conversation_id=f"c_{run_id}", mode=mode, status="queued", question="Fees?")
        artifacts = tempfile.TemporaryDirectory()
        self.addCleanup(artifacts.cleanup)

        def build_with(gateway: Any):
            def build():
                c = build_container(artifact_root=artifacts.name)
                c.providers.register(gateway)
                c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
                return c
            return build

        with patch.dict(os.environ, {"DATABASE_URL": PG_URL}), patch.object(runner, "get_worker_session_factory", return_value=sf):
            with patch.object(runner, "build_container", build_with(first)), self.assertRaises(WorkerKilled):
                runner.execute_persisted_run(run_id)
            self.assertEqual(runs.get_run(run_id)["status"], "running")
            # The worker died; the redelivery runs in a new process with a container of its own.
            runner.reset_worker_container()
            with patch.object(runner, "build_container", build_with(second)):
                result = runner.execute_persisted_run(run_id)
        finishes = [e for e in events.list_after(run_id, 0) if e.type == EventType.RUN_FINISHED]
        self.assertEqual((result["status"], len(finishes)), ("completed", 1))
        return runs.get_run(run_id)

    def test_redelivery_reuses_the_finished_step(self) -> None:
        first, second = CountingGateway(die_on=AgentRole.ANSWER_COMPOSER), CountingGateway()
        self._deliver_twice("deep", first, second)
        self.assertGreater(first.calls["data_specialist"], 0)
        self.assertEqual(second.calls["data_specialist"], 0, second.calls)
        self.assertGreater(second.calls["answer_composer"], 0)

    def test_a_correction_that_was_cut_off_is_finished(self) -> None:
        first, second = CorrectingGateway(dies=True), CorrectingGateway(dies=False)
        run = self._deliver_twice("quick", first, second)
        self.assertEqual((len(first.requests), len(second.requests)), (2, 1))
        said = [(m["role"], "No result shows 100" in str(m["content"])) for m in second.requests[0].messages if m["role"] != "system"]
        self.assertEqual(said, [("user", False), ("assistant", False), ("user", True)])
        self.assertEqual((run["answer"]["summary_markdown"], run["outcome"]), ("The data has no fees.", "answered"))


@unittest.skipUnless(PG_URL, "set TEST_POSTGRES_URL to run against a real PostgreSQL")
class TestAReplyContinuesTheSameConversation(unittest.TestCase):
    def test_the_analyst_goes_on_where_it_asked(self) -> None:
        def turn(results, can_query):
            if not results:
                return "", (month("2026-11", "2026-11"), ("ask_user", {"question": "Sales or fees?"}))
            if len(results) == 2 and can_query:
                return "", (("calculate", {"operation": "sum", "purpose": "again", "values": [{"evidence_id": results[0]["evidence_id"], "row": 0, "column": "sales"}]}),)
            return f"You said {results[1]['reply']}: **{results[2]['result']}** [{results[2]['evidence_id']}].", ()

        analyst = ScriptedAnalyst(turn)
        base = f"/api/v1/workspaces/ws_{uuid.uuid4().hex[:8]}"
        rows = base64.b64encode(b"month,amount\n2026-10,200\n2026-11,100\n2026-11,150\n").decode()
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"DATABASE_URL": PG_URL, "RUN_EXECUTION_MODE": "inline"}):
            container = build_container(artifact_root=td)
            container.providers.register(analyst)
            container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            with TestClient(create_app(container)) as client:
                config = {"format": "csv", "table_name": "sales", "raw_base64": rows}
                source = client.post(f"{base}/connectors/extract", json={"family": "uploaded_file", "config": config, "selected_tables": ["sales"]}).json()
                snapshot_id = source["snapshot"]["snapshot_id"]
                client.post(f"{base}/semantics/{snapshot_id}/approve", json={"expected_version": source["semantics"]["version"]})
                run_id = client.post(f"{base}/runs", json={"question": "What was the total?", "snapshot_id": snapshot_id, "execute_inline": True}).json()["run_id"]
                paused = client.get(f"{base}/runs/{run_id}").json()
                self.assertEqual((paused["status"], paused["clarification_prompt"]), ("awaiting_input", "Sales or fees?"))
                client.post(f"{base}/runs/{run_id}/clarify", json={"revision": paused["clarification_revision"], "answer": "sales"})
                deadline = time.monotonic() + 15
                while (run := client.get(f"{base}/runs/{run_id}").json())["status"] in ("queued", "running") and time.monotonic() < deadline:
                    time.sleep(0.05)
        self.assertEqual(run["status"], "completed", run)
        self.assertEqual(without_citations(run["answer"]["summary_markdown"], "[ev]"), "You said sales: **250** [ev].")
        self.assertEqual(len(analyst.requests), 3)


if __name__ == "__main__":
    unittest.main()
