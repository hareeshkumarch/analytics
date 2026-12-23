import unittest
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

from sqlalchemy import func, select

from app.adapters.persistence.orm_models import CardResultRow, DashboardCardRow, DashboardVersionRow, PinRow
from tests.support import save_answered_run
from tests.test_card_api import BY_REGION, SALES, TOTAL, B, CardApiCase, order_rows

D = f"{B}/dashboards"
DAILY = {"operation": "trend", "purpose": "Net sales by day", "table_id": "orders", "date_field": "order_date", "metric": SALES, "grain": "day"}
TWO_CHARTS = "Net sales are **{0:net_sales|0|,.0f}** {0}. By region {1}, by day {2}."


def card(pin_id: str, **places: dict[str, int]) -> dict[str, Any]:
    return {"item_id": f"item_{pin_id}", "kind": "card", "pin_id": pin_id, "layouts": places}


def one_tab(*items: dict[str, Any], tab_id: str = "tab_1", name: str = "") -> dict[str, Any]:
    return {"tab_id": tab_id, "name": name, "sections": [{"section_id": f"sec_{tab_id}", "title": "", "collapsed": False, "items": list(items)}]}


class DashboardApiCase(CardApiCase):
    def default(self) -> dict[str, Any]:
        return self.client.get(f"{D}/default").json()

    def create(self, name: str, **body: Any) -> dict[str, Any]:
        res = self.client.post(D, json={"name": name, **body})
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()

    def answer(self, amount: int = 10) -> str:
        self.snapshot_id = self.publish(order_rows(self.today, amount))["snapshot"]["snapshot_id"]
        return save_answered_run(self.app, self.snapshot_id, "How are sales?", [TOTAL, BY_REGION, DAILY], TWO_CHARTS)

    def charts(self, run_id: str) -> list[dict[str, Any]]:
        return self.client.get(f"{B}/runs/{run_id}").json()["answer"]["charts"]

    def pin_to(self, run_id: str, title: str = "Sales", **body: Any) -> Any:
        return self.client.post(f"{B}/pins", json={"title": title, "question_text": "q", "run_id": run_id, **body})

    def save(self, dashboard: dict[str, Any], *tabs: dict[str, Any], **body: Any) -> Any:
        url = f"{D}/{dashboard['dashboard_id']}/layout"
        return self.client.put(url, json={"layout_version": dashboard["layout_version"], "layout": {"tabs": list(tabs)}, **body})

    def pins_on(self, dashboard: dict[str, Any], **params: str) -> list[dict[str, Any]]:
        res = self.client.get(f"{B}/pins", params={"dashboard_id": dashboard["dashboard_id"], **params})
        self.assertEqual(res.status_code, 200, res.text)
        pins: list[dict[str, Any]] = res.json()["pins"]
        return self.pins_on(dashboard, **params) if any(pin["card_building"] for pin in pins) else pins

    def count(self, row_type: type) -> int:
        with self.app.state.repo_dashboards._sf() as db:
            return db.scalar(select(func.count()).select_from(row_type))


