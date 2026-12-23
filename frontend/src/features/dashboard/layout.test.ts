import { describe, expect, it } from "vitest";
import {
  addItem,
  addSection,
  addTab,
  arrange,
  arrangedAt,
  breakpointFor,
  carry,
  editItemText,
  editSection,
  forgetPlaces,
  inGridRows,
  itemsOf,
  layoutOf,
  moveItem,
  pinIdsOf,
  putPlaces,
  removeItem,
  removeSection,
  readingOrder,
  removeTab,
  sectionsOf,
  shiftSection,
  shiftTab,
  smallestFor,
  whereabouts,
  type CardKind,
  type Item,
  type Layout,
} from "@/features/dashboard/layout";
import type { LayoutOut } from "@/lib/api/types";
import type { Place, Placed } from "@/features/dashboard/grid";

const item = (id: string, layouts: Item["layouts"] = {}): Item => ({ item_id: id, kind: "card", pin_id: id, layouts });
const place = (x: number, y: number, w: number, h: number): Place => ({ x, y, w, h });
const at = (places: Placed[]) => Object.fromEntries(places.map((p) => [p.id, [p.x, p.y, p.w, p.h]]));
const kinds = (byId: Record<string, CardKind>) => (i: Item) => byId[i.item_id] ?? "figure";

const saved: LayoutOut = {
  tabs: [
    {
      tab_id: "t1",
      name: "Sales",
      sections: [
        { section_id: "s1", title: "Now", collapsed: false, items: [{ item_id: "i1", kind: "card", pin_id: "p1", text: null, layouts: { lg: place(0, 0, 6, 4), md: null, sm: null } }] },
        { section_id: "s2", title: "Older", collapsed: true, items: [] },
      ],
    },
    { tab_id: "t2", name: "Costs", sections: [{ section_id: "s3", title: "", collapsed: false, items: [{ item_id: "i2", kind: "text", pin_id: null, text: "Read me", layouts: {} }] }] },
  ],
};

describe("layoutOf", () => {
  it("puts everything on one tab before anything is arranged", () => {
    const layout = layoutOf(null, ["p2", "p1"]);
    expect(layout.tabs).toHaveLength(1);
    expect(pinIdsOf(layout)).toEqual(["p2", "p1"]);
  });

  it("keeps the saved arrangement and adds newer cards to the first tab's last open section", () => {
    const layout = layoutOf(saved, ["p9", "p1"]);
    expect(sectionsOf(layout).map((s) => s.items.map((i) => i.item_id))).toEqual([["i1", "p9"], [], ["i2"]]);
    expect(itemsOf(layout)[0].layouts).toEqual({ lg: place(0, 0, 6, 4) });
    expect(itemsOf(layout)[2]).toEqual({ item_id: "i2", kind: "text", text: "Read me", layouts: {} });
  });
});

