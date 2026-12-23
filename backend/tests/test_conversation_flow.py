import base64
import json
import tempfile
import unittest
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.api.main import create_app
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.tool_definitions import RUN_QUERY_TOOL, STATE_ASSUMPTIONS_TOOL
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.conversation import RunConversation
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.bootstrap.container import build_container
from app.domain.limits import MAX_ADDED_MESSAGES
from app.domain.models import RunMode
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from tests.support import hold_runs_in_queue, played_check
from tests.test_tool_loop import QUERY, _publish_orders

B = "/api/v1/workspaces/ws1"
Play = Callable[[ModelRequest], tuple[str, tuple[tuple[str, dict[str, Any]], ...]]]


def _said(request: ModelRequest) -> str:
    return json.dumps([m.get("content") for m in request.messages], default=str)


def _results(request: ModelRequest) -> list[dict[str, Any]]:
    return [json.loads(m["content"]) for m in request.messages if m.get("role") == "tool"]


class Analyst:
    provider_id = ProviderId.OPENAI

    def __init__(self, play: Play) -> None:
        self.play = play
        self.requests: list[ModelRequest] = []

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        if check := played_check(request, model_profile):
            return check
        text, calls = "", ()
        if request.role.value == "data_specialist":
            self.requests.append(request)
            text, calls = self.play(request)
        return ModelResponse(
            provider_id=self.provider_id, model_id=model_profile.model_id, text=text, input_tokens=5, output_tokens=5,
            tool_calls=tuple(ToolCallResult(f"c{len(self.requests)}_{i}", name, args) for i, (name, args) in enumerate(calls)),
        )


def query_then(answer: Callable[[ModelRequest, str], str]) -> Play:
    def play(request: ModelRequest) -> tuple[str, tuple[tuple[str, dict[str, Any]], ...]]:
        results = [r for r in _results(request) if r.get("evidence_id")]
        if not results:
            return "", (("run_query_ir", QUERY),)
        return answer(request, results[-1]["evidence_id"]), ()

    return play


def _container(root: str, gateway: Any) -> Any:
    container = build_container(artifact_root=root)
    container.providers.register(gateway)
    container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
    return container


class Inbox:
    def __init__(self, *, early: list[str] = (), late: list[str] = ()) -> None:  # type: ignore[assignment]
        self.early, self.late = list(early), list(late)
        self.calls: list[bool] = []

    def take(self, close: bool) -> list[dict[str, str]]:
        self.calls.append(close)
        picked, self.early = (self.early, []) if not close else (self.early + self.late, [])
        if close:
            self.late = []
        return [{"message_id": f"msg_{n}", "text": text} for n, text in enumerate(picked)]


class TestMessagesWhileAnswering(unittest.TestCase):
    def _ask(self, analyst: Analyst, inbox: Inbox) -> tuple[Any, list[Any]]:
        events: list[Any] = []
        with tempfile.TemporaryDirectory() as td:
            c = _container(td, analyst)
            answer = InvestigationOrchestrator(c).execute_local(
                run_id="run_steer", workspace_id="ws1", question="Total by region?", mode=RunMode.QUICK, snapshot_id="snap1",
                snapshot=_publish_orders(c), emit_event=events.append, conversation=RunConversation(take_messages=inbox.take),
            )
        return answer, events

    def test_a_message_sent_during_the_queries_reaches_the_next_model_turn(self) -> None:
        def answer(request: ModelRequest, evidence_id: str) -> str:
            added = [r.get("person_added_while_you_worked") for r in _results(request) if r.get("person_added_while_you_worked")]
            return f"Only the north region, as asked [{evidence_id}]." if added == [["Only the north region"]] else f"All regions [{evidence_id}]."

        answer_obj, events = self._ask(Analyst(query_then(answer)), Inbox(early=["Only the north region"]))
        self.assertIn("Only the north region, as asked", answer_obj.summary_markdown)
        self.assertEqual(answer_obj.added_messages, ("Only the north region",))
        applied = [e.payload for e in events if e.type.value == "message.applied"]
        self.assertEqual(applied, [{"message_ids": ["msg_0"]}])

    def test_a_message_that_comes_after_the_reply_is_written_is_taken_in_before_the_run_ends(self) -> None:
        def answer(request: ModelRequest, evidence_id: str) -> str:
            return f"Steered to south only [{evidence_id}]." if "And only the south region" in _said(request) else f"First reply [{evidence_id}]."

        answer_obj, events = self._ask(Analyst(query_then(answer)), Inbox(late=["And only the south region"]))
        self.assertIn("Steered to south only", answer_obj.summary_markdown)
        self.assertEqual(answer_obj.added_messages, ("And only the south region",))
        steps = [e.payload for e in events if e.type.value == "task.status" and e.payload.get("task_id") == "added_messages"]
        self.assertEqual([s["status"] for s in steps], ["running", "completed"])
        self.assertGreaterEqual(sum(1 for e in events if e.type.value == "answer.reset"), 1)

    def test_a_message_that_could_not_be_used_is_named_in_the_answer(self) -> None:
        def answer(request: ModelRequest, evidence_id: str) -> str:
            if "Exclude refunds" in _said(request):
                raise RuntimeError("model went away")
            return f"First reply [{evidence_id}]."

        answer_obj, _ = self._ask(Analyst(query_then(answer)), Inbox(late=["Exclude refunds"]))
        self.assertEqual(answer_obj.added_messages, ())
        self.assertTrue(any("Exclude refunds" in line for line in answer_obj.limitations), answer_obj.limitations)


