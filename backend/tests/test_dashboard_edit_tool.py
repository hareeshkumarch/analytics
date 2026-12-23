import json
import unittest
from typing import Any

from fastapi.testclient import TestClient

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.api.main import create_app
from app.api.schemas import checked_document
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.tool_definitions import QUERY_TOOLS
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.dashboard_desk import EDIT_DASHBOARD_TOOL, READ_DASHBOARD_TOOL, DashboardDesk
from app.bootstrap.container import build_container
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from tests.support import played_check, save_answered_run
from tests.test_card_api import BY_REGION, TOTAL, order_rows
from tests.test_dashboards_api import DashboardApiCase

B = "/api/v1/workspaces/ws1"


class ToolCase(DashboardApiCase):
    def setUp(self) -> None:
        super().setUp()
        self.snapshot = self.publish(order_rows(self.today, 10))
        run_id = save_answered_run(self.app, self.snapshot["snapshot"]["snapshot_id"], "How are sales?", [TOTAL, BY_REGION], "**{0:net_sales|0|,.0f}** {0} {1}")
        self.total = self.pin_to(run_id, "Net sales").json()
        self.regions = self.pin_to(run_id, "Sales by region", part=self.charts(run_id)[0]["evidence_id"]).json()
        self.told: list[str] = []
        self.box = self.toolbox()

    def toolbox(self) -> AnalyticsToolbox:
        state = self.app.state
        desk = DashboardDesk("ws1", state.repo_dashboards, state.repo_pins, checked_document, self.told.append)
        snapshot = state.api_context.snapshot_record(self.snapshot["snapshot"]["snapshot_id"])
        return AnalyticsToolbox(
            engine=SnapshotQueryEngine(state.container.artifacts, SqlGlotQueryCompiler()), snapshot=snapshot, semantics=None,
            budget=ToolBudget(40, 20), definitions=QUERY_TOOLS, dashboards=desk,
        )

    def call(self, tool: str, **arguments: Any) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        out = self.box.execute(ToolCallResult("c", tool, arguments))
        return out.is_error, json.loads(out.content), out.summary


class TestTheDashboardTools(ToolCase):
    def test_the_tools_are_offered_only_with_a_desk(self) -> None:
        self.assertIn(EDIT_DASHBOARD_TOOL, self.box.definitions)
        bare = AnalyticsToolbox(engine=self.box.engine, snapshot=self.box.snapshot, semantics=None, budget=ToolBudget(4, 2))
        self.assertNotIn(READ_DASHBOARD_TOOL, bare.definitions)

    def test_the_model_reads_then_changes_one_card_and_the_rest_stays(self) -> None:
        failed, listed, _ = self.call(READ_DASHBOARD_TOOL.name)
        self.assertFalse(failed, listed)
        (only,) = listed["dashboards"]
        failed, read, _ = self.call(READ_DASHBOARD_TOOL.name, dashboard_id=only["dashboard_id"])
        self.assertEqual(read["card_questions"], {self.total["pin_id"]: "How are sales?", self.regions["pin_id"]: "How are sales?"})
        failed, edited, told = self.call(
            EDIT_DASHBOARD_TOOL.name,
            dashboard_id=only["dashboard_id"],
            version=read["version"],
            summary="Sales by region as bars",
            operations=[{"op": "replace", "path": f"/cards/{self.regions['pin_id']}/chart", "value": "bar"}],
        )
        self.assertFalse(failed, edited)
        self.assertEqual((told["change"], told["dashboard_name"], told["version"]), ("Sales by region as bars", "Dashboard", read["version"] + 1))
        self.assertEqual(self.told, ["ws1"])
        pins = {p["pin_id"]: p for p in self.pins_on(self.default())}
        self.assertEqual((pins[self.regions["pin_id"]]["chart"], pins[self.total["pin_id"]]["chart"]), ("bar", "auto"))
        self.assertEqual(pins[self.total["pin_id"]]["card"]["card_id"], self.total["card"]["card_id"])
        state = self.client.get(f"{B}/dashboards/default/document").json()
        self.assertEqual((state["undo"]["summary"], state["undo"]["source"]), ("Sales by region as bars", "assistant"))
        undone = self.client.post(f"{B}/dashboards/default/undo", json={"version": state["version"]}).json()
        self.assertEqual(undone["document"]["cards"][self.regions["pin_id"]]["chart"], "auto")

    def test_wrong_calls_come_back_as_errors_the_model_can_fix_and_change_nothing(self) -> None:
        version = self.default()["layout_version"]
        good = [{"op": "replace", "path": "/description", "value": "x"}]
        cases = {
            "version": {"version": "1", "operations": good, "summary": "s"},
            "summary": {"version": version, "operations": good, "summary": "  "},
            "op": {"version": version, "operations": [{"op": "patch", "path": "/name"}], "summary": "s"},
            "needs value": {"version": version, "operations": [{"op": "add", "path": "/x"}], "summary": "s"},
            "needs from": {"version": version, "operations": [{"op": "move", "path": "/x"}], "summary": "s"},
            "JSON pointer": {"version": version, "operations": [{"op": "remove", "path": "name"}], "summary": "s"},
            "wouldn't be valid": {"version": version, "operations": [{"op": "replace", "path": "/name", "value": ""}], "summary": "s"},
        }
        for wanted, arguments in cases.items():
            with self.subTest(wanted):
                failed, payload, _ = self.call(EDIT_DASHBOARD_TOOL.name, dashboard_id="default", **arguments)
                self.assertTrue(failed)
                self.assertIn(wanted, payload["safe_message"])
        failed, payload, _ = self.call(EDIT_DASHBOARD_TOOL.name, dashboard_id="dash_gone", version=version, operations=good, summary="s")
        self.assertEqual((failed, payload["code"]), (True, "NOT_FOUND"))
        self.assertEqual(self.client.get(f"{B}/dashboards/default/document").json()["undo"], None)
        self.assertEqual(self.told, [])

    def test_an_old_version_asks_the_model_to_read_again(self) -> None:
        version = self.default()["layout_version"]
        self.call(EDIT_DASHBOARD_TOOL.name, dashboard_id="default", version=version, operations=[{"op": "replace", "path": "/description", "value": "a"}], summary="a")
        failed, payload, _ = self.call(
            EDIT_DASHBOARD_TOOL.name, dashboard_id="default", version=version, operations=[{"op": "replace", "path": "/description", "value": "b"}], summary="b"
        )
        self.assertEqual((failed, payload["retryable"]), (True, True))


