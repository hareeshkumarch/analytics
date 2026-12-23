import dataclasses
import os
import tempfile
import unittest
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.adapters.orchestration import supervisor as supervisor_module
from app.api.main import create_app
from app.api.support import all_workspaces_daily_quota, workspace_daily_quota
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.bootstrap.container import build_container
from app.domain.limits import DEEP_BUDGET_LIMITS, QUICK_BUDGET_LIMITS
from app.domain.models import RunMode, RunStatus
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from app.application.services.text_scan import evidence_ids_in
from tests.test_tool_loop import QUERY, _publish_orders
from tests.support import hold_runs_in_queue, played_check


class HeavyAnalystGateway:
    provider_id = ProviderId.OPENAI

    def __init__(self, analyst_tokens: int) -> None:
        self.analyst_tokens = analyst_tokens
        self.roles: list[str] = []

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        if check := played_check(request, model_profile):
            self.roles.append("check")
            return check
        self.roles.append(request.role.value)
        tokens = self.analyst_tokens if request.role.value == "data_specialist" else 100
        names = {t.name for t in request.tools or ()}
        if "run_query_ir" in names and not [m for m in request.messages if m.get("role") == "tool"]:
            return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text="", tool_calls=(ToolCallResult("q", "run_query_ir", QUERY),), input_tokens=tokens)
        found = evidence_ids_in(" ".join(str(m.get("content")) for m in request.messages))
        text = f"North leads with 12.5 [{found[-1]}]." if found else "Reviewed."
        return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text=text, input_tokens=tokens, output_tokens=10)


class TestProfiles(unittest.TestCase):
    def test_modes_have_their_own_ceilings_and_a_final_answer_reserve(self) -> None:
        self.assertLess(QUICK_BUDGET_LIMITS.total_tokens, DEEP_BUDGET_LIMITS.total_tokens)
        for limits in (QUICK_BUDGET_LIMITS, DEEP_BUDGET_LIMITS):
            self.assertGreater(limits.finalization_reserve_tokens, 0)
            self.assertLess(limits.finalization_reserve_tokens, limits.total_tokens)


class TestTokenCeiling(unittest.TestCase):
    def test_hitting_the_ceiling_stops_new_work_and_still_answers_and_checks(self) -> None:
        small = dataclasses.replace(DEEP_BUDGET_LIMITS, total_tokens=360_000, concurrent_specialists=1)
        with tempfile.TemporaryDirectory() as td, patch.object(supervisor_module, "limits_for", return_value=small):
            os.environ["AGENT_RUNTIME"] = "deepagents"
            c = build_container(artifact_root=td)
            gateway = HeavyAnalystGateway(analyst_tokens=145_000)
            c.providers.register(gateway)
            c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            events: list = []
            answer = InvestigationOrchestrator(c).execute_local(
                run_id="run_ceiling", workspace_id="ws1", question="Total sales by region", mode=RunMode.DEEP,
                snapshot_id="snap1", snapshot={**_publish_orders(c), "snapshot_id": "snap_ceiling"}, emit_event=events.append,
            )
        finished = [e.payload for e in events if e.type.value == "run.finished"][-1]
        self.assertEqual(finished["status"], "completed")
        self.assertTrue(any("limit of 360,000 tokens" in lim for lim in answer.limitations), answer.limitations)
        self.assertNotIn("evidence_reviewer", gateway.roles)
        self.assertEqual(gateway.roles[-2:], ["answer_composer", "check"])
        self.assertIn("North leads with 12.5", answer.summary_markdown)
        self.assertEqual(answer.outcome, "partial_success")
        warnings = [e.payload for e in events if e.type.value == "budget.warning"]
        self.assertEqual([w["resource"] for w in warnings], ["tokens"])
        self.assertGreaterEqual(warnings[0]["used"], 0.8 * warnings[0]["limit"])