describe("arrange", () => {
  const cards = ["n1", "n2", "c1", "c2", "c3", "set"].map((id) => item(id));
  const kindOf = kinds({ c1: "chart", c2: "table", c3: "chart", set: "set" });

  it("lines up a dashboard nobody has arranged: figures, then charts two by two, then sets", () => {
    const { places, auto } = arrange([cards[5], cards[2], cards[0], cards[3], cards[1], cards[4]], "lg", kindOf);
    expect(auto).toBe(true);
    expect(at(places)).toEqual({ n1: [0, 0, 6, 1], n2: [6, 0, 6, 1], c1: [0, 1, 6, 1], c2: [6, 1, 6, 1], c3: [0, 2, 12, 1], set: [0, 3, 12, 1] });
  });

  it("uses one more figure per row where there is room", () => {
    const figures = ["a", "b", "c", "d"].map((id) => item(id));
    expect(arrange(figures, "lg", kindOf, 1000).places.map((p) => p.w)).toEqual([6, 6, 6, 6]);
    expect(arrange(figures, "lg", kindOf, 1300).places.map((p) => p.w)).toEqual([3, 3, 3, 3]);
  });

  it("keeps a saved arrangement and lines new cards up below it", () => {
    const { places, auto } = arrange([item("n1", { lg: place(8, 2, 4, 3) }), item("n2"), item("c1")], "lg", kindOf);
    expect(auto).toBe(false);
    expect(at(places)).toEqual({ n1: [8, 0, 4, 3], n2: [0, 3, 12, 3], c1: [0, 6, 12, 4] });
  });

  it("reads a desktop arrangement in order on smaller screens", () => {
    const arranged = [
      item("c1", { lg: place(0, 3, 8, 5) }),
      item("n2", { lg: place(6, 0, 6, 3) }),
      item("n1", { lg: place(0, 0, 6, 3) }),
      item("c2", { lg: place(8, 3, 4, 5) }),
      item("new"),
    ];
    const phone = arrange(arranged, "sm", kinds({ c1: "chart", c2: "chart" }));
    expect(phone.auto).toBe(true);
    expect([...phone.places].sort((a, b) => a.y - b.y).map((p) => p.id)).toEqual(["n1", "n2", "c1", "c2", "new"]);
    expect(at(arrange(arranged, "md", kinds({ c1: "chart", c2: "chart" })).places)).toEqual({
      n1: [0, 0, 3, 1],
      n2: [3, 0, 3, 1],
      c1: [0, 1, 6, 1],
      c2: [0, 2, 3, 1],
      new: [3, 2, 3, 1],
    });
  });

  it("turns an automatic arrangement into whole rows, and never cuts a card short", () => {
    const figures = [item("a"), item("b"), item("c")];
    const rows: Record<string, number> = { a: 3, b: 4, c: 3 };
    expect(at(inGridRows(arrange(figures, "lg", kindOf), (id) => rows[id]))).toEqual({ a: [0, 0, 4, 4], b: [4, 0, 4, 4], c: [8, 0, 4, 4] });
    const tight = arrange([item("a", { lg: place(0, 0, 6, 2) }), item("b", { lg: place(0, 2, 6, 5) })], "lg", kindOf);
    expect(at(inGridRows(tight, (id) => rows[id]))).toEqual({ a: [0, 0, 6, 3], b: [0, 3, 6, 5] });
  });
});

describe("carry", () => {
  const places = new Map<string, Placed[]>([
    ["s1", [{ id: "a", x: 0, y: 0, w: 6, h: 3 }, { id: "b", x: 0, y: 3, w: 6, h: 2 }]],
    ["s2", [{ id: "c", x: 0, y: 0, w: 12, h: 4 }]],
    ["s3", []],
  ]);

  it("closes the gap in one section and makes room in the other", () => {
    const over = carry(places, "a", "s1", "s2", { x: 3, y: 0.2 }, 12);
    expect(at(over.get("s1")!)).toEqual({ b: [0, 0, 6, 2] });
    expect(at(over.get("s2")!)).toEqual({ a: [3, 0, 6, 3], c: [0, 3, 12, 4] });
    expect(at(carry(places, "a", "s1", "s2", { x: 0, y: 5 }, 12).get("s2")!)).toEqual({ c: [0, 0, 12, 4], a: [0, 4, 6, 3] });
    expect(at(carry(places, "a", "s1", "s3", { x: 9, y: 3 }, 12).get("s3")!)).toEqual({ a: [6, 0, 6, 3] });
  });

  it("is an ordinary move inside its own section, and nothing for a card it doesn't have", () => {
    expect(at(carry(places, "a", "s1", "s1", { x: 0, y: 2.5 }, 12).get("s1")!)).toEqual({ b: [0, 0, 6, 2], a: [0, 2, 6, 3] });
    expect(carry(places, "z", "s1", "s2", { x: 0, y: 0 }, 12)).toBe(places);
  });
});

describe("readingOrder", () => {
  it("lists the cards of every section from top left to bottom right, without its text", () => {
    const sections = [
      { section_id: "s1", title: "", collapsed: false, items: [item("b", { lg: place(6, 0, 6, 2) }), item("a", { lg: place(0, 0, 6, 2) })] },
      { section_id: "s2", title: "", collapsed: false, items: [{ item_id: "note", kind: "text" as const, text: "Hi", layouts: {} }, item("c")] },
    ];
    expect(readingOrder(sections, "lg", kinds({}))).toEqual(["a", "b", "c"]);
  });
});

