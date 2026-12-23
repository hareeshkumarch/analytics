import unittest
from typing import Any
from unittest.mock import patch

from app.adapters.persistence.repositories import dashboards as dashboard_repository
from app.adapters.persistence.orm_models import DashboardEditRow, DashboardVersionRow
from tests.test_card_api import B
from tests.test_dashboards_api import DashboardApiCase, card, one_tab

D = f"{B}/dashboards"


class DocumentCase(DashboardApiCase):
    def setUp(self) -> None:
        super().setUp()
        run_id = self.answer()
        self.whole = self.pin_to(run_id, "Sales").json()
        self.chart = self.pin_to(run_id, "By region", part=self.charts(run_id)[0]["evidence_id"]).json()
        self.dashboard = self.default()

    def state(self) -> dict[str, Any]:
        res = self.client.get(f"{D}/{self.dashboard['dashboard_id']}/document")
        self.assertEqual(res.status_code, 200, res.text)
        return dict(res.json())

    def edit(self, *operations: dict[str, Any], version: int | None = None, summary: str = "", status: int = 200) -> dict[str, Any]:
        body = {"version": version or self.state()["version"], "operations": list(operations), "summary": summary}
        res = self.client.patch(f"{D}/{self.dashboard['dashboard_id']}/document", json=body)
        self.assertEqual(res.status_code, status, res.text)
        return dict(res.json())

    def step(self, way: str, status: int = 200) -> dict[str, Any]:
        res = self.client.post(f"{D}/{self.dashboard['dashboard_id']}/{way}", json={"version": self.state()["version"]})
        self.assertEqual(res.status_code, status, res.text)
        return dict(res.json())

    def listed_pin(self, pin: dict[str, Any]) -> dict[str, Any] | None:
        return next((p for p in self.pins_on(self.dashboard) if p["pin_id"] == pin["pin_id"]), None)


class TestTheDocument(DocumentCase):
    def test_the_document_names_each_card_with_its_title_and_look(self) -> None:
        state = self.state()
        self.assertEqual((state["version"], state["undo"], state["redo"]), (self.dashboard["layout_version"], None, None))
        self.assertEqual(
            state["document"],
            {
                "name": "Dashboard",
                "description": "",
                "layout": None,
                "cards": {self.whole["pin_id"]: {"title": "Sales", "chart": "auto"}, self.chart["pin_id"]: {"title": "By region", "chart": "auto"}},
            },
        )

    def test_one_card_changes_and_everything_else_stays_as_it_was(self) -> None:
        self.save(self.dashboard, one_tab(card(self.whole["pin_id"], lg={"x": 0, "y": 0, "w": 6, "h": 4}), card(self.chart["pin_id"])))
        before = self.state()
        versions = self.count(DashboardVersionRow)
        after = self.edit({"op": "replace", "path": f"/cards/{self.chart['pin_id']}/chart", "value": "bar"}, summary="Show By region as bars")
        self.assertEqual(after["version"], before["version"] + 1)
        self.assertEqual(after["document"]["layout"], before["document"]["layout"])
        self.assertEqual(after["document"]["cards"][self.whole["pin_id"]], before["document"]["cards"][self.whole["pin_id"]])
        self.assertEqual(after["undo"]["summary"], "Show By region as bars")
        self.assertEqual(self.count(DashboardVersionRow), versions)
        chart, whole = self.listed_pin(self.chart), self.listed_pin(self.whole)
        self.assertEqual((chart["chart"], chart["card"]["card_id"]), ("bar", self.chart["card"]["card_id"]))
        self.assertEqual((whole["chart"], whole["title"]), ("auto", "Sales"))

    def test_a_patch_can_rename_rearrange_and_take_off_in_one_go(self) -> None:
        self.save(self.dashboard, one_tab(card(self.whole["pin_id"]), card(self.chart["pin_id"])))
        items = "/layout/tabs/0/sections/0/items"
        after = self.edit(
            {"op": "replace", "path": "/name", "value": "  Weekly   sales "},
            {"op": "move", "from": f"{items}/1", "path": f"{items}/0"},
            {"op": "remove", "path": f"{items}/1"},
            {"op": "remove", "path": f"/cards/{self.whole['pin_id']}"},
        )
        self.assertEqual(after["document"]["name"], "Weekly sales")
        self.assertEqual([i["item_id"] for i in after["document"]["layout"]["tabs"][0]["sections"][0]["items"]], [f"item_{self.chart['pin_id']}"])
        self.assertIsNone(self.listed_pin(self.whole))
        self.assertEqual(self.default()["name"], "Weekly sales")

    def test_changes_that_would_leave_a_broken_dashboard_are_refused_whole(self) -> None:
        chart = f"/cards/{self.chart['pin_id']}"
        cases = {
            "blank title": [{"op": "replace", "path": f"{chart}/title", "value": "   "}],
            "unknown look": [{"op": "replace", "path": f"{chart}/chart", "value": "pie"}],
            "card never here": [{"op": "add", "path": "/cards/pin_other", "value": {"title": "X", "chart": "auto"}}],
            "placed but not a card": [
                {"op": "add", "path": "/layout", "value": {"tabs": [{"tab_id": "t", "name": "", "sections": [{"section_id": "s", "items": [card("pin_other")]}]}]}}
            ],
            "missing path": [{"op": "replace", "path": "/cards/pin_other/title", "value": "X"}],
            "extra field": [{"op": "add", "path": "/owner", "value": "me"}],
        }
        for name, operations in cases.items():
            with self.subTest(name):
                self.edit({"op": "replace", "path": "/description", "value": "changed"}, *operations, status=422)
        self.assertEqual(self.state()["document"]["description"], "")
        self.create("Taken")
        self.edit({"op": "replace", "path": "/name", "value": "TAKEN"}, status=422)

    def test_a_patch_against_an_older_version_is_refused(self) -> None:
        old = self.state()["version"]
        self.edit({"op": "replace", "path": "/description", "value": "one"})
        refused = self.edit({"op": "replace", "path": "/description", "value": "two"}, version=old, status=409)
        self.assertEqual(refused["code"], "version_conflict")

    def test_a_change_that_changes_nothing_keeps_the_version_and_the_history(self) -> None:
        before = self.state()
        after = self.edit({"op": "replace", "path": f"/cards/{self.chart['pin_id']}/title", "value": " By  region "})
        self.assertEqual((after["version"], after["undo"]), (before["version"], None))