def _upload(client: TestClient) -> str:
    csv = base64.b64encode(b"region,amount\nnorth,10\nsouth,5\nnorth,2.5\n").decode("ascii")
    made = client.post(
        f"{B}/connectors/extract",
        json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": csv}, "selected_tables": ["orders"]},
    ).json()
    snapshot_id = made["snapshot"]["snapshot_id"]
    client.post(f"{B}/semantics/{snapshot_id}/approve", json={"expected_version": made["semantics"]["version"]})
    return str(snapshot_id)


class _ApiCase(unittest.TestCase):
    play: Play

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.analyst = Analyst(type(self).play)
        self.container = _container(self._td.name, self.analyst)
        self.app = create_app(self.container)
        self.client = TestClient(self.app)
        self.snapshot_id = _upload(self.client)

    def tearDown(self) -> None:
        self._td.cleanup()

    def ask(self, question: str, **extra: Any) -> dict[str, Any]:
        made = self.client.post(f"{B}/runs", json={"question": question, "snapshot_id": self.snapshot_id, "execute_inline": True, **extra})
        self.assertEqual(made.status_code, 202, made.text)
        return dict(self.client.get(f"{B}/runs/{made.json()['run_id']}").json())


def _plain_answer(request: ModelRequest, evidence_id: str) -> str:
    return f"North leads [{evidence_id}]."


class TestMessagesRoute(_ApiCase):
    play = staticmethod(query_then(_plain_answer))

    def test_messages_are_kept_while_the_run_works_and_refused_after(self) -> None:
        hold_runs_in_queue(self.app)
        run_id = self.client.post(f"{B}/runs", json={"question": "Total?", "snapshot_id": self.snapshot_id}).json()["run_id"]
        sent = self.client.post(f"{B}/runs/{run_id}/messages", json={"text": "  only   for north "})
        self.assertEqual(sent.status_code, 202, sent.text)
        message_id = sent.json()["message_id"]
        added = [e for e in self.app.state.repo_events.list_after(run_id, 0) if e.type.value == "message.added"]
        self.assertEqual([e.payload["text"] for e in added], ["only for north"])
        context = self.client.get(f"{B}/runs/{run_id}").json()["context"]
        self.assertEqual(context["added_messages"], [{"message_id": message_id, "text": "only for north"}])
        runs = self.app.state.repo_runs
        self.assertEqual([m["text"] for m in runs.take_run_messages(run_id)], ["only for north"])
        self.assertEqual(runs.take_run_messages(run_id), [])
        for n in range(MAX_ADDED_MESSAGES - 1):
            self.assertEqual(self.client.post(f"{B}/runs/{run_id}/messages", json={"text": f"note {n}"}).status_code, 202)
        self.assertEqual(self.client.post(f"{B}/runs/{run_id}/messages", json={"text": "one too many"}).status_code, 409)
        self.assertEqual(len(runs.take_run_messages(run_id, close=True)), MAX_ADDED_MESSAGES - 1)
        self.assertEqual(self.client.post(f"{B}/runs/{run_id}/messages", json={"text": "late"}).status_code, 409)
        self.assertEqual(self.client.post(f"{B}/runs/{run_id}/messages", json={"text": "   "}).status_code, 422)

    def test_a_finished_run_takes_no_messages(self) -> None:
        run = self.ask("Total by region?")
        self.assertEqual(run["status"], "completed")
        refused = self.client.post(f"{B}/runs/{run['run_id']}/messages", json={"text": "and south?"})
        self.assertEqual(refused.status_code, 409)
        self.assertIn("new question", refused.text)