class TestWorkspaceDailyQuota(unittest.TestCase):
    def test_runs_beyond_the_daily_limit_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"WORKSPACE_DAILY_RUN_LIMIT": "2", "GLOBAL_DAILY_RUN_LIMIT": "10"}):
            client = TestClient(hold_runs_in_queue(create_app(build_container(artifact_root=td))))
            body = {"question": "q"}
            self.assertEqual([client.post("/api/v1/workspaces/ws1/runs", json=body).status_code for _ in range(2)], [202, 202])
            refused = client.post("/api/v1/workspaces/ws1/runs", json=body)
            self.assertEqual(refused.status_code, 429)
            self.assertIn("daily limit of 2", refused.text)
            self.assertEqual(client.post("/api/v1/workspaces/ws2/runs", json=body).status_code, 202)

    def test_new_workspace_ids_share_the_limit_for_all_workspaces(self) -> None:
        body = {"question": "q"}
        with patch.dict(os.environ, {"WORKSPACE_DAILY_RUN_LIMIT": "2", "WORKSPACE_DAILY_COST_LIMIT_USD": "3"}):
            os.environ.pop("GLOBAL_DAILY_RUN_LIMIT", None)
            os.environ.pop("GLOBAL_DAILY_COST_LIMIT_USD", None)
            self.assertEqual(all_workspaces_daily_quota(), (2, Decimal("3")))
            with tempfile.TemporaryDirectory() as td:
                client = TestClient(hold_runs_in_queue(create_app(build_container(artifact_root=td))))
                self.assertEqual([client.post(f"/api/v1/workspaces/ws{i}/runs", json=body).status_code for i in (1, 2)], [202, 202])
                refused = client.post("/api/v1/workspaces/ws3/runs", json=body)
                self.assertEqual(refused.status_code, 429)
                self.assertIn("All workspaces together reached the daily limit of 2 questions", refused.text)
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"WORKSPACE_DAILY_COST_LIMIT_USD": "5", "GLOBAL_DAILY_COST_LIMIT_USD": "1"}):
            app = hold_runs_in_queue(create_app(build_container(artifact_root=td)))
            client = TestClient(app)
            run_id = client.post("/api/v1/workspaces/ws1/runs", json=body).json()["run_id"]
            ledger = app.state.container.budget_ledger
            ledger.settle(ledger.reserve(run_id, "op", "a1", 1000, Decimal("2"), False, None).reservation_id, 1000, Decimal("2"))
            refused = client.post("/api/v1/workspaces/ws2/runs", json=body)
            self.assertEqual(refused.status_code, 429)
            self.assertIn("All workspaces together reached the daily spending limit of $1", refused.text)

    def test_deleting_runs_gives_back_neither_their_spend_nor_their_count(self) -> None:
        runs = "/api/v1/workspaces/ws1/runs"
        for limits, refusal in (
            ({"WORKSPACE_DAILY_RUN_LIMIT": "5", "WORKSPACE_DAILY_COST_LIMIT_USD": "1"}, "daily spending limit of $1"),
            ({"WORKSPACE_DAILY_RUN_LIMIT": "1", "WORKSPACE_DAILY_COST_LIMIT_USD": "off"}, "daily limit of 1 questions"),
        ):
            with self.subTest(refusal=refusal), tempfile.TemporaryDirectory() as td, patch.dict(os.environ, limits):
                app = hold_runs_in_queue(create_app(build_container(artifact_root=td)))
                client = TestClient(app)
                run_id = client.post(runs, json={"question": "q"}).json()["run_id"]
                ledger = app.state.container.budget_ledger
                ledger.settle(ledger.reserve(run_id, "op", "a1", 1000, Decimal("5"), False, None).reservation_id, 1000, Decimal("5"))
                app.state.repo_runs.update_status(run_id, RunStatus.COMPLETED)
                app.state.runs.pop(run_id, None)
                self.assertIn(refusal, client.post(runs, json={"question": "q"}).text)
                self.assertEqual(client.delete(f"{runs}/{run_id}").status_code, 200)
                self.assertEqual(client.get(f"{runs}/{run_id}").status_code, 404)
                self.assertEqual(client.get(runs).json()["runs"], [])
                refused = client.post(runs, json={"question": "q"})
                self.assertEqual(refused.status_code, 429)
                self.assertIn(refusal, refused.text)
                usage = client.get("/api/v1/workspaces/ws1/usage").json()
                self.assertEqual(
                    [(r["run_id"], r["status"], r["question"], Decimal(r["total_cost_usd"])) for r in usage["runs"]],
                    [(run_id, "deleted", "", Decimal(5))],
                )

    def test_limits_are_on_by_default_and_off_removes_them(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WORKSPACE_DAILY_RUN_LIMIT", None)
            os.environ.pop("WORKSPACE_DAILY_COST_LIMIT_USD", None)
            self.assertEqual(workspace_daily_quota(), (200, Decimal("25")))
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"WORKSPACE_DAILY_RUN_LIMIT": "off", "WORKSPACE_DAILY_COST_LIMIT_USD": "Off"}):
            self.assertEqual(workspace_daily_quota(), (None, None))
            client = TestClient(hold_runs_in_queue(create_app(build_container(artifact_root=td))))
            for _ in range(3):
                self.assertEqual(client.post("/api/v1/workspaces/ws1/runs", json={"question": "q"}).status_code, 202)

    def test_a_bad_limit_fails_loudly_instead_of_meaning_unlimited(self) -> None:
        for name, raw in (("WORKSPACE_DAILY_RUN_LIMIT", "0"), ("WORKSPACE_DAILY_RUN_LIMIT", "2OO"), ("WORKSPACE_DAILY_COST_LIMIT_USD", "-5"), ("WORKSPACE_DAILY_COST_LIMIT_USD", "NaN")):
            with self.subTest(raw=raw), patch.dict(os.environ, {name: raw}):
                with self.assertRaises(ValueError):
                    workspace_daily_quota()
                with tempfile.TemporaryDirectory() as td, self.assertRaises(ValueError):
                    hold_runs_in_queue(create_app(build_container(artifact_root=td)))  # checked at startup, not on the first question


if __name__ == "__main__":
    unittest.main()