class TestSeveralDashboards(DashboardApiCase):
    def test_a_workspace_starts_with_one_dashboard_that_takes_the_pins(self) -> None:
        (only,) = self.client.get(D).json()["dashboards"]
        self.assertEqual((only["name"], only["is_default"], only["card_count"]), ("Dashboard", True, 0))
        pin = self.pin_to(self.answer()).json()
        self.assertEqual(pin["dashboard_id"], only["dashboard_id"])
        default = self.default()
        self.assertEqual((default["dashboard_id"], default["card_count"], default["layout"], default["layout_version"]), (only["dashboard_id"], 1, None, 1))
        self.assertEqual([p["pin_id"] for p in self.pins_on(default)], [pin["pin_id"]])

    def test_the_same_answer_can_be_on_two_dashboards_with_its_own_card_on_each(self) -> None:
        run_id, sales = self.answer(), self.create("Sales")
        first, second = self.pin_to(run_id).json(), self.pin_to(run_id, dashboard_id=sales["dashboard_id"]).json()
        self.assertNotEqual((first["pin_id"], first["card"]["card_id"]), (second["pin_id"], second["card"]["card_id"]))
        self.assertEqual(self.pin_to(run_id, dashboard_id=sales["dashboard_id"]).json()["pin_id"], second["pin_id"])
        self.assertEqual([p["pin_id"] for p in self.pins_on(sales)], [second["pin_id"]])
        self.assertEqual(len(self.client.get(f"{B}/pins").json()["pins"]), 2)
        self.assertEqual(self.pin_to(run_id, dashboard_id="dash_missing").status_code, 404)
        self.assertEqual(self.client.get(f"{B}/pins", params={"dashboard_id": "dash_missing"}).status_code, 404)

    def test_names_are_unique_and_the_default_can_be_handed_on(self) -> None:
        sales = self.create("  Sales   overview ")
        self.assertEqual(sales["name"], "Sales overview")
        self.assertEqual(self.client.post(D, json={"name": "sales OVERVIEW"}).status_code, 409)
        self.assertEqual(self.client.post(D, json={"name": "   "}).status_code, 422)
        first = self.default()
        self.assertEqual(self.client.delete(f"{D}/{first['dashboard_id']}").status_code, 409)
        url = f"{D}/{sales['dashboard_id']}"
        self.assertEqual(self.client.patch(url, json={"name": "Dashboard"}).status_code, 409)
        changed = self.client.patch(url, json={"name": "SALES overview", "description": "Weekly review", "is_default": True}).json()
        self.assertEqual((changed["name"], changed["description"], changed["is_default"]), ("SALES overview", "Weekly review", True))
        self.assertEqual([(d["name"], d["is_default"]) for d in self.client.get(D).json()["dashboards"]], [("SALES overview", True), ("Dashboard", False)])
        self.assertEqual(self.client.delete(f"{D}/{first['dashboard_id']}").status_code, 200)
        self.assertEqual(self.client.get(f"{D}/{first['dashboard_id']}").status_code, 404)

    def test_deleting_a_dashboard_deletes_its_cards_only(self) -> None:
        run_id, sales = self.answer(), self.create("Sales")
        kept = self.pin_to(run_id).json()
        gone = self.pin_to(run_id, dashboard_id=sales["dashboard_id"]).json()
        off = self.pin_to(run_id, dashboard_id=sales["dashboard_id"], part=self.charts(run_id)[0]["evidence_id"]).json()
        self.assertEqual(self.save(sales, one_tab(card(gone["pin_id"])), removed_pin_ids=[off["pin_id"]]).status_code, 200)
        self.assertEqual((self.count(PinRow), self.count(DashboardCardRow)), (3, 3))
        self.assertEqual(self.client.delete(f"{D}/{sales['dashboard_id']}").status_code, 200)
        self.assertEqual([p["pin_id"] for p in self.client.get(f"{B}/pins").json()["pins"]], [kept["pin_id"]])
        self.assertEqual((self.count(PinRow), self.count(DashboardCardRow), self.count(CardResultRow), self.count(DashboardVersionRow)), (1, 1, 1, 0))
        self.assertTrue(self.client.get(f"{B}/runs/{run_id}").json()["answer"])

    def test_a_card_can_move_to_another_dashboard(self) -> None:
        run_id, sales = self.answer(), self.create("Sales")
        pin = self.pin_to(run_id).json()
        self.save(self.default(), one_tab(card(pin["pin_id"], lg={"x": 0, "y": 0, "w": 6, "h": 4})))
        moved = self.client.patch(f"{B}/pins/{pin['pin_id']}", json={"dashboard_id": sales["dashboard_id"]}).json()
        self.assertEqual((moved["dashboard_id"], moved["card"]["card_id"]), (sales["dashboard_id"], pin["card"]["card_id"]))
        self.assertEqual(self.default()["layout"]["tabs"][0]["sections"][0]["items"], [])
        self.assertEqual(self.pins_on(self.default()), [])
        again = self.pin_to(run_id).json()
        refused = self.client.patch(f"{B}/pins/{again['pin_id']}", json={"dashboard_id": sales["dashboard_id"]})
        self.assertEqual((refused.status_code, refused.json()["detail"]), (409, "This is already on “Sales”."))
        self.assertEqual(self.client.patch(f"{B}/pins/{again['pin_id']}", json={"dashboard_id": "dash_x"}).status_code, 404)

    def test_a_copy_has_its_own_cards_and_the_same_figures(self) -> None:
        run_id, sales = self.answer(), self.create("Sales", description="For the weekly review")
        pin = self.pin_to(run_id, dashboard_id=sales["dashboard_id"]).json()
        self.client.patch(f"{B}/pins/{pin['pin_id']}", json={"schedule": "daily", "alert": {"direction": "above", "value": 3000}})
        self.save(sales, one_tab(card(pin["pin_id"], lg={"x": 3, "y": 0, "w": 6, "h": 4})))
        copy = self.create("Sales copy", copy_of=sales["dashboard_id"])
        (copied,) = self.pins_on(copy)
        (item,) = copy["layout"]["tabs"][0]["sections"][0]["items"]
        self.assertNotEqual((copied["pin_id"], copied["card"]["card_id"]), (pin["pin_id"], pin["card"]["card_id"]))
        self.assertEqual((item["pin_id"], item["layouts"]["lg"]["x"], copy["description"]), (copied["pin_id"], 3, "For the weekly review"))
        self.assertEqual((copied["schedule"], copied["alert"]["value"], copied["headline_value"]), ("daily", 3000.0, 2400.0))
        self.publish(order_rows(self.today, 20))
        self.assertEqual(self.refresh(copied).status_code, 202)
        self.assertEqual((self.pins_on(copy)[0]["headline_value"], self.pins_on(sales)[0]["headline_value"]), (4800.0, 2400.0))
        self.assertEqual(self.client.post(D, json={"name": "Other", "copy_of": "dash_missing"}).status_code, 404)

    def test_a_copy_does_not_schedule_a_second_question_to_the_ai(self) -> None:
        self.app.state.repo_runs.create_run(
            run_id="run_old", workspace_id="ws1", conversation_id="c", mode="quick", status="completed", question="Old?", snapshot_id=None
        )
        pin = self.pin_to("run_old").json()
        self.client.patch(f"{B}/pins/{pin['pin_id']}", json={"schedule": "daily", "auto_refresh": True})
        (copied,) = self.pins_on(self.create("Copy", copy_of="default"))
        self.assertEqual((copied["schedule"], copied["auto_refresh"], copied["next_run_at"]), ("off", False, None))


