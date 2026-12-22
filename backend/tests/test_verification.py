import re
import tempfile
import unittest
from decimal import Decimal

from app.application.ports.providers import ModelRequest, ModelResponse
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.application.services.verification import GROUNDING_CRITERION, assess_answer, restate_figure, ungrounded_figures
from app.bootstrap.container import build_container
from app.domain.models import RunMode
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from tests.test_tool_loop import ToolCallingGateway, _publish_orders

EV = "ev_0123456789ab"
EVIDENCE = [{"evidence_id": EV, "rows": [["north", 12.5, 1234.5], ["south", 0.1234, 1234567]]}]


class TestRestatedFigures(unittest.TestCase):
    def test_a_new_value_keeps_the_answers_way_of_writing_figures(self) -> None:
        cases = [
            ("₹499,636", "589671", "₹589,671"),
            ("₹4,99,636", "589671", "₹5,89,671"),
            ("₹9,500", "589671", "₹5,89,671"),
            ("$9,500", "1234567", "$1,234,567"),
            ("₹4.8 lakh", "589671", "₹5.9 lakh"),
            ("$1.2M", "950000", "$950,000"),
            ("12.4%", "-3.14159", "-3.1%"),
        ]
        for style, value, expected in cases:
            with self.subTest(style=style, value=value):
                self.assertEqual(restate_figure(style, Decimal(value)), expected)
        self.assertEqual(restate_figure("12.4%", Decimal("3.14159"), signed=True), "+3.1%")


class TestUngroundedFigures(unittest.TestCase):
    def test_matching_formats(self) -> None:
        text = (
            f"North sold 12.5 [{EV}]. Revenue was $1,234.50 [{EV}]. Margin was 12.3% [{EV}]. "
            f"Volume reached 1.2M [{EV}].\n1. In 2024 on 2024-01-31 there were 2 regions."
        )
        self.assertEqual(ungrounded_figures(text, EVIDENCE), [])

    def test_small_counts_and_year_like_figures_are_checked(self) -> None:
        self.assertEqual(ungrounded_figures(f"There were 3 regions [{EV}].", EVIDENCE), ["3"])
        self.assertEqual(ungrounded_figures("We had 42 orders.", EVIDENCE), ["42"])
        self.assertEqual(ungrounded_figures("We had 2000 orders.", EVIDENCE), ["2000"])
        self.assertEqual(ungrounded_figures(f"We had 2 regions [{EV}].", EVIDENCE), [])

    def test_a_row_count_does_not_ground_a_percentage(self) -> None:
        self.assertEqual(ungrounded_figures("Churn rose to 2% this month.", EVIDENCE), ["2%"])
        self.assertEqual(ungrounded_figures(f"Churn rose to 2% [{EV}].", EVIDENCE), ["2%"])
        self.assertEqual(ungrounded_figures(f"Margin was 12.3% [{EV}].", EVIDENCE), [])

    def test_years_ordinals_and_structural_numbers_are_not_figures(self) -> None:
        evidence = [{"evidence_id": EV, "rows": [["2026-10-01", 3000]]}]
        for text in (
            f"Sales in 2026 were ₹3,000 [{EV}].",
            f"FY 2025-26 sales were ₹3,000 [{EV}].",
            f"October 2026 sales were ₹3,000 [{EV}].",
            f"In Q3 2026 the top 3 regions made ₹3,000 [{EV}].",
            f"The 2nd step found ₹3,000 [{EV}].",
            f"2026 revenue was ₹3,000 [{EV}].",
        ):
            self.assertEqual(ungrounded_figures(text, evidence), [], text)

    def test_zero_padded_identifiers_are_not_figures(self) -> None:
        self.assertEqual(ungrounded_figures(f"Order 00102 appears twice [{EV}].", EVIDENCE), [])
        self.assertEqual(ungrounded_figures(f"Customer 0042 paid 999.99 [{EV}].", EVIDENCE), ["999.99"])
        self.assertEqual(ungrounded_figures("Churn was 0.5 overall.", EVIDENCE), ["0.5"])

    def test_indian_grouped_currency_formats(self) -> None:
        evidence = [{"evidence_id": EV, "rows": [[100000, 1234567.89]]}]
        self.assertEqual(ungrounded_figures(f"Revenue was ₹1,00,000 [{EV}] and ₹12,34,567.89 [{EV}].", evidence), [])
        self.assertEqual(ungrounded_figures(f"Revenue was ₹9,00,000 [{EV}].", evidence), ["₹9,00,000"])

    def test_mismatch_and_uncited_figures(self) -> None:
        self.assertEqual(ungrounded_figures(f"North sold 999.99 [{EV}].", EVIDENCE), ["999.99"])
        self.assertEqual(ungrounded_figures("Total was 1,234.5 overall.", EVIDENCE), [])
        self.assertEqual(ungrounded_figures("Total was 4,321.0 overall.", EVIDENCE), ["4,321.0"])

    def test_figures_rounded_half_up_or_half_even_both_match(self) -> None:
        evidence = [{"evidence_id": EV, "rows": [[1_250_000, 0.0125, 2.5]]}]
        for text in ("1.3M", "1.2M", "1.3%", "1.2%", "3 units", "2 units"):
            self.assertEqual(ungrounded_figures(f"It was {text} [{EV}].", evidence), [], text)
        self.assertEqual(ungrounded_figures(f"It was 1.4M [{EV}].", evidence), ["1.4M"])

    def test_a_figure_stated_with_the_wrong_sign_or_direction_is_not_grounded(self) -> None:
        gain = [{"evidence_id": EV, "rows": [[1_250_000, 0.0125]]}]
        loss = [{"evidence_id": EV, "rows": [[-1_250_000, -0.0125]]}]
        for text in ("Profit was −₹1,250,000", "Profit was -₹1,250,000", "Revenue fell 1.25%", "Revenue was down by about 1.25%"):
            self.assertEqual(len(ungrounded_figures(f"{text} [{EV}].", gain)), 1, text)
            self.assertEqual(ungrounded_figures(f"{text} [{EV}].", loss), [], text)
        for text in ("Revenue rose 1.25%", "Revenue grew by 1.25%", "Revenue was up 1.25%"):
            self.assertEqual(ungrounded_figures(f"{text} [{EV}].", gain), [], text)
            self.assertEqual(len(ungrounded_figures(f"{text} [{EV}].", loss)), 1, text)
        for text in ("The loss was ₹1,250,000", "A 1.25% change", "Revenue fell to 1.25% of sales"):
            self.assertEqual(ungrounded_figures(f"{text} [{EV}].", gain), [], text)
            self.assertEqual(ungrounded_figures(f"{text} [{EV}].", loss), [], text)

    def test_days_of_the_month_and_durations_are_not_figures(self) -> None:
        evidence = [{"evidence_id": EV, "rows": [[3000]]}]
        for text in (
            "In the quarter ended March 31 sales were ₹3,000",
            "By 31 March sales were ₹3,000",
            "Over the past 6 months sales were ₹3,000",
            "A 12-month run of ₹3,000",
            "Over 2 years sales were ₹3,000",
        ):
            self.assertEqual(ungrounded_figures(f"{text} [{EV}].", evidence), [], text)
        self.assertEqual(ungrounded_figures(f"Sales were ₹3,000 from 31 stores [{EV}].", evidence), ["31"])
        self.assertEqual(ungrounded_figures(f"March had 31 orders [{EV}].", evidence), ["31"])

    def test_cited_figure_must_come_from_the_cited_evidence(self) -> None:
        other = {"evidence_id": "ev_ba9876543210", "rows": [[777.5]]}
        self.assertEqual(ungrounded_figures("It was 777.5 [ev_0123456789ab].", [*EVIDENCE, other]), ["777.5"])


