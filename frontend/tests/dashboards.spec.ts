import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { afterWorkspace } from "./text";

const now = new Date().toISOString();
const CHART = {
  chart_type: "bar", x_field: "region", y_fields: ["net_sales"], rows: [["North", 40], ["South", 30]], currency: null, truncated: false,
};
const CHARTS = [
  { ...CHART, chart_id: "chart_region", title: "Net sales by region", evidence_id: "ev_aaaaaaaaaaaa" },
  { ...CHART, chart_id: "chart_status", title: "Orders by status", evidence_id: "ev_bbbbbbbbbbbb", x_field: "status", rows: [["paid", 9], ["refunded", 1]] },
];

type Place = { x: number; y: number; w: number; h: number };
type Item = { item_id: string; kind: string; pin_id?: string; text?: string; layouts: Partial<Record<"lg" | "md" | "sm", Place | null>> };
type Layout = { tabs: { tab_id: string; name: string; sections: { section_id: string; title: string; collapsed: boolean; items: Item[] }[] }[] };

const pin = (id: string, title: string, dashboard = "dash_main", charts: object[] = []) => ({
  pin_id: id, title, question_text: `${title}?`, run_id: `run_${id}`, version: 1, created_at: now, dashboard_id: dashboard, part: null, shown_part: null, card: null,
  shown_run: { run_id: `run_${id}`, snapshot_id: "snap_1", status: "completed", created_at: now, answer: { summary_markdown: `${title} came to **₹5,100** in all.`, charts } },
  snapshot: { snapshot_id: "snap_1", source_id: "src_1", version: 1, total_rows: 240, tables: ["orders"], approved: true, created_at: now }, newer_version: null,
});
const card = (pinId: string, lg?: Place): Item => ({ item_id: `item_${pinId}`, kind: "card", pin_id: pinId, layouts: lg ? { lg } : {} });
const layoutWith = (...items: Item[]): Layout => ({ tabs: [{ tab_id: "tab_1", name: "", sections: [{ section_id: "sec_1", title: "", collapsed: false, items }] }] });

const PINS = [pin("a", "Net sales"), pin("b", "Refunds"), pin("c", "Orders by region", "dash_main", [CHARTS[0]])];
const ARRANGED = layoutWith(card("a", { x: 0, y: 0, w: 3, h: 4 }), card("b", { x: 3, y: 0, w: 3, h: 4 }), card("c", { x: 0, y: 4, w: 6, h: 6 }));