def _about_screen(request: ModelRequest, evidence_id: str) -> str:
    shown = any("<on_screen>\n" in str(m.get("content")) for m in request.messages)
    return f"About the chart on screen [{evidence_id}]." if shown else f"North leads [{evidence_id}]."


class TestOnScreen(_ApiCase):
    play = staticmethod(query_then(_about_screen))

    def test_the_analyst_sees_the_result_the_person_asks_about(self) -> None:
        first = self.ask("Total by region?")
        evidence_id = self.client.get(f"{B}/runs/{first['run_id']}/evidence").json()["items"][0]["evidence_id"]
        self.analyst.requests.clear()
        about = {"kind": "answer_result", "run_id": first["run_id"], "evidence_id": evidence_id}
        second = self.ask("Why is this so high?", follow_up_of=first["run_id"], about=about)
        sent = _said(self.analyst.requests[0])
        self.assertIn("<on_screen>", sent)
        self.assertIn(evidence_id, sent)
        self.assertIn("Total amount by region", sent)
        self.assertEqual(second["context"]["on_screen"]["evidence_id"], evidence_id)
        self.assertEqual(second["context"]["on_screen"]["source_id"], first["run_id"])
        kept = self.client.get(f"{B}/runs/{second['run_id']}/evidence/{evidence_id}")
        self.assertEqual(kept.status_code, 200)
        self.assertIn("About the chart on screen", second["answer"]["summary_markdown"])

    def test_a_dashboard_card_is_resolved_on_the_server(self) -> None:
        first = self.ask("Total by region?")
        pin = self.client.post(f"{B}/pins", json={"title": "Sales by region", "question_text": "Total by region?", "run_id": first["run_id"]}).json()
        self.analyst.requests.clear()
        run = self.ask("Why did this move?", about={"kind": "dashboard_card", "card_id": pin["card"]["card_id"]})
        self.assertEqual(run["context"]["on_screen"]["title"], "Sales by region")
        self.assertIn("<on_screen>", _said(self.analyst.requests[0]))

    def test_unknown_or_foreign_results_are_not_found(self) -> None:
        first = self.ask("Total by region?")
        about = {"kind": "answer_result", "run_id": first["run_id"], "evidence_id": "ev_000000000000"}
        missing = self.client.post(f"{B}/runs", json={"question": "Why?", "snapshot_id": self.snapshot_id, "about": about})
        self.assertEqual(missing.status_code, 404)
        evidence_id = self.client.get(f"{B}/runs/{first['run_id']}/evidence").json()["items"][0]["evidence_id"]
        foreign = self.client.post(
            "/api/v1/workspaces/ws2/runs",
            json={"question": "Why?", "about": {"kind": "answer_result", "run_id": first["run_id"], "evidence_id": evidence_id}},
        )
        self.assertEqual(foreign.status_code, 404)
        card = self.client.post(f"{B}/runs", json={"question": "Why?", "snapshot_id": self.snapshot_id, "about": {"kind": "dashboard_card", "card_id": "card_x"}})
        self.assertEqual(card.status_code, 404)


def _with_assumptions(request: ModelRequest) -> tuple[str, tuple[tuple[str, dict[str, Any]], ...]]:
    results = _results(request)
    evidence = [r["evidence_id"] for r in results if r.get("evidence_id") and r.get("status") != "failed"]
    if not evidence:
        return "", (("run_query_ir", QUERY),)
    if not any("assumption(s) shown" in str(r.get("summary")) for r in results):
        stated = {"about": "rows", "assumed": "every order counted", "alternatives": ["paid orders only", "refunds left out"], "evidence_ids": [evidence[-1]]}
        return "", ((STATE_ASSUMPTIONS_TOOL.name, {"assumptions": [stated]}),)
    flipped = "use_instead" in _said(request)
    return (f"With paid orders only, north leads [{evidence[-1]}]." if flipped else f"North leads [{evidence[-1]}]."), ()


