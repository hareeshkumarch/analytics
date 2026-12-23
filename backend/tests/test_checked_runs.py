import json
import tempfile
import unittest
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from app.adapters.orchestration.structured_schemas import ANSWER_CHECK_SCHEMA
from app.adapters.orchestration.supervisor import ReviewVerdict
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.answer_check import NUMBERS_CRITERION, REVIEW_CRITERION
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.bootstrap.container import build_container
from app.domain.errors import ProviderError
from app.domain.models import RunMode
from app.domain.providers import AgentRole, ModelProfile, ProviderId, ProviderProfile
from app.application.services.text_scan import evidence_ids_in
from app.application.services.text_scan import without_citations
from tests.support import played_check
from tests.test_tool_loop import QUERY, _publish_orders

TOTAL = {"operation": "aggregate", "purpose": "Total amount", "table_id": "orders", "metrics": [{"alias": "total", "func": "sum", "field_id": "amount"}]}
TASK = {"objective": "Total amount by region", "dependencies": [], "required_inputs": [], "acceptance_criteria": ["Cites its results"]}
REVIEW = {**TASK, "objective": "Check the figures", "dependencies": ["t1"], "required_inputs": ["t1"]}
PLAN = {
    "reply": None, "needs_clarification": False, "clarification_question": None, "goal": "Name the best region",
    "completion_criteria": ["Names the best region"],
    "tasks": [{"task_id": "t1", "kind": "data_specialist", **TASK}, {"task_id": "t2", "kind": "evidence_reviewer", **REVIEW}],
}
APPROVED = {"approved": True, "gaps": [], "contradictions": [], "summary": "Supported."}


class PlayedModels:
    provider_id = ProviderId.OPENAI

    def __init__(self, *answers: Any, writer: str = "data_specialist", queries: tuple[str, ...] = ("data_specialist",), plan: dict[str, Any] = PLAN) -> None:
        self.answers = list(answers)
        self.writer = writer
        self.queries = queries
        self.plan = plan
        self.check: Callable[[ModelRequest, ModelProfile], ModelResponse | None] = played_check
        self.asked: dict[str, list[ModelRequest]] = defaultdict(list)

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        role = request.role.value
        if request.structured_schema == ANSWER_CHECK_SCHEMA:
            self.asked["check"].append(request)
            checked = self.check(request, model_profile)
            assert checked is not None
            return checked
        self.asked[role].append(request)
        looked_up = any(message.get("role") == "tool" for message in request.messages)
        if role in self.queries and request.tools and not looked_up:
            return self._reply(model_profile, QUERY)
        if role == "planner":
            return self._reply(model_profile, json.dumps(self.plan))
        if role == "evidence_reviewer":
            return self._reply(model_profile, json.dumps(APPROVED))
        answer = self.answers.pop(0) if role == self.writer else "North leads {ev}."
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, str):
            found = evidence_ids_in(" ".join(str(message.get("content")) for message in request.messages))
            answer = answer.replace("{ev}", f"[{found[-1]}]" if found else "")
        return self._reply(model_profile, answer)

    def _reply(self, model_profile: ModelProfile, content: str | dict[str, Any]) -> ModelResponse:
        calls = () if isinstance(content, str) else (ToolCallResult(f"c{sum(map(len, self.asked.values()))}", "run_query_ir", content),)
        text = content if isinstance(content, str) else ""
        return ModelResponse(self.provider_id, model_profile.model_id, text=text, tool_calls=calls, input_tokens=5, output_tokens=5)


class CheckedRunCase(unittest.TestCase):
    def ask(self, models: PlayedModels, mode: RunMode = RunMode.QUICK, **facts: Any) -> Any:
        with tempfile.TemporaryDirectory() as td:
            container = build_container(artifact_root=td)
            container.providers.register(models)
            container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            self.events: list[Any] = []
            if (checkers := facts.pop("checkers", None)) is not None:
                routes = {**container.default_routing_policy.role_routes, AgentRole.EVIDENCE_REVIEWER: checkers}
                facts["policy_override"] = replace(container.default_routing_policy, role_routes=routes)
            answer = InvestigationOrchestrator(container).execute_local(
                run_id="run_checked", workspace_id="ws1", question="Which region sells most?", mode=mode, snapshot_id="snap1",
                snapshot=_publish_orders(container), emit_event=self.events.append, **facts,
            )
        self.finished = [event.payload for event in self.events if event.type.value == "run.finished"][-1]
        self.assertEqual(self.finished.get("outcome", answer.outcome), answer.outcome)
        return answer

    def steps(self, *names: str) -> list[tuple[str, str]]:
        payloads = [event.payload for event in self.events if event.type.value == "task.status"]
        return [(payload["task_id"], payload["status"]) for payload in payloads if payload["task_id"] in names]

    def page(self) -> str:
        text = ""
        for event in self.events:
            if event.type.value == "answer.reset":
                text = ""
            elif event.type.value == "answer.delta":
                text += event.payload["text"]
        return text


