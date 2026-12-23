import base64
import json
import tempfile
import unittest
from typing import Any

from fastapi.testclient import TestClient

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.api.main import create_app
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.tool_definitions import PROPOSE_DASHBOARD_TOOL, QUERY_TOOLS
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.bootstrap.container import build_container
from app.domain.limits import MAX_PROPOSED_CARDS
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from tests.support import played_check
from tests.test_tool_loop import QUERY, _publish_orders

B = "/api/v1/workspaces/ws1"
TOTAL = {"operation": "aggregate", "purpose": "Total", "table_id": "orders", "metrics": [{"alias": "total", "func": "sum", "field_id": "amount"}]}


def _box(td: str) -> AnalyticsToolbox:
    c = build_container(artifact_root=td)
    return AnalyticsToolbox(
        engine=SnapshotQueryEngine(c.artifacts, SqlGlotQueryCompiler()), snapshot=_publish_orders(c), semantics=None, budget=ToolBudget(40, 20),
        definitions=(*QUERY_TOOLS, PROPOSE_DASHBOARD_TOOL),
    )


def _propose(box: AnalyticsToolbox, **arguments: Any) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    out = box.execute(ToolCallResult("c", PROPOSE_DASHBOARD_TOOL.name, {"name": "Sales overview", **arguments}))
    return out.is_error, json.loads(out.content), out.summary