describe("edits", () => {
  const base: Layout = layoutOf(saved, ["p1"]);

  it("keeps chosen heights and leaves the others as they were stored", () => {
    const layout = putPlaces(layoutOf(saved, ["p1", "p2"]), "s1", "lg", [
      { id: "i1", x: 6, y: 0, w: 6, h: 9 },
      { id: "p2", x: 0, y: 0, w: 6, h: 3 },
    ]);
    expect(itemsOf(layout)[0].layouts.lg).toEqual(place(6, 0, 6, 4));
    expect(itemsOf(layout)[1].layouts.lg).toEqual(place(0, 0, 6, 3));
    const chosen = putPlaces(layout, "s1", "lg", [{ id: "i1", x: 6, y: 0, w: 6, h: 9 }], (id) => id === "i1");
    expect(itemsOf(chosen)[0].layouts.lg).toEqual(place(6, 0, 6, 9));
  });

  it("moves a card to another section and forgets where it stood", () => {
    const moved = moveItem(base, "i1", "s3");
    expect(sectionsOf(moved).map((s) => s.items.map((i) => i.item_id))).toEqual([[], [], ["i2", "i1"]]);
    expect(itemsOf(moved)[1].layouts).toEqual({});
    expect(moveItem(base, "i1", "s1")).toBe(base);
    expect(moveItem(base, "nothing", "s2")).toBe(base);
    expect(itemsOf(removeItem(base, "i1")).map((i) => i.item_id)).toEqual(["i2"]);
  });

  it("adds, renames, moves and removes sections without losing cards", () => {
    const more = editSection(addSection(base, "t1", "s9"), "s9", { title: "New" });
    expect(more.tabs[0].sections.map((s) => s.section_id)).toEqual(["s1", "s2", "s9"]);
    const shifted = shiftSection(more, "s9", -1);
    expect(shifted.tabs[0].sections.map((s) => s.title)).toEqual(["Now", "New", "Older"]);
    expect(shiftSection(shifted, "s1", -1)).toEqual(shifted);
    const removed = removeSection(shifted, "s1");
    expect(removed.tabs[0].sections.map((s) => [s.section_id, s.items.length])).toEqual([["s9", 1], ["s2", 0]]);
    expect(removeSection(base, "s3")).toEqual(base);
  });

  it("names the first tab when a second one is added, and keeps the cards of a removed tab", () => {
    const one = layoutOf(null, ["p1"]);
    const two = addTab(one, "t9", "s9", "Costs", "Overview");
    expect(two.tabs.map((t) => t.name)).toEqual(["Overview", "Costs"]);
    expect(shiftTab(two, "t9", -1).tabs.map((t) => t.name)).toEqual(["Costs", "Overview"]);
    expect(removeTab(base, "t2").tabs[0].sections.map((s) => s.section_id)).toEqual(["s1", "s2", "s3"]);
    expect(removeTab(base, "t1").tabs[0].sections.map((s) => s.section_id)).toEqual(["s1", "s2", "s3"]);
    expect(removeTab(one, "tab_1")).toBe(one);
  });

  it("adds and rewrites text cards", () => {
    const layout = editItemText(addItem(base, "s2", { item_id: "note", kind: "text", text: "Draft", layouts: {} }), "note", "Final");
    expect(itemsOf(layout).find((i) => i.item_id === "note")?.text).toBe("Final");
  });

  it("goes back to following the desktop arrangement on a phone", () => {
    const phone = putPlaces(base, "s1", "sm", [{ id: "i1", x: 0, y: 0, w: 1, h: 4 }]);
    expect(arrangedAt(phone.tabs[0], "sm")).toBe(true);
    const back = forgetPlaces(phone, "t1", "sm");
    expect(arrangedAt(back.tabs[0], "sm")).toBe(false);
    expect(arrangedAt(back.tabs[0], "lg")).toBe(true);
  });
});

describe("sizes and words", () => {
  it("picks a breakpoint and the smallest size a card may have there", () => {
    expect([1200, 700, 360].map(breakpointFor)).toEqual(["lg", "md", "sm"]);
    expect(smallestFor("figure", "lg")).toEqual({ w: 2, h: 2 });
    expect(smallestFor("table", "md")).toEqual({ w: 4, h: 4 });
    expect(smallestFor("chart", "sm")).toEqual({ w: 1, h: 3 });
  });

  it("says where a card is", () => {
    const places = [
      { id: "a", x: 0, y: 0, w: 1, h: 3 },
      { id: "b", x: 0, y: 3, w: 1, h: 3 },
    ];
    expect(whereabouts([{ id: "a", x: 4, y: 1, w: 4, h: 3 }], "a", "lg")).toBe("row 2, column 5");
    expect(whereabouts(places, "b", "sm")).toBe("place 2 of 2");
  });
});