class TestLayouts(DashboardApiCase):
    def test_an_edit_from_a_stale_version_is_refused(self) -> None:
        pin = self.pin_to(self.answer()).json()
        opened = self.default()
        saved = self.save(opened, one_tab(card(pin["pin_id"], lg={"x": 0, "y": 0, "w": 6, "h": 4}, sm={"x": 0, "y": 0, "w": 1, "h": 5})))
        self.assertEqual((saved.status_code, saved.json()["layout_version"]), (200, 2))
        places = self.default()["layout"]["tabs"][0]["sections"][0]["items"][0]["layouts"]
        self.assertEqual(places, {"lg": {"x": 0, "y": 0, "w": 6, "h": 4}, "sm": {"x": 0, "y": 0, "w": 1, "h": 5}})
        stale = self.save(opened, one_tab(card(pin["pin_id"], lg={"x": 6, "y": 0, "w": 6, "h": 4})))
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "version_conflict"))
        self.assertEqual(stale.json()["message"], "This dashboard changed in another tab. Reload to see it.")
        self.assertEqual(self.default()["layout"]["tabs"][0]["sections"][0]["items"][0]["layouts"]["lg"]["x"], 0)

    def test_pinning_does_not_get_in_the_way_of_an_edit(self) -> None:
        run_id = self.answer()
        pin, opened = self.pin_to(run_id).json(), self.default()
        self.pin_to(run_id, part=self.charts(run_id)[0]["evidence_id"])
        self.assertEqual(self.save(opened, one_tab(card(pin["pin_id"]))).status_code, 200)

    def test_cards_that_are_not_on_the_dashboard_are_left_out(self) -> None:
        pin = self.pin_to(self.answer()).json()
        text = {"item_id": "note", "kind": "text", "text": "Reviewed on **Mondays**", "layouts": {}}
        saved = self.save(self.default(), one_tab(card(pin["pin_id"]), card("pin_elsewhere"), text)).json()
        self.assertEqual([i.get("pin_id") or i["text"] for i in saved["layout"]["tabs"][0]["sections"][0]["items"]], [pin["pin_id"], text["text"]])

    def test_layouts_that_make_no_sense_are_refused(self) -> None:
        opened = self.default()
        for tabs in (
            [],
            [one_tab(card("pin_a"), {**card("pin_a"), "item_id": "other"})],
            [one_tab(card("pin_a")), one_tab(card("pin_b"))],
            [one_tab(card("pin_a", lg={"x": 8, "y": 0, "w": 6, "h": 2}))],
            [one_tab(card("pin_a", md={"x": 0, "y": 0, "w": 7, "h": 2}))],
            [one_tab(card("pin_a", xl={"x": 0, "y": 0, "w": 7, "h": 2}))],
            [one_tab({**card("pin_a"), "kind": "text"})],
            [one_tab({"item_id": "note", "kind": "text", "layouts": {}})],
            [one_tab(tab_id="a", name="One"), one_tab(tab_id="b")],
        ):
            self.assertEqual(self.save(opened, *tabs).status_code, 422, tabs)
        self.assertEqual(self.default()["layout_version"], 1)

    def test_only_the_open_tabs_cards_are_built(self) -> None:
        run_id = self.answer()
        parts = [chart["evidence_id"] for chart in self.charts(run_id)]
        made = self.app.state.repo_dashboards.create_dashboard(
            "ws1", "Sales", pins=[{"pin_id": f"pin_{i}", "title": p, "question_text": "q", "run_id": run_id, "part": p} for i, p in enumerate(parts)]
        )
        tabs = one_tab(card("pin_0"), tab_id="now", name="Now"), one_tab(card("pin_1"), tab_id="later", name="Later")
        self.assertEqual(self.save(made, *tabs).status_code, 200)
        self.assertEqual([p["pin_id"] for p in self.pins_on(made, tab_id="now")], ["pin_0"])
        self.assertEqual(self.count(DashboardCardRow), 1)
        self.assertEqual([p["pin_id"] for p in self.pins_on(made, tab_id="later")], ["pin_1"])
        self.assertEqual(self.count(DashboardCardRow), 2)
        whole = self.pin_to(run_id, dashboard_id=made["dashboard_id"]).json()
        self.assertEqual({p["pin_id"] for p in self.pins_on(made, tab_id="now")}, {"pin_0", whole["pin_id"]})
        gone = self.client.get(f"{B}/pins", params={"dashboard_id": made["dashboard_id"], "tab_id": "old"})
        self.assertEqual((gone.status_code, gone.json()["detail"]), (404, "This tab is no longer on the dashboard"))