async function mockApi(page: Page, changes: { layout?: Layout | null; pins?: ReturnType<typeof pin>[]; dashboards?: string[]; staleOnce?: boolean } = {}) {
  const pins = [...(changes.pins ?? PINS)];
  const dashboards = ["Dashboard", ...(changes.dashboards ?? [])].map((name, i) => ({
    dashboard_id: i === 0 ? "dash_main" : `dash_${i + 1}`, name, description: "", is_default: i === 0, card_count: 0, created_at: now, updated_at: now,
    layout: i === 0 ? (changes.layout ?? null) : null, layout_version: 1,
  }));
  const sent: { method: string; path: string; body: Record<string, unknown> }[] = [];
  const asked: string[] = [];
  let stale = changes.staleOnce ?? false;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = afterWorkspace(url.pathname);
    const body = JSON.parse(request.postData() || "null");
    if (request.method() !== "GET") sent.push({ method: request.method(), path, body });
    const [id, action] = dashboardRoute(path);
    const dashboard = dashboards.find((d) => (id === "default" ? d.is_default : d.dashboard_id === id));
    if (action === "layout" && dashboard) {
      if (stale) {
        stale = false;
        dashboard.layout_version = 7;
      }
      if (body.layout_version !== dashboard.layout_version) {
        return route.fulfill({ status: 409, json: { code: "version_conflict", message: "This dashboard changed in another tab. Reload to see it." } });
      }
      Object.assign(dashboard, { layout: body.layout, layout_version: dashboard.layout_version + 1 });
      for (const removed of body.removed_pin_ids) pins.splice(pins.findIndex((p) => p.pin_id === removed), 1);
      return route.fulfill({ json: dashboard });
    }
    if (id) return route.fulfill(dashboard ? { json: dashboard } : { status: 404, json: { detail: "This dashboard doesn't exist." } });
    if (path === "/dashboards" && request.method() === "POST") {
      const created = { ...dashboards[0], dashboard_id: `dash_${dashboards.length + 1}`, name: String(body.name), is_default: false, layout: null };
      dashboards.push(created);
      return route.fulfill({ status: 201, json: created });
    }
    if (path === "/dashboards") return route.fulfill({ json: { dashboards } });
    if (path === "/pins" && request.method() === "POST") {
      const saved = { ...pin(`new_${pins.length}`, String(body.title), String(body.dashboard_id)), run_id: String(body.run_id), part: body.part ?? null };
      pins.push(saved);
      return route.fulfill({ status: 201, json: saved });
    }
    if (path === "/pins") {
      asked.push(url.search);
      const on = url.searchParams.get("dashboard_id");
      const place = on === "default" ? "dash_main" : on;
      const tab = dashboards.find((d) => d.dashboard_id === place)?.layout?.tabs.find((t) => t.tab_id === url.searchParams.get("tab_id"));
      const onTab = tab && new Set(tab.sections.flatMap((s) => s.items.map((item) => item.pin_id)));
      return route.fulfill({ json: { pins: pins.filter((p) => (!place || p.dashboard_id === place) && (!onTab || onTab.has(p.pin_id))) } });
    }
    if (path === "/runs") {
      const run = { run_id: "run_ask", workspace_id: "default", question: "How were sales?", mode: "quick", status: "completed", created_at: now, snapshot_id: "snap_1" };
      const answer = { answer_id: "ans_1", summary_markdown: "North leads with 40.", charts: CHARTS };
      return route.fulfill({ json: { runs: [{ ...run, answer }], next_before: null } });
    }
    if (url.pathname.endsWith("/health")) return route.fulfill({ json: { status: "ok" } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  return { sent, asked, saved: () => sent.filter((s) => s.path.endsWith("/layout")).map((s) => s.body as { layout_version: number; layout: Layout; removed_pin_ids: string[] }) };
}

const SAID = ["moved", "resized", "wide", "tall", "can't", "off the dashboard", "tab", "section"];

function dashboardRoute(path: string): [string?, string?] {
  const prefix = "/dashboards/";
  if (!path.startsWith(prefix)) return [];
  const [id, action, ...rest] = path.slice(prefix.length).split("/");
  return id && !rest.length && action !== "" ? [id, action] : [];
}

async function edit(page: Page, path = "/dashboard"): Promise<{ grip: (title: string) => Locator; said: Locator; titles: () => Promise<string[]> }> {
  await page.goto(path);
  await page.getByRole("button", { name: "Edit layout" }).click();
  await expect(page.locator("[data-grip]").first()).toBeFocused();
  return {
    grip: (title) => page.getByRole("button", { name: `Move ${title}`, exact: true }),
    said: SAID.map((words) => page.getByRole("status").filter({ hasText: words })).reduce((either, next) => either.or(next)),
    titles: () => page.locator("[data-grip]").evaluateAll((grips) => grips.map((el) => el.getAttribute("aria-label")!.slice(5))),
  };
}

const placesOf = (layout: Layout, size: "lg" | "md" | "sm" = "lg") =>
  Object.fromEntries(layout.tabs.flatMap((t) => t.sections.flatMap((s) => s.items.map((item) => [item.pin_id, item.layouts[size]]))));

test("the keyboard moves, resizes and removes cards, and saving keeps it", async ({ page }) => {
  const { saved } = await mockApi(page, { layout: ARRANGED });
  const { grip, said, titles } = await edit(page);
  await grip("Net sales").press("ArrowRight");
  await expect(said).toHaveText("Net sales moved to row 1, column 4.");
  await expect(grip("Net sales")).toBeFocused();
  expect(await titles()).toEqual(["Refunds", "Net sales", "Orders by region"]);

  await grip("Refunds").press("ArrowLeft");
  await expect(said).toHaveText("Refunds can't move further left.");
  await grip("Net sales").press("Shift+ArrowRight");
  await expect(said).toContainText("Net sales is now 4 columns wide and ");
  await expect(said).toContainText(" rows tall.");
  await grip("Orders by region").press("Delete");
  await expect(said).toHaveText("Orders by region is off the dashboard. Undo brings it back.");
  await expect(page.getByRole("button", { name: "Undo" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(grip("Orders by region")).toBeVisible();
  await page.getByRole("button", { name: "Redo" }).click();

  await page.getByRole("button", { name: "Save layout" }).click();
  await expect(page.getByRole("button", { name: "Edit layout" })).toBeFocused();
  const sameFigure = page.getByRole("listitem").filter({ hasText: "₹5,100" });
  await expect(sameFigure).toHaveCount(2);
  await expect(sameFigure).toContainText(["Refunds", "Net sales"]);
  expect(saved()).toHaveLength(1);
  expect(saved()[0]).toMatchObject({ layout_version: 1, removed_pin_ids: ["c"] });
  expect(placesOf(saved()[0].layout)).toMatchObject({ b: { x: 0, y: 0, w: 3 }, a: { x: 3, y: 0, w: 4 } });
});

test("the mouse drags a card by its surface and pulls its corner", async ({ page }) => {
  const { saved } = await mockApi(page, { layout: ARRANGED });
  await page.setViewportSize({ width: 1280, height: 1600 });
  const { said, titles } = await edit(page);
  const [first, last] = [page.locator("[data-card]").first(), page.locator("[data-card]").last()];
  const box = (await first.boundingBox())!;
  const under = (await last.boundingBox())!;
  await page.mouse.move(box.x + 40, box.y + 80);
  await page.mouse.down();
  await page.mouse.move(box.x + 60, under.y + under.height + 40, { steps: 6 });
  await page.keyboard.press("Escape");
  await page.mouse.up();
  await expect(page.getByRole("button", { name: "Save layout" })).toBeDisabled();
  await expect.poll(async () => (await first.boundingBox())!.y).toBe(box.y);

  await page.mouse.move(box.x + 40, box.y + 80);
  await page.mouse.down();
  await page.mouse.move(box.x + 60, under.y + under.height, { steps: 6 });
  await page.mouse.up();
  await expect(said).toContainText("Net sales moved to row ");
  await expect(said).toContainText(", column 1.");
  expect(await titles()).toEqual(["Refunds", "Orders by region", "Net sales"]);

  const corner = (await page.locator("[data-card]").first().boundingBox())!;
  await page.mouse.move(corner.x + corner.width - 8, corner.y + corner.height - 8);
  await page.mouse.down();
  await page.mouse.move(corner.x + corner.width + 160, corner.y + corner.height - 8, { steps: 6 });
  await page.mouse.up();
  await expect(said).toContainText("Refunds is now 5 columns wide");
  await page.getByRole("button", { name: "Save layout" }).click();
  await expect(page.getByRole("button", { name: "Edit layout" })).toBeVisible();
  expect(placesOf(saved()[0].layout).b).toMatchObject({ x: 3, w: 5 });
});

test("a phone stacks the cards in reading order and keeps an order of its own", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  const { saved } = await mockApi(page, { layout: ARRANGED });
  await page.goto("/dashboard");
  const cards = page.getByRole("listitem").filter({ hasText: "₹5,100" });
  await expect(cards).toHaveCount(3);
  await expect(cards).toContainText(["Net sales", "Refunds", "Orders by region"]);
  const lefts = await cards.evaluateAll((els) => els.map((el) => el.getBoundingClientRect().left));
  expect(new Set(lefts).size).toBe(1);

  const { grip, said } = await edit(page);
  await expect(page.getByRole("radiogroup", { name: "Arrange for" })).toHaveCount(0);
  await grip("Refunds").press("ArrowUp");
  await expect(said).toHaveText("Refunds moved to place 1 of 3.");
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await page.getByRole("button", { name: "Save layout" }).click();
  await expect(cards).toHaveCount(3);
  await expect(cards).toContainText(["Refunds", "Net sales", "Orders by region"]);
  const { layout } = saved()[0];
  expect(placesOf(layout, "sm").b).toMatchObject({ x: 0, y: 0, w: 1 });
  expect(placesOf(layout, "lg")).toEqual(placesOf(ARRANGED, "lg"));
});

test("a layout changed in another tab is never overwritten without asking", async ({ page }) => {
  const { saved } = await mockApi(page, { layout: ARRANGED, staleOnce: true });
  const { grip } = await edit(page);
  await grip("Net sales").press("ArrowRight");
  await page.getByRole("button", { name: "Save layout" }).click();
  await expect(page.getByText("This dashboard changed in another tab")).toBeVisible();
  await page.getByRole("button", { name: "Save mine over it" }).click();
  await expect(page.getByRole("button", { name: "Edit layout" })).toBeVisible();
  expect(saved().map((s) => s.layout_version)).toEqual([1, 7]);
});

test("cards behind another tab load once it is opened", async ({ page }) => {
  const layout = layoutWith(card("a"));
  layout.tabs[0].name = "Overview";
  layout.tabs.push({ tab_id: "tab_2", name: "Refunds", sections: [{ section_id: "sec_2", title: "Money back", collapsed: false, items: [card("b"), { item_id: "note", kind: "text", text: "Only **settled** refunds.", layouts: {} }] }] });
  const { asked } = await mockApi(page, { layout, pins: PINS.slice(0, 2) });
  await page.goto("/dashboard");
  await expect(page.getByRole("link", { name: "Net sales" })).toBeVisible();
  expect(asked).toEqual(["?dashboard_id=default&tab_id=tab_1"]);
  await page.getByRole("tab", { name: "Refunds" }).click();
  const section = page.getByRole("region", { name: "Money back" });
  await expect(section.getByRole("link", { name: "Refunds" })).toBeVisible();
  await expect(section.getByText("Only settled refunds.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Net sales" })).toHaveCount(0);
  expect(asked).toEqual(["?dashboard_id=default&tab_id=tab_1", "?dashboard_id=default&tab_id=tab_2"]);
  await section.getByRole("button", { name: "Money back" }).click();
  await expect(section.getByText("Only settled refunds.")).toHaveCount(0);
});

test("sections, text cards and moves between them are undone step by step", async ({ page }) => {
  await mockApi(page, { layout: ARRANGED });
  const { grip, said } = await edit(page);
  const add = async (what: string) => {
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await page.getByRole("menuitem", { name: what }).click();
  };
  await add("Section");
  await expect(page.getByLabel("Heading of section 2")).toBeFocused();
  await page.keyboard.type("Detail");
  await page.keyboard.press("Enter");
  await add("Text card");
  await page.getByLabel("Text", { exact: true }).fill("## How to read this\n\nNet of refunds.");
  await page.getByRole("button", { name: "Add text card" }).click();
  await expect(grip("text “How to read this”")).toBeFocused();

  await grip("Orders by region").press("ArrowDown");
  await expect(said).toHaveText("Orders by region moved to row 1, column 1 in “Detail”.");
  await page.keyboard.press("Control+z");
  await page.keyboard.press("Control+z");
  await expect(page.getByRole("button", { name: "Move text" })).toHaveCount(0);
  await page.keyboard.press("Control+Shift+z");
  await expect(page.getByRole("button", { name: "Move text" })).toHaveCount(1);

  await page.getByRole("button", { name: "Discard" }).click();
  await expect(page.getByText("Discard your changes?")).toBeVisible();
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(page.getByRole("button", { name: "Edit layout" })).toBeFocused();
  await expect(page.getByText("How to read this")).toHaveCount(0);
});

test("the sidebar and the page switch between dashboards", async ({ page }) => {
  await mockApi(page, { pins: [...PINS, pin("d", "Leads this week", "dash_2")], dashboards: ["Marketing"] });
  await page.goto("/dashboard");
  await expect(page.getByRole("link", { name: "Net sales" })).toBeVisible();
  await page.getByRole("list", { name: "Dashboards" }).getByRole("link", { name: "Marketing" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Marketing" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Leads this week" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Net sales" })).toHaveCount(0);
  await page.getByRole("button", { name: "Dashboards" }).click();
  await page.getByRole("menuitemcheckbox", { name: "Dashboard" }).click();
  await expect(page).toHaveURL((url) => url.pathname.endsWith("/dashboard"));
  await page.goto("/dashboard/dash_gone");
  await expect(page.getByRole("heading", { level: 1, name: "Dashboard not found" })).toBeVisible();
});

test("one chart of an answer is pinned on its own, to a dashboard made for it", async ({ page }) => {
  const { sent } = await mockApi(page);
  await page.goto("/ask?run=run_ask");
  await page.getByRole("button", { name: "Pin chart Orders by status" }).click();
  const dialog = page.getByRole("dialog", { name: "Pin chart" });
  await expect(dialog.getByRole("combobox", { name: "What to pin" })).toHaveText("Orders by status");
  await dialog.getByRole("combobox", { name: "Dashboard" }).click();
  await page.getByRole("option", { name: "New dashboard" }).click();
  await dialog.getByLabel("Name").fill("Refund watch");
  await dialog.getByRole("button", { name: "Create and pin" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Pinned to Refund watch" })).toHaveAttribute("href", "/dashboard/dash_2");
  expect(sent.map(({ path, body }) => [path, body])).toEqual([
    ["/dashboards", { name: "Refund watch" }],
    ["/pins", { title: "Orders by status", question_text: "How were sales?", run_id: "run_ask", dashboard_id: "dash_2", part: "ev_bbbbbbbbbbbb" }],
  ]);

  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: "Pin to…" }).click();
  await page.getByRole("combobox", { name: "What to pin" }).click();
  await page.getByRole("option", { name: "Each chart" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Pin", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(sent[2].body).toMatchObject({ title: "Net sales by region", dashboard_id: "dash_2", part: "ev_aaaaaaaaaaaa" });
});

for (const theme of ["light", "dark"] as const) {
  test(`arranging a dashboard (${theme}) has no serious accessibility violations`, async ({ page }) => {
    await page.addInitScript((t) => localStorage.setItem("stitch.theme", t), theme);
    const layout = layoutWith(...ARRANGED.tabs[0].sections[0].items, { item_id: "note", kind: "text", text: "## Read me\n\nNet of refunds.", layouts: { lg: { x: 6, y: 0, w: 6, h: 3 } } });
    layout.tabs[0].name = "Overview";
    layout.tabs[0].sections[0].title = "Sales";
    layout.tabs.push({ tab_id: "tab_2", name: "Refunds", sections: [{ section_id: "sec_2", title: "", collapsed: false, items: [] }] });
    await mockApi(page, { layout, dashboards: ["Marketing"] });
    await edit(page);
    await page.waitForTimeout(400);
    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    const serious = results.violations
      .filter((v) => v.impact === "serious" || v.impact === "critical")
      .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
    expect(serious).toEqual([]);
  });
}
