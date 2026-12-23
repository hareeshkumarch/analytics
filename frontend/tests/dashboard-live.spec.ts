import { expect, test, type Page, type Route } from "@playwright/test";

const now = new Date().toISOString();
const SNAPSHOT = { snapshot_id: "snap_1", source_id: "src_1", version: 1, total_rows: 240, tables: ["orders"], approved: true, created_at: now };
const DASHBOARD = {
  dashboard_id: "dash_main", name: "Dashboard", description: "", is_default: true, card_count: 2, created_at: now, updated_at: now, layout: null, layout_version: 1,
};
const result = (text: string, value: number) => ({
  card_id: "card_a", result_id: "cres_a", trigger: "pin", snapshot_id: "snap_1", executed_at: now, duration_ms: 9, result_hash: "h1",
  headline: { label: "Net sales", detail: "", text, value, percent: false, change: false, evidence_id: "ev_aaaaaaaaaaaa" },
  figures: [], charts: [], tables: [], periods: [], notes: [],
});
const pin = (id: string, title: string, changes: object = {}) => ({
  pin_id: id, title, question_text: "Build me a sales dashboard", run_id: "run_1", version: 1, created_at: now, dashboard_id: "dash_main",
  part: `ev_aaaaaaaaaaaa/${id}`, shown_part: `ev_aaaaaaaaaaaa/${id}`, card: null, card_building: true, snapshot: SNAPSHOT, newer_version: null,
  shown_run: { run_id: "run_1", snapshot_id: "snap_1", status: "completed", created_at: now, answer: { summary_markdown: "Two cards.", charts: [] } },
  ...changes,
});
const built = (id: string, title: string, text: string, value: number) =>
  pin(id, title, { card_building: false, card: { card_id: `card_${id}`, repeatable: true, dates: null, compare: null, error: null, result: result(text, value) } });

async function mockApi(page: Page) {
  const asked: string[] = [];
  let pins = [pin("a", "Net sales"), pin("b", "Orders")];
  let tell: ((frames: string) => void) | null = null;
  const told = new Promise<string>((resolve) => (tell = resolve));
  await page.route("**/api/v1/**", async (route: Route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.split("/workspaces/")[1]?.split("/").slice(1).join("/") ?? "";
    if (path === "dashboards/default/events" || path === "dashboards/dash_main/events") {
      const frames = await told;
      return route.fulfill({ status: 200, headers: { "content-type": "text/event-stream" }, body: `retry: 600000\n\n${frames}` });
    }
    if (path === "dashboards") return route.fulfill({ json: { dashboards: [DASHBOARD] } });
    if (path.startsWith("dashboards/")) return route.fulfill({ json: DASHBOARD });
    if (path === "pins") {
      asked.push(url.searchParams.getAll("pin_ids").join(","));
      const wanted = url.searchParams.getAll("pin_ids");
      return route.fulfill({ json: { pins: wanted.length ? pins.filter((p) => wanted.includes(p.pin_id)) : pins } });
    }
    if (url.pathname.endsWith("/health")) return route.fulfill({ json: { status: "ok" } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  return {
    asked,
    finish(frames: string, next: typeof pins) {
      pins = next;
      tell?.(frames);
    },
  };
}

test("cards being worked out show placeholders, then fill in when the server says they changed", async ({ page }) => {
  const api = await mockApi(page);
  await page.goto("/dashboard");
  const sales = page.getByRole("listitem").filter({ hasText: "Net sales" });
  await expect(page.getByText("Working out this card’s figures…")).toHaveCount(2);
  await expect(page.getByText("Updating")).toHaveCount(2);
  expect(api.asked).toEqual([""]);

  api.finish(`event: pins\ndata: ${JSON.stringify({ changed: ["a"], removed: [] })}\n\n`, [built("a", "Net sales", "₹7,200", 7200), pin("b", "Orders")]);
  await expect(page.getByText("₹7,200")).toBeVisible();
  await expect(sales.getByText("Working out this card’s figures…")).toHaveCount(0);
  await expect(page.getByText("Working out this card’s figures…")).toHaveCount(1);
  expect(api.asked.slice(0, 2)).toEqual(["", "a"]);
});

test("a card taken off elsewhere leaves the page without a reload", async ({ page }) => {
  const api = await mockApi(page);
  await page.goto("/dashboard");
  await expect(page.getByRole("heading", { name: "Orders" })).toBeVisible();
  api.finish(`event: pins\ndata: ${JSON.stringify({ changed: [], removed: ["b"] })}\n\n`, [pin("a", "Net sales")]);
  await expect(page.getByRole("heading", { name: "Orders" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Net sales" })).toBeVisible();
  expect(api.asked).toEqual([""]);
});
