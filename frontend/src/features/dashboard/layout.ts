import type { LayoutOut } from "@/lib/api/types";
import { byPosition, endOf, evenRows, fillRows, move, settle, withHeights, type Place, type Placed, type Size } from "@/features/dashboard/grid";

export type Breakpoint = "lg" | "md" | "sm";
export type CardKind = "text" | "figure" | "chart" | "table" | "set";

export interface Item {
  item_id: string;
  kind: "card" | "text";
  pin_id?: string;
  text?: string;
  layouts: Partial<Record<Breakpoint, Place>>;
}

export interface Section {
  section_id: string;
  title: string;
  collapsed: boolean;
  items: Item[];
}

export interface Tab {
  tab_id: string;
  name: string;
  sections: Section[];
}

export interface Layout {
  tabs: Tab[];
}

export interface Arrangement {
  places: Placed[];
  auto: boolean;
}

export const BREAKPOINTS: Breakpoint[] = ["lg", "md", "sm"];
export const COLUMNS: Record<Breakpoint, number> = { lg: 12, md: 6, sm: 1 };
const ROOMY_PX = 1180;

const SMALLEST: Record<CardKind, Size> = {
  text: { w: 2, h: 1 },
  figure: { w: 2, h: 2 },
  chart: { w: 4, h: 3 },
  table: { w: 6, h: 4 },
  set: { w: 6, h: 4 },
};
const USUAL_ROWS: Record<CardKind, number> = { text: 2, figure: 3, chart: 4, table: 4, set: 5 };
const USUAL_WIDTH: Record<CardKind, number> = { text: 12, figure: 4, chart: 6, table: 6, set: 12 };
const PER_ROW: Record<Breakpoint, { figure: number; chart: number }> = {
  lg: { figure: 3, chart: 2 },
  md: { figure: 2, chart: 1 },
  sm: { figure: 1, chart: 1 },
};

export const breakpointFor = (width: number): Breakpoint => (width >= 900 ? "lg" : width >= 560 ? "md" : "sm");

export function smallestFor(kind: CardKind, breakpoint: Breakpoint): Size {
  const { w, h } = SMALLEST[kind];
  return { w: { lg: w, md: w / 2 + 1, sm: 1 }[breakpoint], h };
}

export const sectionsOf = (layout: Layout): Section[] => layout.tabs.flatMap((tab) => tab.sections);
export const itemsOf = (layout: Layout): Item[] => sectionsOf(layout).flatMap((section) => section.items);
export const pinIdsOf = (layout: Layout): string[] => itemsOf(layout).flatMap((item) => item.pin_id ?? []);
const isPlaced = (items: Item[], breakpoint: Breakpoint) => items.some((item) => item.layouts[breakpoint]);

function fromSaved(saved: LayoutOut): Layout {
  return {
    tabs: saved.tabs.map((tab) => ({
      tab_id: tab.tab_id,
      name: tab.name,
      sections: tab.sections.map((section) => ({
        section_id: section.section_id,
        title: section.title,
        collapsed: section.collapsed,
        items: section.items.map((item) => ({
          item_id: item.item_id,
          kind: item.kind,
          ...(item.pin_id ? { pin_id: item.pin_id } : {}),
          ...(item.text ? { text: item.text } : {}),
          layouts: Object.fromEntries(BREAKPOINTS.flatMap((at) => (item.layouts[at] ? [[at, { ...item.layouts[at] }]] : []))),
        })),
      })),
    })),
  };
}

const NOTHING_ARRANGED: Layout = {
  tabs: [{ tab_id: "tab_1", name: "", sections: [{ section_id: "section_1", title: "", collapsed: false, items: [] }] }],
};

export const layoutOf = (saved: LayoutOut | null, pinIds: string[]): Layout => withCards(saved ? fromSaved(saved) : NOTHING_ARRANGED, pinIds);

export function withCards(layout: Layout, pinIds: string[]): Layout {
  const known = new Set(pinIdsOf(layout));
  const added = pinIds.filter((id) => !known.has(id)).map((id): Item => ({ item_id: id, kind: "card", pin_id: id, layouts: {} }));
  if (added.length === 0) return layout;
  const { sections } = layout.tabs[0];
  const last = [...sections].reverse().find((section) => !section.collapsed) ?? sections[sections.length - 1];
  return changeSection(layout, last.section_id, (section) => ({ ...section, items: [...section.items, ...added] }));
}

function automatic(items: Item[], breakpoint: Breakpoint, kindOf: (item: Item) => CardKind, roomy: boolean): Placed[] {
  const columns = COLUMNS[breakpoint];
  const { figure, chart } = PER_ROW[breakpoint];
  const groups: [CardKind[], number][] = [
    [["text"], 1],
    [["figure"], breakpoint === "lg" && roomy ? 4 : figure],
    [["chart", "table"], chart],
    [["set"], 1],
  ];
  const cards = groups.flatMap(([kinds, perRow]) => {
    const group = items.filter((item) => kinds.includes(kindOf(item)));
    const widths = evenRows(group.length, perRow).flatMap((count) => Array<number>(count).fill(columns / count));
    return group.map((item, i) => ({ id: item.item_id, w: widths[i] }));
  });
  return fillRows(cards, columns);
}