class TestOutcome(unittest.TestCase):
    def _assess(self, text: str, **kw) -> tuple[str, tuple]:
        args = {"review_approved": None, "review_contradictions": False, "steps_failed": False, "stopped_early": False, **kw}
        return assess_answer(answer_markdown=text, evidence=EVIDENCE, criteria=("Answer the question",), **args)

    def test_rules(self) -> None:
        outcome, criteria = self._assess(f"North sold 12.5 [{EV}].")
        self.assertEqual(outcome, "success")
        # No evidence review ran, so the planned criterion is reported as not reviewed, not as verified.
        self.assertEqual([(c.criterion, c.status) for c in criteria], [(GROUNDING_CRITERION, "verified"), ("Answer the question", "unreviewed")])
        self.assertEqual(criteria[0].evidence_ids, (EV,))
        outcome, criteria = self._assess(f"North sold 12.5 [{EV}].", review_approved=True)
        self.assertEqual((outcome, criteria[1].status), ("success", "verified"))
        self.assertEqual(self._assess(f"North sold 12.5 [{EV}].", steps_failed=True)[0], "partial_success")
        self.assertEqual(self._assess(f"North sold 12.5 [{EV}].", review_approved=False)[0], "partial_success")
        self.assertEqual(self._assess(f"North sold 12.5 [{EV}].", review_contradictions=True)[0], "needs_review")
        outcome, criteria = self._assess(f"North sold 99.75 [{EV}].", steps_failed=True)
        self.assertEqual(outcome, "needs_review")
        self.assertIn("99.75", criteria[0].detail)

    def test_an_answer_with_no_evidence_is_not_reported_as_verified(self) -> None:
        outcome, criteria = assess_answer(
            answer_markdown="The data cannot answer this question.", evidence=[], criteria=("Answer the question",),
            review_approved=None, review_contradictions=False, steps_failed=False, stopped_early=False,
        )
        self.assertEqual((outcome, criteria[0].status), ("partial_success", "blocked"))
        self.assertIn("No query results", criteria[0].detail)


class CitingGateway(ToolCallingGateway):
    def __init__(self, figure: str) -> None:
        super().__init__()
        self.figure = figure

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        response = super().invoke(request, provider_profile, model_profile, api_key)
        found = re.findall(r"ev_[0-9a-f]{12}", " ".join(str(m.get("content")) for m in request.messages))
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

    def test_grounded_answer_is_success(self) -> None:
        answer, finished = self._run("12.50")
        self.assertIn("North leads with 12.50 [ev_", answer.summary_markdown)
        self.assertEqual((answer.outcome, finished["outcome"], finished["status"]), ("success", "success", "completed"))

    def test_answer_citing_a_number_not_in_evidence_needs_review(self) -> None:
        answer, finished = self._run("99.75")
        self.assertEqual((answer.outcome, finished["outcome"]), ("needs_review", "needs_review"))
        self.assertEqual(answer.criteria[0].status, "failed")
        self.assertTrue(any("could not be matched" in lim for lim in answer.limitations))
        self.assertIn("North leads with 99.75", answer.summary_markdown)


if __name__ == "__main__":
    unittest.main()