class TestQuickAnswersAreChecked(CheckedRunCase):
    def test_a_wrong_figure_is_corrected_in_the_same_conversation_and_checked_again(self) -> None:
        models = PlayedModels("North leads with 15 {ev}.", "North leads with 12.5 {ev}.")
        answer = self.ask(models)
        self.assertEqual(without_citations(answer.summary_markdown, "[ev]"), "North leads with 12.5 [ev].")
        self.assertEqual((answer.outcome, answer.limitations, {c.status for c in answer.criteria}), ("success", (), {"verified"}))
        self.assertEqual((len(models.asked["data_specialist"]), len(models.asked["check"])), (3, 2))
        correction = models.asked["data_specialist"][-1]
        self.assertIn("No result shows 15", str(correction.messages[-1]["content"]))
        self.assertIn("North leads with 15", " ".join(str(m.get("content")) for m in correction.messages if m.get("role") == "assistant"))
        self.assertIn("run_query_ir", {tool.name for tool in correction.tools})
        self.assertEqual(
            self.steps("check", "correct"), [(task, status) for task in ("check", "correct", "check") for status in ("running", "completed")]
        )
        self.assertEqual(self.page(), answer.summary_markdown)

    def test_a_correction_may_look_up_what_was_missing(self) -> None:
        models = PlayedModels("Everything together is 18 {ev}.", TOTAL, "Everything together is 17.5 {ev}.")
        answer = self.ask(models)
        self.assertEqual(without_citations(answer.summary_markdown, "[ev]"), "Everything together is 17.5 [ev].")
        self.assertEqual(answer.outcome, "success")
        self.assertIn('<result id="E2">', str(models.asked["check"][-1].messages[-1]["content"]))

    def test_an_answer_that_stays_wrong_says_so_after_one_correction(self) -> None:
        models = PlayedModels("North leads with 15 {ev}.", "North leads with 16 {ev}.")
        answer = self.ask(models)
        self.assertEqual((answer.outcome, answer.criteria[0].status), ("needs_review", "failed"))
        self.assertEqual(answer.limitations, ("“North leads with 16.”: No result shows 16 for this.",))
        self.assertEqual((len(models.asked["data_specialist"]), len(models.asked["check"])), (3, 2))

    def test_a_correction_that_fails_keeps_the_first_answer(self) -> None:
        models = PlayedModels("North leads with 15 {ev}.", *[ProviderError("refused", code="model_refused", retryable=False)] * 3)
        answer = self.ask(models)
        self.assertEqual(without_citations(answer.summary_markdown, "[ev]"), "North leads with 15 [ev].")
        self.assertEqual((answer.outcome, self.page()), ("needs_review", answer.summary_markdown))
        self.assertEqual(self.steps("correct"), [("correct", "running"), ("correct", "failed")])
        self.assertEqual(len(models.asked["check"]), 1)

    def test_a_report_that_cannot_be_used_is_asked_for_once_more(self) -> None:
        models = PlayedModels("North leads with 12.5 {ev}.")
        models.check = lambda request, model: played_check(request, model, **({} if len(models.asked["check"]) > 1 else {"numbers": []}))
        self.assertEqual(self.ask(models).outcome, "success")
        self.assertIn("leaves out #1", str(models.asked["check"][1].messages[-1]["content"]))

        models = PlayedModels("North leads with 12.5 {ev}.")
        models.check = lambda request, model: played_check(request, model, numbers=[])
        answer = self.ask(models)
        self.assertEqual((answer.outcome, [c.status for c in answer.criteria], answer.limitations), ("unchecked", ["blocked"], ()))
        self.assertEqual((len(models.asked["check"]), len(models.asked["data_specialist"])), (2, 2))
        self.assertEqual(self.steps("check", "correct"), [("check", "running"), ("check", "failed")])

    def test_an_answer_is_not_called_verified_when_no_model_could_check_it(self) -> None:
        def down(request: ModelRequest, model: ModelProfile) -> ModelResponse:
            raise ProviderError("overloaded", code="provider_error", retryable=False)

        models = PlayedModels("North leads with 12.5 {ev}.")
        models.check = down
        self.assertEqual(self.ask(models).outcome, "unchecked")
        self.assertEqual(self.finished["status"], "completed")

    def test_plain_talk_is_not_checked(self) -> None:
        models = PlayedModels("Hello! What would you like to know?", queries=())
        answer = self.ask(models)
        self.assertEqual((answer.outcome, answer.criteria, len(models.asked["check"])), ("answered", (), 0))
        self.assertEqual(self.steps("check"), [])

    def test_the_planning_model_checks_when_no_reviewer_is_set_up(self) -> None:
        models = PlayedModels("North leads with 12.5 {ev}.")
        self.assertEqual(self.ask(models, checkers=()).outcome, "success")
        self.assertEqual(models.asked["check"][0].role, AgentRole.PLANNER)
        models = PlayedModels("North leads with 12.5 {ev}.")
        self.ask(models)
        self.assertEqual(models.asked["check"][0].role, AgentRole.EVIDENCE_REVIEWER)

    def test_stopping_during_the_check_ends_the_run(self) -> None:
        models = PlayedModels("North leads with 15 {ev}.", "never written")
        self.ask(models, should_cancel=lambda: bool(models.asked["check"]))
        self.assertEqual(self.finished["status"], "cancelled")
        self.assertEqual((len(models.asked["check"]), models.answers), (1, ["never written"]))