class TestDashboardHistory(DashboardApiCase):
    def test_an_earlier_version_comes_back_with_its_cards(self) -> None:
        run_id = self.answer()
        first, second = self.pin_to(run_id).json(), self.pin_to(run_id, part=self.charts(run_id)[0]["evidence_id"]).json()
        self.client.patch(f"{B}/pins/{second['pin_id']}", json={"schedule": "daily"})
        before = self.save(self.default(), one_tab(card(first["pin_id"]), card(second["pin_id"], lg={"x": 6, "y": 0, "w": 6, "h": 4}))).json()
        after = self.save(before, one_tab(card(first["pin_id"])), removed_pin_ids=[second["pin_id"]]).json()
        self.assertEqual((after["card_count"], [p["pin_id"] for p in self.client.get(f"{B}/pins").json()["pins"]]), (1, [first["pin_id"]]))
        self.assertEqual(self.app.state.repo_pins.due_pins(datetime.now(timezone.utc) + timedelta(days=2)), [])
        self.assertEqual(self.client.patch(f"{B}/pins/{second['pin_id']}", json={"title": "x"}).status_code, 404)

        url = f"{D}/{after['dashboard_id']}/versions"
        versions = self.client.get(url).json()["versions"]
        self.assertEqual([(v["version"], v["card_count"]) for v in versions], [(2, 2), (1, 2)])
        self.assertEqual(self.client.post(f"{url}/2/restore", json={"layout_version": 1}).status_code, 409)
        self.assertEqual(self.client.post(f"{url}/9/restore", json={"layout_version": 3}).status_code, 404)
        restored = self.client.post(f"{url}/2/restore", json={"layout_version": 3}).json()
        self.assertEqual((restored["layout"], restored["layout_version"], restored["card_count"]), (before["layout"], 4, 2))
        self.assertEqual(self.listed(second)["card"]["card_id"], second["card"]["card_id"])
        self.assertEqual(self.client.post(f"{url}/1/restore", json={"layout_version": 4}).json()["layout"], None)

    def test_a_card_pinned_again_is_not_doubled_by_a_restore(self) -> None:
        run_id = self.answer()
        pin = self.pin_to(run_id).json()
        after = self.save(self.default(), one_tab(), removed_pin_ids=[pin["pin_id"]]).json()
        again = self.pin_to(run_id).json()
        self.assertNotEqual(again["pin_id"], pin["pin_id"])
        restored = self.client.post(f"{D}/{after['dashboard_id']}/versions/1/restore", json={"layout_version": 2}).json()
        self.assertEqual(restored["card_count"], 1)

    def test_a_removed_card_is_deleted_once_no_kept_version_shows_it(self) -> None:
        pin = self.pin_to(self.answer()).json()
        with patch("app.adapters.persistence.repositories.dashboards.MAX_DASHBOARD_VERSIONS", 2):
            now = self.save(self.default(), one_tab(), removed_pin_ids=[pin["pin_id"]]).json()
            now = self.save(now, one_tab()).json()
            self.assertEqual((self.count(PinRow), self.count(DashboardVersionRow)), (1, 2))
            now = self.save(now, one_tab()).json()
        self.assertEqual((self.count(PinRow), self.count(DashboardCardRow), self.count(DashboardVersionRow)), (0, 0, 2))

    def test_deleting_a_question_takes_its_cards_out_of_the_history_too(self) -> None:
        run_id = self.answer()
        pin = self.pin_to(run_id).json()
        after = self.save(self.default(), one_tab(), removed_pin_ids=[pin["pin_id"]]).json()
        self.assertEqual(self.client.delete(f"{B}/runs/{run_id}").status_code, 200)
        restored = self.client.post(f"{D}/{after['dashboard_id']}/versions/1/restore", json={"layout_version": 2}).json()
        self.assertEqual((restored["card_count"], self.count(PinRow)), (0, 0))