class _EditingGateway:
    provider_id = ProviderId.OPENAI

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        if check := played_check(request, model_profile):
            return check
        offered = {tool.name for tool in request.tools or ()}
        results = [json.loads(m["content"]) for m in request.messages if m.get("role") == "tool"]
        say = lambda *calls: ModelResponse(self.provider_id, model_profile.model_id, text="", tool_calls=calls)  # noqa: E731
        if not {READ_DASHBOARD_TOOL.name, EDIT_DASHBOARD_TOOL.name} <= offered:
            return ModelResponse(self.provider_id, model_profile.model_id, text="I can't change dashboards here.")
        if not results:
            return say(ToolCallResult("r1", READ_DASHBOARD_TOOL.name, {}))
        last = results[-1]
        if "dashboards" in last:
            return say(ToolCallResult("r2", READ_DASHBOARD_TOOL.name, {"dashboard_id": last["dashboards"][0]["dashboard_id"]}))
        if "card_questions" in last:
            regions = next(pin_id for pin_id, look in last["document"]["cards"].items() if "region" in look["title"])
            operations = [{"op": "replace", "path": f"/cards/{regions}/chart", "value": "line"}]
            arguments = {"dashboard_id": last["dashboard_id"], "version": last["version"], "operations": operations, "summary": "Region chart as a line"}
            return say(ToolCallResult("e1", EDIT_DASHBOARD_TOOL.name, arguments))
        return ModelResponse(self.provider_id, model_profile.model_id, text="I drew the sales by region card as a line. You can undo it.")


class TestEditingFromChat(DashboardApiCase):
    def setUp(self) -> None:
        super().setUp()
        self.container = build_container(artifact_root=self._td.name)
        self.container.providers.register(_EditingGateway())
        self.container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
        self.app = create_app(self.container)
        self.client = TestClient(self.app)

    def test_make_that_a_line_changes_that_card_through_a_run(self) -> None:
        snapshot = self.publish(order_rows(self.today, 10))["snapshot"]["snapshot_id"]
        run_id = save_answered_run(self.app, snapshot, "How are sales?", [TOTAL, BY_REGION], "**{0:net_sales|0|,.0f}** {0} {1}")
        regions = self.pin_to(run_id, "Sales by region", part=self.charts(run_id)[0]["evidence_id"]).json()
        total = self.pin_to(run_id, "Net sales").json()
        run = self.client.post(f"{B}/runs", json={"question": "Make the region chart a line", "snapshot_id": snapshot, "execute_inline": True}).json()
        events = [json.loads(line[5:]) for line in self.client.get(f"{B}/runs/{run['run_id']}/events").text.splitlines() if line.startswith("data:")]
        edited = next(e["payload"] for e in events if e["type"] == "tool.result" and e["payload"].get("tool") == EDIT_DASHBOARD_TOOL.name)
        self.assertEqual((edited["change"], edited["dashboard_name"]), ("Region chart as a line", "Dashboard"))
        looks = {p["pin_id"]: p["chart"] for p in self.pins_on(self.default())}
        self.assertEqual((looks[regions["pin_id"]], looks[total["pin_id"]]), ("line", "auto"))


if __name__ == "__main__":
    unittest.main()
