import json
import tempfile
import unittest
from collections import Counter

from app.application.ports.providers import ModelRequest, ModelResponse
from app.application.services.orchestration_service import InvestigationOrchestrator, _evidence_verdict
from app.application.services.verification import stated_figures
from app.bootstrap.container import build_container
from app.domain.models import Claim, RunMode
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from tests.support import played_check
from tests.test_direct_answers import RoleCountingGateway
from tests.test_tool_loop import _publish_orders


class _ToolRecordingGateway(RoleCountingGateway):
    def __init__(self) -> None:
        super().__init__()
        self.tools_by_role: dict[str, set[str]] = {}

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        self.tools_by_role.setdefault(request.role.value, set()).update(t.name for t in request.tools or ())
        return super().invoke(request, provider_profile, model_profile, api_key)


def _orchestrate(question: str, mode: RunMode, gateway, prior_turns=None):
    with tempfile.TemporaryDirectory() as td:
        c = build_container(artifact_root=td)
        c.providers.register(gateway)
        c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
        events: list = []
        answer = InvestigationOrchestrator(c).execute_local(
            run_id="run_steps", workspace_id="ws1", question=question, mode=mode, snapshot_id="snap1",
            snapshot={**_publish_orders(c), "snapshot_id": f"snap_steps_{mode.value}_{len(question)}"},
            emit_event=events.append, prior_turns=prior_turns,
        )
        totals = c.budget_ledger.get_run_totals("run_steps")
        return answer, events, totals


class TestSpecialistToolManifest(unittest.TestCase):
    def test_specialists_are_not_offered_the_task_tool(self) -> None:
        gateway = _ToolRecordingGateway()
        _orchestrate("Total sales", RunMode.DEEP, gateway)
        self.assertIn("run_query_ir", gateway.tools_by_role.get("data_specialist", set()))
        offered = set().union(*gateway.tools_by_role.values())
        self.assertNotIn("task", offered, gateway.tools_by_role)
        self.assertEqual(offered, {"run_query_ir", "calculate", "explain_change", "propose_dashboard", "state_assumptions"})


class _NoFiguresGateway:
    """Planner plans one analysis step and a review; the analysis step answers without querying or giving figures."""

    provider_id = ProviderId.OPENAI

    def __init__(self, step_text: str) -> None:
        self.calls: Counter[str] = Counter()
        self.step_text = step_text

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        if check := played_check(request, model_profile):
            return check
        role = request.role.value
        self.calls[role] += 1
        if role == "planner":
            text = json.dumps({
                "needs_clarification": False, "clarification_question": None, "goal": "Answer",
                "completion_criteria": ["Answer grounded"],
                "tasks": [
                    {"task_id": "t1", "kind": "data_specialist", "objective": "Describe the status column", "dependencies": [],
                     "required_inputs": [], "acceptance_criteria": ["Figures cite evidence"]},
                    {"task_id": "t2", "kind": "evidence_reviewer", "objective": "Check t1", "dependencies": ["t1"],
                     "required_inputs": ["t1"], "acceptance_criteria": ["Verdict lists gaps"]},
                ],
            })
        elif role == "data_specialist":
            text = self.step_text
        elif role == "evidence_reviewer":
            text = json.dumps({"approved": True, "gaps": [], "contradictions": [], "summary": "Nothing to check."})
        else:
            text = self.step_text
        return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text=text, input_tokens=5, output_tokens=5)


class TestStepsWithoutFigures(unittest.TestCase):
    @staticmethod
    def _claim(cid: str, statement: str) -> Claim:
        return Claim(claim_id=cid, label="unverified_observation", statement=statement, value=None, unit=None, currency=None, evidence_ids=())

    def test_stated_figures_ignores_dates_years_and_evidence_ids(self) -> None:
        self.assertEqual(stated_figures("Hello! Ask me a question about your dataset."), [])
        self.assertEqual(stated_figures("There is no refunds column in 2024 or on 2024-10-01 [ev_0123456789ab]."), [])
        self.assertEqual(stated_figures("1. Revenue was $1,200 [ev_0123456789ab] and grew 4%."), ["$1,200", "4%"])

    def test_a_claim_without_figures_needs_no_evidence(self) -> None:
        verdict = _evidence_verdict([self._claim("clm_t1", "The dataset has no refunds column, so this can't be answered.")], set(), set())
        self.assertTrue(verdict.approved)
        self.assertEqual(verdict.gaps, ())

    def test_figures_anywhere_in_the_step_still_need_evidence(self) -> None:
        clipped = self._claim("clm_t1", "Here is what I found in the orders table")
        self.assertTrue(_evidence_verdict([clipped], set(), set()).approved)
        verdict = _evidence_verdict([clipped], set(), set(), {"t1": "Here is what I found in the orders table: revenue was 4,500."})
        self.assertFalse(verdict.approved)
        self.assertIn("step t1 gave figures without query evidence", verdict.gaps[0])

    def test_deep_step_reporting_no_figures_is_not_replanned(self) -> None:
        gateway = _NoFiguresGateway("The dataset has no column describing refunds, so this cannot be answered from it.")
        answer, events, _ = _orchestrate("What do refunds look like?", RunMode.DEEP, gateway)
        self.assertEqual(gateway.calls["planner"], 1, gateway.calls)
        self.assertEqual(gateway.calls["evidence_reviewer"], 1, gateway.calls)
        planned = [task for e in events if e.type.value == "plan.updated" for task in e.payload["tasks"]]
        self.assertFalse([t for t in planned if "remediate" in t], planned)
        self.assertNotIn("The review found unresolved gaps after the available remediation steps.", answer.limitations)

    def test_deep_step_giving_figures_without_evidence_is_still_replanned(self) -> None:
        gateway = _NoFiguresGateway("Refunds totalled 4,500 last month.")
        _, events, _ = _orchestrate("What do refunds look like?", RunMode.DEEP, gateway)
        self.assertGreaterEqual(gateway.calls["planner"], 2, gateway.calls)
        planned = [task for e in events if e.type.value == "plan.updated" for task in e.payload["tasks"]]
        self.assertTrue([t for t in planned if "remediate" in t], planned)


if __name__ == "__main__":
    unittest.main()
