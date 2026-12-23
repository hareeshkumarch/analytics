from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Literal, NotRequired, TypedDict

Breakpoint = Literal["lg", "md", "sm"]
ChartStyle = Literal["auto", "bar", "line", "area"]
EditSource = Literal["person", "assistant", "layout", "restore"]

GRID_COLUMNS: dict[Breakpoint, int] = {"lg": 12, "md": 6, "sm": 1}
DEFAULT_DASHBOARD = "default"
MAX_DASHBOARDS = 50


class Place(TypedDict):
    x: int
    y: int
    w: int
    h: int


class LayoutItem(TypedDict):
    item_id: str
    kind: Literal["card", "text"]
    pin_id: NotRequired[str]
    text: NotRequired[str]
    layouts: dict[Breakpoint, Place]


class LayoutSection(TypedDict):
    section_id: str
    title: str
    collapsed: bool
    items: list[LayoutItem]


class LayoutTab(TypedDict):
    tab_id: str
    name: str
    sections: list[LayoutSection]


class Layout(TypedDict):
    tabs: list[LayoutTab]


class CardLook(TypedDict):
    title: str
    chart: ChartStyle


class DashboardDocument(TypedDict):
    name: str
    description: str
    layout: Layout | None
    cards: dict[str, CardLook]


def placed_pins(layout: Layout | None) -> list[str]:
    return [pin_id for tab in (layout or {"tabs": []})["tabs"] for pin_id in pins_of(tab)]


def pins_of(tab: LayoutTab) -> Iterator[str]:
    return (item["pin_id"] for section in tab["sections"] for item in section["items"] if "pin_id" in item)


def keep_cards(layout: Layout, pin_ids: Collection[str]) -> Layout:
    def kept(section: LayoutSection) -> LayoutSection:
        return {**section, "items": [i for i in section["items"] if "pin_id" not in i or i["pin_id"] in pin_ids]}

    return {"tabs": [{**tab, "sections": [kept(section) for section in tab["sections"]]} for tab in layout["tabs"]]}


def rename_pins(layout: Layout, new_ids: Mapping[str, str]) -> Layout:
    def renamed(item: LayoutItem) -> LayoutItem:
        return {**item, "pin_id": new_ids[item["pin_id"]]} if "pin_id" in item else item

    def section_of(section: LayoutSection) -> LayoutSection:
        return {**section, "items": [renamed(item) for item in section["items"]]}

    return {"tabs": [{**tab, "sections": [section_of(section) for section in tab["sections"]]} for tab in layout["tabs"]]}


def pins_on_tab(layout: Layout | None, tab_id: str, pin_ids: Sequence[str]) -> list[str] | None:
    """The cards a tab shows, or None for an unknown tab. Cards not placed anywhere yet are on the first one."""
    tabs = layout["tabs"] if layout else []
    placed = {pin_id: tab["tab_id"] for tab in tabs for pin_id in pins_of(tab)}
    if tab_id not in [tab["tab_id"] for tab in tabs]:
        return None
    return [pin_id for pin_id in pin_ids if placed.get(pin_id, tabs[0]["tab_id"]) == tab_id]
