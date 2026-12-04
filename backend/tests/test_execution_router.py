import re
import tempfile
import unittest
from collections import Counter

from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.execution_router import ExecutionRoute, choose_route, tables_named
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.bootstrap.container import build_container
from app.domain.models import RunMode
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from tests.test_tool_loop import QUERY, _publish_orders

ONE_TABLE = {"table_details": [{"name": "orders"}]}


class TestChooseRoute(unittest.TestCase):
    def route(self, question: str, **kw) -> ExecutionRoute:
        args = {"mode": RunMode.QUICK, "snapshot": ONE_TABLE, "has_prior_turns": False, "has_clarification": False, **kw}
        return choose_route(question=question, **args).route

    def test_simple_single_metric_questions_go_direct(self) -> None:
        for q in ("What were total fees in October?", "Total sales by region", "How many orders are there?"):
            self.assertEqual(self.route(q), ExecutionRoute.DIRECT_QUERY, q)

    def test_on_several_tables_a_question_that_names_one_goes_direct(self) -> None:
        shop = {"table_details": [{"name": n} for n in ("fees", "orders", "payouts", "refunds", "order_items")]}
        for q in ("How much did we pay in fees?", "What is the total of confirmed payouts?", "How many orders were paid?"):
            self.assertEqual(self.route(q, snapshot=shop), ExecutionRoute.DIRECT_QUERY, q)
        self.assertEqual(tables_named("Top order items by count", [t["name"] for t in shop["table_details"]]), {"order_items"})
        for q in ("Total sales by region", "Orders and refunds by day"):
            self.assertEqual(self.route(q, snapshot=shop), ExecutionRoute.STANDARD, q)

    def test_everything_else_is_planned(self) -> None:
        for q in (
            "Compare fees in October and September",
            "Why did refunds grow?",
            "Sales this month versus last month",
            "Reconcile payouts against orders",
            "What were fees? And which region led?",
            "word " * 40,
        ):
            self.assertEqual(self.route(q), ExecutionRoute.STANDARD, q)
        self.assertEqual(self.route("Total fees", snapshot={"table_details": [{"name": "a"}, {"name": "b"}]}), ExecutionRoute.STANDARD)
        self.assertEqual(self.route("Total fees", snapshot={"table_details": []}), ExecutionRoute.STANDARD)
        self.assertEqual(self.route("Total fees", snapshot=None), ExecutionRoute.STANDARD)
        self.assertEqual(self.route("Total fees", has_prior_turns=True), ExecutionRoute.STANDARD)
        self.assertEqual(self.route("Total fees", has_clarification=True), ExecutionRoute.STANDARD)
        self.assertEqual(self.route("Total fees", mode=RunMode.DEEP), ExecutionRoute.DEEP)


class RoleCountingGateway:
    provider_id = ProviderId.OPENAI

    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.system_prompts: dict[str, set[str]] = {}

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        self.calls[request.role.value] += 1
        system = " ".join(str(m.get("content")) for m in request.messages if m.get("role") == "system")
        self.system_prompts.setdefault(request.role.value, set()).add(system)
        tool_msgs = [m for m in request.messages if m.get("role") == "tool"]
        names = {t.name for t in request.tools or ()}
        if "run_query_ir" in names and not tool_msgs:
            return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text="", tool_calls=(ToolCallResult("q1", "run_query_ir", QUERY),))
        found = re.findall(r"ev_[0-9a-f]{12}", " ".join(str(m.get("content")) for m in request.messages))
        text = f"North leads with 12.5 [{found[-1]}]." if found else "No data."
        return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text=text, input_tokens=5, output_tokens=5)


