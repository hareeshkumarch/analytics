import tempfile
import unittest
from decimal import Decimal

from app.application.ports.providers import ModelRequest, ModelResponse
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.application.services.text_scan import evidence_ids_in
from app.application.services.verification import cited_figures, restate_figure
from app.bootstrap.container import build_container
from app.domain.models import RunMode
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from tests.test_tool_loop import ToolCallingGateway, _publish_orders


class TestRestatedFigures(unittest.TestCase):
    def test_a_new_value_keeps_the_answers_way_of_writing_figures(self) -> None:
        cases = [
            ("₹499,636", "589671", 0, "₹589,671"),
            ("₹4,99,636", "589671", 0, "₹5,89,671"),
            ("₹9,500", "589671", 0, "₹5,89,671"),
            ("$9,500", "1234567", 0, "$1,234,567"),
            ("₹4.8 lakh", "589671", 5, "₹5.9 lakh"),
            ("$1.2M", "950000", 6, "$950,000"),
            ("₹4.8 lakh", "589671", 0, "₹5,89,671"),
            ("12.4%", "-3.14159", 0, "-3.1%"),
        ]
        for style, value, power, expected in cases:
            with self.subTest(style=style, value=value, power=power):
                self.assertEqual(restate_figure(style, Decimal(value), power=power), expected)
        self.assertEqual(restate_figure("12.4%", Decimal("3.14159"), signed=True), "+3.1%")


class TestCitedFigures(unittest.TestCase):
    def test_list_numbers_are_not_figures(self) -> None:
        text = "Q3 was highest at **28.9** [ev_0123456789ab].\n\n1. Q3: 28,927,257.11 [ev_0123456789ab]\n2. Q1: 28,875,639.25 [ev_0123456789ac]"
        found = [(figure.text, ids) for figure, ids in cited_figures(text)]
        self.assertEqual(found, [("28.9", ("ev_0123456789ab",)), ("28,927,257.11", ("ev_0123456789ab",)), ("28,875,639.25", ("ev_0123456789ac",))])


class CitingGateway(ToolCallingGateway):
    def __init__(self, figure: str) -> None:
        super().__init__()
        self.figure = figure

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        response = super().invoke(request, provider_profile, model_profile, api_key)
        found = evidence_ids_in(" ".join(str(m.get("content")) for m in request.messages))
        if response.tool_calls or request.structured_schema or not found:
            return response
        return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text=f"North leads with {self.figure} [{found[-1]}].")


class TestRunOutcome(unittest.TestCase):
    def _run(self, figure: str):
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            c.providers.register(CitingGateway(figure))
            c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            events = []
            answer = InvestigationOrchestrator(c).execute_local(
                run_id="run_v", workspace_id="ws1", question="Which region sells most?", mode=RunMode.QUICK,
                snapshot_id="snap1", snapshot=_publish_orders(c), emit_event=events.append,
            )
            finished = [e for e in events if e.type.value == "run.finished"][-1].payload
            return answer, finished

    def test_an_answer_whose_figures_match_their_cells_is_verified(self) -> None:
        answer, finished = self._run("12.50")
        self.assertIn("North leads with 12.50 [ev_", answer.summary_markdown)
        self.assertEqual((answer.outcome, finished["outcome"], finished["status"]), ("success", "success", "completed"))
        self.assertEqual({c.status for c in answer.criteria}, {"verified"})

    def test_an_answer_with_a_figure_no_result_shows_needs_review(self) -> None:
        answer, finished = self._run("99.75")
        self.assertEqual((answer.outcome, finished["outcome"]), ("needs_review", "needs_review"))
        self.assertEqual(answer.criteria[0].status, "failed")
        self.assertIn("“North leads with 99.75.”: No result shows 99.75 for this.", answer.limitations)
        self.assertIn("North leads with 99.75", answer.summary_markdown)


if __name__ == "__main__":
    unittest.main()