class TestDeepAnswersAreChecked(CheckedRunCase):
    def _deep(self, *answers: Any, queries: tuple[str, ...] = ("data_specialist", "evidence_reviewer"), plan: dict[str, Any] = PLAN) -> PlayedModels:
        return PlayedModels(*answers, writer="answer_composer", queries=queries, plan=plan)

    def test_the_writer_gets_its_answer_back_with_the_problems(self) -> None:
        models = self._deep("North leads with 15 {ev}.", "North leads with 12.5 {ev}.")
        answer = self.ask(models, RunMode.DEEP)
        first, second = (json.loads(str(request.messages[-1]["content"])) for request in models.asked["answer_composer"])
        self.assertNotIn("problems", first)
        self.assertIn("No result shows 15", second["problems"][0])
        self.assertIn("North leads with 15", second["previous_answer"])
        self.assertEqual((answer.outcome, {c.status for c in answer.criteria}), ("success", {"verified"}))
        self.assertIn("Names the best region", {c.criterion for c in answer.criteria})
        self.assertIn("1. Names the best region", str(models.asked["check"][0].messages[-1]["content"]))
        self.assertTrue(self.page().endswith(answer.summary_markdown))

    def test_a_review_without_a_query_of_its_own_does_not_count(self) -> None:
        for queries, expected in ((("data_specialist",), "unreviewed"), (("data_specialist", "evidence_reviewer"), "verified")):
            with self.subTest(queries=queries):
                answer = self.ask(self._deep("North leads with 12.5 {ev}.", queries=queries), RunMode.DEEP)
                self.assertEqual({c.criterion: c.status for c in answer.criteria}[REVIEW_CRITERION], expected)
                self.assertEqual(answer.outcome, "success")

    def test_what_the_reviewer_missed_reaches_the_writer_and_the_reader(self) -> None:
        models = self._deep("North leads with 12.5 {ev}.")
        answer = self.ask(models, RunMode.DEEP, replan_evaluator=lambda claims, count: ReviewVerdict(approved=False, gaps=("Refunds are missing",)))
        brief = json.loads(str(models.asked["answer_composer"][0].messages[-1]["content"]))
        self.assertEqual(brief["open_points"], ["Refunds are missing"])
        states = {c.criterion: c.status for c in answer.criteria}
        self.assertEqual((answer.outcome, states[REVIEW_CRITERION], states[NUMBERS_CRITERION]), ("partial_success", "unmet", "verified"))

    def test_a_planner_that_answers_without_looking_is_not_believed(self) -> None:
        talk = {**PLAN, "tasks": [], "reply": "Hello! Ask me about your orders."}
        answer = self.ask(self._deep(plan=talk), RunMode.DEEP)
        self.assertEqual((answer.summary_markdown, answer.outcome), (talk["reply"], "answered"))

        models = self._deep("North leads with 12.5 {ev}.", plan={**talk, "reply": "North leads with 900."})
        answer = self.ask(models, RunMode.DEEP)
        self.assertIn("12.5", answer.summary_markdown)
        self.assertNotIn("900", self.page())


if __name__ == "__main__":
    unittest.main()