function widthAt(breakpoint: Breakpoint, kind: CardKind, share: number): number {
  if (breakpoint !== "md") return breakpoint === "sm" ? 1 : USUAL_WIDTH[kind];
  const half = kind === "chart" ? share <= 1 / 3 : kind !== "table" && kind !== "set" && share <= 1 / 2;
  return half ? 3 : 6;
}

/** Where a section's cards go at a screen size: as arranged there, else in the reading order of another size, else by what they show. */
export function arrange(items: Item[], breakpoint: Breakpoint, kindOf: (item: Item) => CardKind, containerWidth = 0): Arrangement {
  const kinds = new Map(items.map((item) => [item.item_id, kindOf(item)]));
  const roomy = containerWidth >= ROOMY_PX;
  const placesAt = (at: Breakpoint) => items.flatMap((item) => (item.layouts[at] ? [{ id: item.item_id, ...item.layouts[at] }] : []));
  if (isPlaced(items, breakpoint)) {
    const settled = settle(placesAt(breakpoint));
    const others = automatic(items.filter((item) => !item.layouts[breakpoint]), breakpoint, kindOf, roomy);
    return { auto: false, places: [...settled, ...withHeights(others, (id) => USUAL_ROWS[kinds.get(id)!], endOf(settled))] };
  }
  const source = BREAKPOINTS.find((at) => isPlaced(items, at));
  if (!source) return { auto: true, places: automatic(items, breakpoint, kindOf, roomy) };
  const inOrder = [
    ...settle(placesAt(source)).map(({ id, w }) => ({ id, share: w / COLUMNS[source] })),
    ...items.filter((item) => !item.layouts[source]).map((item) => ({ id: item.item_id, share: USUAL_WIDTH[kindOf(item)] / COLUMNS.lg })),
  ];
  return { auto: true, places: fillRows(inOrder.map(({ id, share }) => ({ id, w: widthAt(breakpoint, kinds.get(id)!, share) })), COLUMNS[breakpoint]) };
}

export function inGridRows({ places, auto }: Arrangement, rowsNeeded: (id: string) => number): Placed[] {
  if (auto) return withHeights(places, rowsNeeded);
  return settle(places.map((place) => ({ ...place, h: Math.max(place.h, rowsNeeded(place.id)) })));
}

export const usualRows = (kind: CardKind): number => USUAL_ROWS[kind];

export function readingOrder(sections: Section[], breakpoint: Breakpoint, kindOf: (item: Item) => CardKind): string[] {
  return sections.flatMap((section) => {
    const pins = new Map(section.items.map((item) => [item.item_id, item.pin_id]));
    return [...arrange(section.items, breakpoint, kindOf).places].sort(byPosition).flatMap((place) => pins.get(place.id) ?? []);
  });
}

function changeSection(layout: Layout, sectionId: string, change: (section: Section) => Section): Layout {
  return {
    tabs: layout.tabs.map((tab) => ({
      ...tab,
      sections: tab.sections.map((section) => (section.section_id === sectionId ? change(section) : section)),
    })),
  };
}

/** Keeps where a section's cards were put. A height is kept only when it was chosen; otherwise a card goes on fitting what it holds. */
export function putPlaces(
  layout: Layout,
  sectionId: string,
  breakpoint: Breakpoint,
  places: Placed[],
  chosenHeight: (id: string) => boolean = () => false,
): Layout {
  const byId = new Map(places.map((place) => [place.id, place]));
  return changeSection(layout, sectionId, (section) => ({
    ...section,
    items: section.items.map((item) => {
      const place = byId.get(item.item_id);
      if (!place) return item;
      const before = item.layouts[breakpoint];
      const h = before && !chosenHeight(place.id) ? before.h : place.h;
      return { ...item, layouts: { ...item.layouts, [breakpoint]: { x: place.x, y: place.y, w: place.w, h } } };
    }),
  }));
}

export function carry(
  places: ReadonlyMap<string, Placed[]>,
  id: string,
  from: string,
  over: string,
  target: Pick<Place, "x" | "y">,
  columns: number,
): ReadonlyMap<string, Placed[]> {
  const card = places.get(from)?.find((place) => place.id === id);
  if (!card) return places;
  const next = new Map(places);
  if (from !== over) next.set(from, settle(places.get(from)!.filter((place) => place !== card)));
  return next.set(over, move(places.get(over) ?? [], card, target, columns));
}

export function sectionWith(layout: Layout, itemId: string): Section | undefined {
  return sectionsOf(layout).find((section) => section.items.some((item) => item.item_id === itemId));
}

export function removeItem(layout: Layout, itemId: string): Layout {
  const from = sectionWith(layout, itemId);
  if (!from) return layout;
  return changeSection(layout, from.section_id, (section) => ({ ...section, items: section.items.filter((item) => item.item_id !== itemId) }));
}