class TestUndoAndRedo(DocumentCase):
    def test_undo_and_redo_walk_back_and_forth_through_the_edits(self) -> None:
        chart = f"/cards/{self.chart['pin_id']}"
        self.edit({"op": "replace", "path": f"{chart}/chart", "value": "line"}, summary="Line")
        self.edit({"op": "replace", "path": f"{chart}/title", "value": "Regions"}, summary="Rename")
        undone = self.step("undo")
        self.assertEqual(undone["document"]["cards"][self.chart["pin_id"]], {"title": "By region", "chart": "line"})
        self.assertEqual((undone["undo"]["summary"], undone["redo"]["summary"]), ("Line", "Rename"))
        self.step("undo")
        self.assertEqual(self.step("undo", status=409)["code"], "version_conflict")
        redone = self.step("redo")
        self.assertEqual(redone["document"]["cards"][self.chart["pin_id"]], {"title": "By region", "chart": "line"})
        self.assertEqual(self.listed_pin(self.chart)["chart"], "line")
        self.edit({"op": "replace", "path": "/description", "value": "New branch"})
        self.assertIsNone(self.state()["redo"])
        self.assertEqual(self.step("redo", status=409)["code"], "version_conflict")

    def test_a_card_taken_off_comes_back_with_its_own_card_and_history(self) -> None:
        self.edit({"op": "remove", "path": f"/cards/{self.whole['pin_id']}"}, summary="Take off Sales")
        self.assertIsNone(self.listed_pin(self.whole))
        self.step("undo")
        back = self.listed_pin(self.whole)
        self.assertEqual((back["card"]["card_id"], back["title"]), (self.whole["card"]["card_id"], "Sales"))
        self.step("redo")
        self.assertIsNone(self.listed_pin(self.whole))

    def test_saving_an_arrangement_and_restoring_a_version_can_be_undone(self) -> None:
        self.save(self.dashboard, one_tab(card(self.whole["pin_id"]), card(self.chart["pin_id"])))
        arranged = self.state()
        self.assertEqual(arranged["undo"]["source"], "layout")
        self.save(self.default(), one_tab(card(self.chart["pin_id"])), removed_pin_ids=[self.whole["pin_id"]])
        self.assertIsNone(self.listed_pin(self.whole))
        undone = self.step("undo")
        self.assertEqual(undone["document"], arranged["document"])
        self.assertIsNotNone(self.listed_pin(self.whole))
        self.step("undo")
        self.assertIsNone(self.state()["document"]["layout"])
        versions = self.client.get(f"{D}/{self.dashboard['dashboard_id']}/versions").json()["versions"]
        restored = self.client.post(f"{D}/{self.dashboard['dashboard_id']}/versions/{versions[0]['version']}/restore", json={"layout_version": self.state()["version"]})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(self.state()["undo"]["source"], "restore")

    def test_undo_refuses_when_the_same_place_changed_another_way_since(self) -> None:
        self.edit({"op": "replace", "path": f"/cards/{self.chart['pin_id']}/title", "value": "Regions"}, summary="Rename")
        self.client.patch(f"{B}/pins/{self.chart['pin_id']}", json={"title": "Areas"})
        refused = self.step("undo", status=409)
        self.assertIn("“Rename” can't be undone", refused["message"])
        self.assertEqual(self.listed_pin(self.chart)["title"], "Areas")

    def test_the_history_keeps_the_newest_edits(self) -> None:
        with patch.object(dashboard_repository, "MAX_DASHBOARD_EDITS", 3):
            for n in range(5):
                self.edit({"op": "replace", "path": "/description", "value": f"v{n}"}, summary=f"Edit {n}")
        self.assertEqual(self.count(DashboardEditRow), 3)
        for wanted in ("v3", "v2", "v1"):
            self.assertEqual(self.step("undo")["document"]["description"], wanted)
        self.step("undo", status=409)

    def test_deleting_a_dashboard_deletes_its_history(self) -> None:
        sales = self.create("Sales")
        url = f"{D}/{sales['dashboard_id']}"
        self.client.patch(f"{url}/document", json={"version": sales["layout_version"], "operations": [{"op": "replace", "path": "/description", "value": "x"}]})
        self.assertEqual(self.count(DashboardEditRow), 1)
        self.assertEqual(self.client.delete(url).status_code, 200)
        self.assertEqual(self.count(DashboardEditRow), 0)
        self.assertEqual(self.client.get(f"{url}/document").status_code, 404)


if __name__ == "__main__":
    unittest.main()