class TestAssumptions(_ApiCase):
    play = staticmethod(_with_assumptions)

    def test_an_assumption_can_be_flipped_into_a_new_answer(self) -> None:
        first = self.ask("Total by region?")
        stated = first["answer"]["assumptions"]
        self.assertEqual(len(stated), 1)
        self.assertEqual(stated[0]["alternatives"], ["paid orders only", "refunds left out"])
        listed = self.client.get(f"{B}/runs").json()["runs"][0]["answer"]
        self.assertEqual(listed["assumptions"][0]["assumption_id"], stated[0]["assumption_id"])
        self.analyst.requests.clear()
        flip = {"assumption_id": stated[0]["assumption_id"], "choice": 0}
        second = self.ask("Total by region?", follow_up_of=first["run_id"], flip=flip)
        self.assertEqual(second["context"]["changed_assumption"]["instead"], "paid orders only")
        self.assertIn('"use_instead": "paid orders only"', str(self.analyst.requests[0].messages[-1]["content"]))
        self.assertIn("With paid orders only", second["answer"]["summary_markdown"])

    def test_a_flip_must_name_an_assumption_of_the_answer_it_follows(self) -> None:
        first = self.ask("Total by region?")
        bad = self.client.post(
            f"{B}/runs",
            json={"question": "Total?", "snapshot_id": self.snapshot_id, "follow_up_of": first["run_id"], "flip": {"assumption_id": "asm_x", "choice": 0}},
        )
        self.assertEqual(bad.status_code, 404)
        alone = self.client.post(f"{B}/runs", json={"question": "Total?", "snapshot_id": self.snapshot_id, "flip": {"assumption_id": "asm_x", "choice": 0}})
        self.assertEqual(alone.status_code, 422)
        out_of_range = self.client.post(
            f"{B}/runs",
            json={
                "question": "Total?",
                "snapshot_id": self.snapshot_id,
                "follow_up_of": first["run_id"],
                "flip": {"assumption_id": first["answer"]["assumptions"][0]["assumption_id"], "choice": 2},
            },
        )
        self.assertEqual(out_of_range.status_code, 404)

    def test_later_questions_read_the_flip_and_the_added_messages(self) -> None:
        first = self.ask("Total by region?")
        flip = {"assumption_id": first["answer"]["assumptions"][0]["assumption_id"], "choice": 1}
        second = self.ask("Total by region?", follow_up_of=first["run_id"], flip=flip)
        third = self.ask("And south?", follow_up_of=second["run_id"])
        turns = self.app.state.repo_runs.conversation_turns("ws1", third["conversation_id"], third["run_id"], 5)
        self.assertIn("'refunds left out' instead of 'every order counted'", turns[-1]["question"])


class TestStateAssumptionsTool(unittest.TestCase):
    def test_assumptions_are_checked_against_the_run_results(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            box = AnalyticsToolbox(
                engine=SnapshotQueryEngine(c.artifacts, SqlGlotQueryCompiler()),
                snapshot=_publish_orders(c),
                semantics=None,
                budget=ToolBudget(20, 20),
                definitions=(RUN_QUERY_TOOL, STATE_ASSUMPTIONS_TOOL),
            )
            evidence_id = json.loads(box.execute(ToolCallResult("q", "run_query_ir", QUERY)).content)["evidence_id"]
            good = {"about": "period", "assumed": "all dates", "alternatives": ["this year"], "evidence_ids": [evidence_id]}

            def state(*items: Any) -> tuple[bool, dict[str, Any]]:
                out = box.execute(ToolCallResult("s", STATE_ASSUMPTIONS_TOOL.name, {"assumptions": list(items)}))
                return out.is_error, out.summary

            failed, summary = state(good)
            self.assertFalse(failed)
            self.assertTrue(summary["assumptions"][0]["assumption_id"].startswith("asm_"))
            for wrong in (
                {**good, "about": "mood"},
                {**good, "assumed": ""},
                {**good, "alternatives": []},
                {**good, "alternatives": ["All Dates"]},
                {**good, "alternatives": ["a", "A"]},
                {**good, "evidence_ids": ["ev_000000000000"]},
                "not an object",
            ):
                self.assertTrue(state(wrong)[0], wrong)
            self.assertTrue(state(good, good)[0])
            self.assertTrue(state(*[{**good, "assumed": f"reading {n}"} for n in range(5)])[0])

    def test_messages_ride_on_the_next_tool_result(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            waiting = [["Only north"]]
            box = AnalyticsToolbox(
                engine=SnapshotQueryEngine(c.artifacts, SqlGlotQueryCompiler()),
                snapshot=_publish_orders(c),
                semantics=None,
                budget=ToolBudget(20, 20),
                inbox=lambda: waiting.pop() if waiting else [],
            )
            first = json.loads(box.execute(ToolCallResult("q", "run_query_ir", QUERY)).content)
            second = json.loads(box.execute(ToolCallResult("q", "run_query_ir", QUERY)).content)
            self.assertEqual(first["person_added_while_you_worked"], ["Only north"])
            self.assertEqual(first["status"], "success")
            self.assertNotIn("person_added_while_you_worked", second)


if __name__ == "__main__":
    unittest.main()