class TestOnePartOfAnAnswer(DashboardApiCase):
    def test_one_chart_can_be_pinned_on_its_own(self) -> None:
        run_id = self.answer()
        by_region, by_day = self.charts(run_id)
        whole, alone = self.pin_to(run_id).json(), self.pin_to(run_id, "By day", part=by_day["evidence_id"]).json()
        self.assertNotEqual(whole["pin_id"], alone["pin_id"])
        self.assertEqual((alone["part"], alone["shown_part"], alone["headline_value"]), (by_day["evidence_id"], by_day["evidence_id"], None))
        result = alone["card"]["result"]
        self.assertEqual((result["headline"], [c["title"] for c in result["charts"]], result["charts"][0]["rows"]), (None, ["Net sales by day"], by_day["rows"]))
        self.assertEqual(whole["part"], None)
        self.assertEqual(self.pin_to(run_id, part=by_day["evidence_id"]).json()["pin_id"], alone["pin_id"])
        self.assertEqual(self.pin_to(run_id, part="ev_000000000000").status_code, 422)

        self.publish(order_rows(self.today, 20))
        runs = self.run_count()
        self.assertEqual(self.refresh(alone).status_code, 202)
        shown = self.listed(alone)["card"]["result"]
        self.assertEqual(([c["title"] for c in shown["charts"]], shown["charts"][0]["rows"][0][1]), (["Net sales by day"], by_day["rows"][0][1] * 2))
        self.assertEqual(self.run_count(), runs)
        body = {"run_id": run_id, "card_id": alone["card"]["card_id"], "format": "html"}
        exported = self.client.get(self.client.post(f"{B}/exports", json=body).json()["download_url"]).text
        self.assertIn("Net sales by day", exported)
        self.assertNotIn("Net sales by region", exported)

    def test_an_answer_without_saved_queries_still_exports_only_the_pinned_chart(self) -> None:
        run_id = self.answer()
        part = self.charts(run_id)[1]["evidence_id"]
        with patch("app.api.card_service.same_rows", return_value=False):
            alone = self.pin_to(run_id, part=part).json()
        self.assertEqual((alone["card"]["repeatable"], alone["card"]["result"], alone["headline_value"]), (False, None, None))
        body = {"run_id": run_id, "card_id": alone["card"]["card_id"], "format": "html"}
        exported = self.client.get(self.client.post(f"{B}/exports", json=body).json()["download_url"]).text
        self.assertIn("Net sales by day", exported)
        self.assertNotIn("Net sales by region", exported)

    def test_a_new_answer_shows_the_chart_most_like_the_pinned_one(self) -> None:
        run_id = self.answer()
        alone = self.pin_to(run_id, part=self.charts(run_id)[1]["evidence_id"]).json()
        moved = save_answered_run(self.app, self.snapshot_id, "How are sales?", [DAILY, TOTAL, BY_REGION], "**{1:net_sales|0|,.0f}** {1} {0} {2}")
        self.app.state.repo_pins.update_pin_state("ws1", alone["pin_id"], {"latest_run_id": moved})
        shown = self.listed(alone)
        self.assertEqual((shown["part"], shown["shown_part"]), (alone["part"], self.charts(moved)[0]["evidence_id"]))
        self.assertEqual([c["title"] for c in shown["card"]["result"]["charts"]], ["Net sales by day"])

        without = save_answered_run(self.app, self.snapshot_id, "How are sales?", [TOTAL], "**{0:net_sales|0|,.0f}** {0}")
        self.app.state.repo_pins.update_pin_state("ws1", alone["pin_id"], {"latest_run_id": without})
        shown = self.listed(alone)
        self.assertEqual((shown["shown_part"], shown["headline_value"]), (None, 2400.0))

    def test_a_single_figure_is_shown_with_its_change(self) -> None:
        self.snapshot_id = self.publish(order_rows(self.today, 10))["snapshot"]["snapshot_id"]
        week = [{"field_id": "order_date", "op": "gte", "value": (self.today - timedelta(days=6)).isoformat()}]
        orders = {"alias": "orders", "func": "count", "field_id": "*"}
        both = {**TOTAL, "metrics": [SALES, orders], "purpose": "Sales and orders in the last 7 days", "filters": week,
                "period": {"kind": "relative", "unit": "day", "count": 7}}
        leader = {**BY_REGION, "purpose": "Leading region", "order_by": [{"field_id": "net_sales", "direction": "desc"}], "limit": 1}
        run_id = save_answered_run(self.app, self.snapshot_id, "Build a sales dashboard", [both, leader], "Two cards {0} {1}")
        ids = [e["evidence_id"] for e in self.app.state.repo_evidence.list_run(run_id)]
        parts = [ids[0], f"{ids[0]}/orders", ids[1], f"{ids[0]}/missing"]
        made = self.app.state.repo_dashboards.create_dashboard(
            "ws1", "Sales", pins=[{"pin_id": f"pin_{i}", "title": p, "question_text": "q", "run_id": run_id, "part": p} for i, p in enumerate(parts)]
        )
        sales, count, region, missing = sorted(self.pins_on(made), key=lambda p: p["pin_id"])
        headline = sales["card"]["result"]["headline"]
        self.assertEqual((headline["label"], headline["text"], sales["headline_value"]), ("Net sales", "140", 140.0))
        self.assertEqual((sales["card"]["dates"]["mode"], sales["card"]["result"]["kpi"]["change"]["direction"]), ("rolling", "flat"))
        self.assertEqual((count["card"]["result"]["headline"]["label"], count["headline_value"]), ("Orders", 14.0))
        self.assertEqual(region["card"]["result"]["headline"]["detail"], "north")
        self.assertFalse(missing["card"]["repeatable"])


if __name__ == "__main__":
    unittest.main()