class TestRoutedRuns(unittest.TestCase):
    def _run(self, question: str, mode: RunMode = RunMode.QUICK, tables: tuple[str, ...] = ()):
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            gateway = RoleCountingGateway()
            c.providers.register(gateway)
            c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            events: list = []
            saved: list[dict] = []
            snapshot = {**_publish_orders(c), "snapshot_id": f"snap_route_{mode.value}_{len(question)}_{len(tables)}"}
            if tables:
                snapshot["table_details"] = [*snapshot["table_details"], *({"name": name, "columns": []} for name in tables)]
            answer = InvestigationOrchestrator(c).execute_local(
                run_id="run_route", workspace_id="ws1", question=question, mode=mode, snapshot_id="snap1",
                snapshot=snapshot, emit_event=events.append, on_plan=saved.append,
            )
            self.gateway = gateway
            return answer, gateway.calls, events, saved

    def test_single_metric_question_uses_two_model_calls(self) -> None:
        answer, calls, events, saved = self._run("Which region has the most sales?")
        self.assertEqual(sum(calls.values()), 2, calls)
        self.assertEqual(set(calls), {"data_specialist"})
        self.assertIn("North leads with 12.5 [ev_", answer.summary_markdown)
        self.assertEqual(answer.outcome, "success")
        self.assertEqual(answer.route, "direct_query")
        plan = [e.payload for e in events if e.type.value == "plan.updated"][-1]
        finished = [e.payload for e in events if e.type.value == "run.finished"][-1]
        self.assertEqual((plan["route"], finished["route"], saved[-1]["route"]), ("direct_query",) * 3)

    def test_a_named_table_on_a_bigger_dataset_still_takes_two_calls(self) -> None:
        answer, calls, _, _ = self._run("What were total orders sales?", tables=("refunds",))
        self.assertEqual((answer.route, dict(calls)), ("direct_query", {"data_specialist": 2}))

    def test_the_analyst_writes_the_answer_when_no_writer_follows(self) -> None:
        answer, calls, _, _ = self._run("Which region has the most sales?")
        self.assertEqual(answer.route, "direct_query")
        self.assertTrue(all("No other step follows" in p for p in self.gateway.system_prompts["data_specialist"]))

    def test_a_one_step_plan_has_no_answer_writer(self) -> None:
        # The fake planner's reply is unusable, so the standard one-step plan runs: its finding is the answer.
        answer, calls, events, _ = self._run("Compare north and south sales")
        self.assertGreaterEqual(calls["planner"], 1)
        self.assertEqual(calls["answer_composer"], 0)
        self.assertEqual(answer.route, "standard")
        self.assertIn("North leads with 12.5 [ev_", answer.summary_markdown)
        self.assertTrue(all("No other step follows" in p for p in self.gateway.system_prompts["data_specialist"]))

    def test_deep_steps_report_to_the_writer_and_skip_reconciling_one_table(self) -> None:
        answer, calls, _, _ = self._run("Total sales", mode=RunMode.DEEP)
        self.assertEqual(calls["reconciliation_specialist"], 0)
        self.assertGreaterEqual(calls["answer_composer"], 1)
        self.assertFalse(any("No other step follows" in p for p in self.gateway.system_prompts["data_specialist"]))

    def test_deep_mode_is_never_shortened(self) -> None:
        answer, calls, _, _ = self._run("Total sales", mode=RunMode.DEEP)
        self.assertGreaterEqual(calls["planner"], 1)
        self.assertEqual(answer.route, "deep")


class TestStandardDeepPlan(unittest.TestCase):
    def test_reconciliation_only_runs_when_there_are_tables_to_match(self) -> None:
        from app.application.services.orchestration_service import _default_plan

        one = _default_plan("q", RunMode.DEEP, "s1", "sem1", table_count=1)
        self.assertEqual([t.task_id for t in one.tasks], ["t1_analyze", "t2_review"])
        self.assertEqual(one.tasks[-1].dependencies, ("t1_analyze",))
        two = _default_plan("q", RunMode.DEEP, "s1", "sem1", table_count=2)
        self.assertEqual([t.task_id for t in two.tasks], ["t1_analyze", "t1_reconcile", "t2_review"])
        self.assertEqual(two.tasks[-1].dependencies, ("t1_analyze", "t1_reconcile"))
        self.assertEqual([t.task_id for t in _default_plan("q", RunMode.QUICK, "s1", "sem1", table_count=1).tasks], ["t1_analyze"])


if __name__ == "__main__":
    unittest.main()