export function moveItem(layout: Layout, itemId: string, sectionId: string): Layout {
  const item = itemsOf(layout).find((other) => other.item_id === itemId);
  if (!item || sectionWith(layout, itemId)?.section_id === sectionId) return layout;
  return addItem(removeItem(layout, itemId), sectionId, { ...item, layouts: {} });
}

export function addItem(layout: Layout, sectionId: string, item: Item): Layout {
  return changeSection(layout, sectionId, (section) => ({ ...section, items: [...section.items, item] }));
}

export function editItemText(layout: Layout, itemId: string, text: string): Layout {
  const from = sectionWith(layout, itemId);
  if (!from) return layout;
  return changeSection(layout, from.section_id, (section) => ({
    ...section,
    items: section.items.map((item) => (item.item_id === itemId ? { ...item, text } : item)),
  }));
}

export function editSection(layout: Layout, sectionId: string, changes: Partial<Pick<Section, "title" | "collapsed">>): Layout {
  return changeSection(layout, sectionId, (section) => ({ ...section, ...changes }));
}

export function addSection(layout: Layout, tabId: string, sectionId: string): Layout {
  const section: Section = { section_id: sectionId, title: "", collapsed: false, items: [] };
  return { tabs: layout.tabs.map((tab) => (tab.tab_id === tabId ? { ...tab, sections: [...tab.sections, section] } : tab)) };
}

const swapped = <T>(list: T[], at: number, by: 1 | -1): T[] => {
  const next = [...list];
  if (at < 0 || !(at + by in next)) return next;
  [next[at], next[at + by]] = [next[at + by], next[at]];
  return next;
};

export function shiftSection(layout: Layout, sectionId: string, by: 1 | -1): Layout {
  return {
    tabs: layout.tabs.map((tab) => ({ ...tab, sections: swapped(tab.sections, tab.sections.findIndex((s) => s.section_id === sectionId), by) })),
  };
}

export function removeSection(layout: Layout, sectionId: string): Layout {
  return {
    tabs: layout.tabs.map((tab) => {
      const at = tab.sections.findIndex((section) => section.section_id === sectionId);
      if (at === -1 || tab.sections.length === 1) return tab;
      const orphans = tab.sections[at].items.map((item) => ({ ...item, layouts: {} }));
      const heir = tab.sections[at === 0 ? 1 : at - 1];
      return {
        ...tab,
        sections: tab.sections.filter((_, i) => i !== at).map((section) => (section === heir ? { ...section, items: [...section.items, ...orphans] } : section)),
      };
    }),
  };
}

export function addTab(layout: Layout, tabId: string, sectionId: string, name: string, firstName: string): Layout {
  const tabs = layout.tabs.map((tab) => (tab.name ? tab : { ...tab, name: firstName }));
  return { tabs: [...tabs, { tab_id: tabId, name, sections: [{ section_id: sectionId, title: "", collapsed: false, items: [] }] }] };
}

export function renameTab(layout: Layout, tabId: string, name: string): Layout {
  return { tabs: layout.tabs.map((tab) => (tab.tab_id === tabId ? { ...tab, name } : tab)) };
}

export function shiftTab(layout: Layout, tabId: string, by: 1 | -1): Layout {
  return { tabs: swapped(layout.tabs, layout.tabs.findIndex((tab) => tab.tab_id === tabId), by) };
}

export function removeTab(layout: Layout, tabId: string): Layout {
  const at = layout.tabs.findIndex((tab) => tab.tab_id === tabId);
  if (at === -1 || layout.tabs.length === 1) return layout;
  const heir = layout.tabs[at === 0 ? 1 : at - 1];
  const orphans = layout.tabs[at].sections.filter((section) => section.items.length > 0 || section.title);
  const joined = (tab: Tab): Tab => ({ ...tab, sections: at === 0 ? [...orphans, ...tab.sections] : [...tab.sections, ...orphans] });
  return { tabs: layout.tabs.filter((_, i) => i !== at).map((tab) => (tab === heir ? joined(tab) : tab)) };
}

export const arrangedAt = (tab: Tab, breakpoint: Breakpoint): boolean => tab.sections.some((section) => isPlaced(section.items, breakpoint));

export function forgetPlaces(layout: Layout, tabId: string, breakpoint: Breakpoint): Layout {
  const without = (item: Item): Item => ({
    ...item,
    layouts: Object.fromEntries(Object.entries(item.layouts).filter(([at]) => at !== breakpoint)),
  });
  return {
    tabs: layout.tabs.map((tab) =>
      tab.tab_id === tabId ? { ...tab, sections: tab.sections.map((section) => ({ ...section, items: section.items.map(without) })) } : tab,
    ),
  };
}

export function whereabouts(places: Placed[], id: string, breakpoint: Breakpoint): string {
  const place = places.find((other) => other.id === id);
  if (!place) return "";
  if (breakpoint !== "sm") return `row ${place.y + 1}, column ${place.x + 1}`;
  return `place ${[...places].sort(byPosition).findIndex((other) => other.id === id) + 1} of ${places.length}`;
}
