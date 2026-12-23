import base64
import json
import os
import tempfile
import unittest
from typing import Any

from fastapi.testclient import TestClient

from app.adapters.orchestration.deep_agents_bridge import DEFAULT_HARNESS_PROFILES
from app.adapters.orchestration.tool_manifest import verify_restricted_tool_manifest
from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.api.main import create_app
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.tool_definitions import REMEMBER_TOOL
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.orchestration_service import EARLIER_ANSWER_CHARS, InvestigationOrchestrator
from app.bootstrap.container import build_container
from app.domain.limits import DATASET_NOTE_CHARS
from app.domain.models import RunMode
from app.domain.providers import AgentRole, ModelProfile, ProviderId, ProviderProfile
from tests.support import played_check
from tests.test_tool_loop import _publish_orders

B = "/api/v1/workspaces/ws1"
RULE = "Leave out orders from the test region."


class _RuleGateway:
    provider_id = ProviderId.OPENAI

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        self.requests.append(request)
        if check := played_check(request, model_profile):
            return check
        asked = json.dumps([m.get("content") for m in request.messages], default=str)
        offered = {tool.name for tool in request.tools}
        answered = any(m.get("role") == "tool" for m in request.messages)
        if "From now on" in asked and REMEMBER_TOOL.name in offered and not answered:
            call = ToolCallResult("c1", REMEMBER_TOOL.name, {"note": RULE})
            return ModelResponse(self.provider_id, model_profile.model_id, text="", tool_calls=(call,))
        return ModelResponse(self.provider_id, model_profile.model_id, text="I'll keep to that.")


def _box(td: str, keep: Any, notes: list[str] | None = None) -> AnalyticsToolbox:
    c = build_container(artifact_root=td)
    return AnalyticsToolbox(
        engine=SnapshotQueryEngine(c.artifacts, SqlGlotQueryCompiler()),
        snapshot={**_publish_orders(c), "dataset_notes": notes or []},
        semantics=None,
        budget=ToolBudget(20, 20),
        keep_note=keep,
    )


def _remember(box: AnalyticsToolbox, note: Any) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    out = box.execute(ToolCallResult("c", "remember", {"note": note}))
    return out.is_error, json.loads(out.content), out.summary


class TestRememberTool(unittest.TestCase):
    def test_a_kept_rule_is_saved_once_and_read_back_with_the_schema(self) -> None:
        saved: list[str] = []
        with tempfile.TemporaryDirectory() as td:
            box = _box(td, lambda text: saved.append(text) or {"note_id": f"note_{len(saved)}", "text": text})
            failed, _, summary = _remember(box, f"  {RULE}\n ")
            self.assertFalse(failed)
            self.assertEqual((summary["note_id"], summary["note"]), ("note_1", RULE))
            failed, payload, summary = _remember(box, RULE.upper())
            self.assertFalse(failed)
            self.assertTrue(summary["already_kept"])
            self.assertEqual(saved, [RULE])
            schema = json.loads(box.execute(ToolCallResult("c", "inspect_schema", {})).content)
            self.assertEqual(schema["notes_from_user"], [RULE])

    def test_notes_that_cannot_be_kept_get_a_named_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            full = _box(td, lambda text: None)
            failed, payload, _ = _remember(full, RULE)
            self.assertTrue(failed)
            self.assertIn("Data page", payload["safe_message"])
            for note in ("ok", "x" * (DATASET_NOTE_CHARS + 1)):
                self.assertTrue(_remember(full, note)[0])

            def broken(text: str) -> dict[str, Any]:
                raise OSError("database gone")

            with self.assertLogs("app.application.services.analytics_tools", "WARNING"):
                failed, payload, _ = _remember(_box(td, broken), RULE)
            self.assertTrue(failed)
            self.assertIn("apply it in this answer", payload["safe_message"])

    def test_the_tool_is_offered_only_where_notes_can_be_kept(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            self.assertNotIn(REMEMBER_TOOL, _box(td, None).definitions)
            self.assertIn(REMEMBER_TOOL, _box(td, lambda text: None).definitions)
        for role in (AgentRole.PLANNER, AgentRole.DATA_SPECIALIST):
            self.assertIn(REMEMBER_TOOL.name, DEFAULT_HARNESS_PROFILES[role].allowed_tools)
        verify_restricted_tool_manifest([REMEMBER_TOOL.name])


class TestRulesOutliveTheConversation(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.container = build_container(artifact_root=self._td.name)
        self.gateway = _RuleGateway()
        self.container.providers.register(self.gateway)
        self.container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
        self.client = TestClient(create_app(self.container))

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_a_rule_kept_in_one_conversation_reaches_a_new_one(self) -> None:
        csv = base64.b64encode(b"region,amount\nnorth,10\ntest,99\n").decode("ascii")
        made = self.client.post(
            f"{B}/connectors/extract",
            json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": csv}, "selected_tables": ["orders"]},
        ).json()
        snapshot_id = made["snapshot"]["snapshot_id"]
        self.client.post(f"{B}/semantics/{snapshot_id}/approve", json={"expected_version": made["semantics"]["version"]})
        first = self.client.post(f"{B}/runs", json={"question": f"From now on: {RULE}", "snapshot_id": snapshot_id, "execute_inline": True}).json()
        notes = self.client.get(f"{B}/snapshots/{snapshot_id}/notes").json()["notes"]
        self.assertEqual([n["text"] for n in notes], [RULE])
        events = self.client.get(f"{B}/runs/{first['run_id']}/events").text
        self.assertIn(notes[0]["note_id"], events)
        self.gateway.requests.clear()
        self.client.post(f"{B}/runs", json={"question": "Total amount?", "snapshot_id": snapshot_id, "execute_inline": True})
        self.assertIn(RULE, json.dumps([m.get("content") for m in self.gateway.requests[0].messages], default=str))


class TestEarlierTurns(unittest.TestCase):
    def setUp(self) -> None:
        self._runtime = os.environ.get("AGENT_RUNTIME")
        os.environ["AGENT_RUNTIME"] = "legacy"

    def tearDown(self) -> None:
        if self._runtime is None:
            os.environ.pop("AGENT_RUNTIME", None)
        else:
            os.environ["AGENT_RUNTIME"] = self._runtime

    def test_every_earlier_question_is_read_and_the_latest_answers_in_full(self) -> None:
        turns = [{"question": f"Question {n}: amounts are in rupees" if n == 1 else f"Question {n}", "answer": f"Answer {n} " + "x" * 1000} for n in range(1, 9)]
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            gateway = _RuleGateway()
            c.providers.register(gateway)
            c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            InvestigationOrchestrator(c).execute_local(
                run_id="run_turns", workspace_id="ws1", question="And in May?", mode=RunMode.QUICK,
                snapshot_id="snap1", snapshot=_publish_orders(c), prior_turns=turns,
            )
        sent = json.dumps([m.get("content") for m in gateway.requests[0].messages], default=str)
        self.assertIn("Question 1: amounts are in rupees", sent)
        self.assertIn("Answer 1 " + "x" * (EARLIER_ANSWER_CHARS - len("Answer 1 ")), sent)
        self.assertNotIn("Answer 1 " + "x" * (EARLIER_ANSWER_CHARS + 1), sent)
        self.assertIn("Answer 8 " + "x" * 1000, sent)


if __name__ == "__main__":
    unittest.main()