class TestProposeDashboard(unittest.TestCase):
    def test_a_proposal_names_each_card_by_what_it_shows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            total = box.execute(ToolCallResult("c", "run_query_ir", TOTAL)).evidence["evidence_id"]
            by_region = box.execute(ToolCallResult("c", "run_query_ir", QUERY)).evidence["evidence_id"]
            failed, payload, summary = _propose(
                box, cards=[{"evidence_id": total, "title": "Total sales"}, {"evidence_id": by_region, "title": "Sales by region"}]
            )
            self.assertFalse(failed, payload)
            figure, chart = summary["dashboard"]["cards"]
            self.assertEqual(summary["dashboard"]["name"], "Sales overview")
            self.assertEqual((figure["part"], figure["shows"], figure["value"]), (f"{total}/total", "figure", "17.50"))
            self.assertEqual((chart["part"], chart["shows"], chart["rows"]), (by_region, "chart", 2))
            self.assertEqual(chart["chart"]["evidence_id"], by_region)
            self.assertEqual(payload["evidence_refs"], [total, by_region])

    def test_cards_that_name_no_result_of_the_run_are_refused_for_free(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            total = box.execute(ToolCallResult("c", "run_query_ir", TOTAL)).evidence["evidence_id"]
            by_region = box.execute(ToolCallResult("c", "run_query_ir", QUERY)).evidence["evidence_id"]
            used = box.budget.used_analytical
            cases = {
                "this run": [{"evidence_id": "ev_000000000000", "title": "Made up"}],
                "leave out column": [{"evidence_id": by_region, "title": "By region", "column": "total"}],
                "numeric column": [{"evidence_id": total, "title": "Total", "column": "nope"}],
                "repeats": [{"evidence_id": total, "title": "Total"}, {"evidence_id": total, "title": "Again"}],
                "title of 1": [{"evidence_id": total, "title": "  "}],
                f"1 to {MAX_PROPOSED_CARDS} cards": [{"evidence_id": total, "title": f"Card {n}"} for n in range(MAX_PROPOSED_CARDS + 1)],
            }
            for wanted, cards in cases.items():
                with self.subTest(wanted):
                    failed, payload, _ = _propose(box, cards=cards)
                    self.assertTrue(failed)
                    self.assertIn(wanted, payload["safe_message"])
            self.assertTrue(_propose(box, name="", cards=[{"evidence_id": total, "title": "Total"}])[0])
            self.assertEqual(box.budget.used_analytical, used)


class _DashboardGateway:
    provider_id = ProviderId.OPENAI

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        self.requests.append(request)
        if check := played_check(request, model_profile):
            return check
        results = [json.loads(m["content"]) for m in request.messages if m.get("role") == "tool"]
        if not results:
            calls = (ToolCallResult("q1", "run_query_ir", {**TOTAL, "table_id": "orders"}), ToolCallResult("q2", "run_query_ir", {**QUERY, "table_id": "orders"}))
            return ModelResponse(self.provider_id, model_profile.model_id, text="", tool_calls=calls)
        ids = [r["evidence_id"] for r in results if "evidence_id" in r]
        if len(results) == 2:
            cards = [{"evidence_id": ids[0], "title": "Total sales"}, {"evidence_id": ids[1], "title": "Sales by region"}]
            call = ToolCallResult("d1", PROPOSE_DASHBOARD_TOOL.name, {"name": "Sales overview", "cards": cards})
            return ModelResponse(self.provider_id, model_profile.model_id, text="", tool_calls=(call,))
        return ModelResponse(self.provider_id, model_profile.model_id, text=f"Here is a sales overview: total sales and sales by region [{ids[0]}].")


class TestDashboardFromChat(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.container = build_container(artifact_root=self._td.name)
        self.container.providers.register(_DashboardGateway())
        self.container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
        self.client = TestClient(create_app(self.container))

    def tearDown(self) -> None:
        self._td.cleanup()

    def _ask(self) -> tuple[str, dict[str, Any]]:
        csv = base64.b64encode(b"region,amount\nnorth,10\nsouth,5\nnorth,2.5\n").decode("ascii")
        made = self.client.post(
            f"{B}/connectors/extract",
            json={"family": "uploaded_file", "config": {"format": "csv", "table_name": "orders", "raw_base64": csv}, "selected_tables": ["orders"]},
        ).json()
        snapshot_id = made["snapshot"]["snapshot_id"]
        self.client.post(f"{B}/semantics/{snapshot_id}/approve", json={"expected_version": made["semantics"]["version"]})
        run = self.client.post(f"{B}/runs", json={"question": "Build me a sales dashboard", "snapshot_id": snapshot_id, "execute_inline": True}).json()
        events = [json.loads(line[5:]) for line in self.client.get(f"{B}/runs/{run['run_id']}/events").text.splitlines() if line.startswith("data:")]
        proposed = next(e["payload"]["dashboard"] for e in events if e["type"] == "tool.result" and e["payload"].get("tool") == PROPOSE_DASHBOARD_TOOL.name)
        return run["run_id"], proposed

    def test_the_person_creates_the_proposed_dashboard_with_the_cards_they_kept(self) -> None:
        run_id, proposed = self._ask()
        self.assertEqual([c["title"] for c in proposed["cards"]], ["Total sales", "Sales by region"])
        kept = [{"part": c["part"], "title": c["title"]} for c in proposed["cards"]]
        made = self.client.post(f"{B}/dashboards", json={"name": "Weekly sales", "from_answer": {"run_id": run_id, "cards": kept}})
        self.assertEqual(made.status_code, 201, made.text)
        opened = self.client.get(f"{B}/pins", params={"dashboard_id": made.json()["dashboard_id"]}).json()["pins"]
        self.assertEqual([(p["card"], p["card_building"]) for p in opened], [(None, True), (None, True)])
        pins = self.client.get(f"{B}/pins", params={"dashboard_id": made.json()["dashboard_id"]}).json()["pins"]
        self.assertEqual([(p["title"], p["part"], p["card_building"]) for p in pins], [("Total sales", kept[0]["part"], False), ("Sales by region", kept[1]["part"], False)])
        self.assertEqual([p["question_text"] for p in pins], ["Total", "Total amount by region"])
        card = next(p for p in pins if p["title"] == "Total sales")["card"]
        self.assertTrue(card, pins)
        result = self.client.post(f"{B}/cards/{card['card_id']}/execute").json()
        self.assertEqual(result["headline"]["value"], 17.5)

    def test_a_dashboard_from_an_answer_only_takes_that_answers_results(self) -> None:
        run_id, proposed = self._ask()
        part = proposed["cards"][0]["part"]
        cases = [
            ({"run_id": "run_missing", "cards": [{"part": part, "title": "Total"}]}, 404),
            ({"run_id": run_id, "cards": [{"part": "ev_000000000000", "title": "Made up"}]}, 422),
            ({"run_id": run_id, "cards": [{"part": f"{part}x", "title": "Wrong column"}]}, 422),
            ({"run_id": run_id, "cards": [{"part": part, "title": "Total"}, {"part": part, "title": "Again"}]}, 422),
            ({"run_id": run_id, "cards": []}, 422),
        ]
        for from_answer, status in cases:
            with self.subTest(from_answer=from_answer):
                self.assertEqual(self.client.post(f"{B}/dashboards", json={"name": "Try", "from_answer": from_answer}).status_code, status)
        both = {"name": "Try", "copy_of": "default", "from_answer": {"run_id": run_id, "cards": [{"part": part, "title": "Total"}]}}
        self.assertEqual(self.client.post(f"{B}/dashboards", json=both).status_code, 422)
        self.assertEqual(len(self.client.get(f"{B}/dashboards").json()["dashboards"]), 1)


if __name__ == "__main__":
    unittest.main()
