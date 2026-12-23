import { expect, test, type Page, type Route } from "@playwright/test";

const now = new Date().toISOString();
const SNAPSHOT = { snapshot_id: "snap_1", source_id: "src_1", version: 1, total_rows: 240, tables: ["orders"], approved: true, created_at: now };
const DASHBOARD = {
  dashboard_id: "dash_main", name: "Dashboard", description: "", is_default: true, card_count: 1, created_at: now, updated_at: now, layout: null, layout_version: 3,
};
const CHART = {
  chart_id: "chart_region", chart_type: "bar", title: "Net sales by region", x_field: "region", y_fields: ["net_sales"], evidence_id: "ev_aaaaaaaaaaaa",
  rows: [["North", 40], ["South", 30], ["East", 20]], currency: null, truncated: false,
};

async function mockApi(page: Page) {
  const sent: { method: string; path: string; body: Record<string, unknown> }[] = [];
  const pin = {
    pin_id: "pin_a", title: "Sales by region", question_text: "How are sales by region?", run_id: "run_1", version: 1, created_at: now, dashboard_id: "dash_main",
    part: null, shown_part: null, card: null, card_building: false, chart: "auto", snapshot: SNAPSHOT, newer_version: null,
    shown_run: { run_id: "run_1", snapshot_id: "snap_1", status: "completed", created_at: now, answer: { summary_markdown: "North leads.", charts: [CHART] } },
  };
  const edit = { summary: "", source: "person", made_at: now };
  const state = {
    dashboard_id: "dash_main", version: 3, undo: null as typeof edit | null, redo: null as typeof edit | null,
    document: { name: "Dashboard", description: "", layout: null, cards: { pin_a: { title: "Sales by region", chart: "auto" } } },
  };
  await page.route("**/api/v1/**", async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.split("/workspaces/")[1]?.split("/").slice(1).join("/") ?? "";
    const body = JSON.parse(request.postData() || "null");
    if (request.method() !== "GET") sent.push({ method: request.method(), path, body });
    if (path.endsWith("/events")) return route.fulfill({ status: 503, json: { detail: "no stream here" } });
    if (path.endsWith("/document") && request.method() === "PATCH") {
      const [operation] = body.operations;
      pin.chart = operation.value;
      Object.assign(state, { version: state.version + 1, undo: { ...edit, summary: body.summary }, redo: null });
      return route.fulfill({ json: state });
    }
    if (path.endsWith("/undo")) {
      const undone = state.undo;
      pin.chart = "auto";
      Object.assign(state, { version: state.version + 1, undo: null, redo: undone });
      return route.fulfill({ json: state });
    }
    if (path.endsWith("/document")) return route.fulfill({ json: state });
    if (path === "dashboards") return route.fulfill({ json: { dashboards: [DASHBOARD] } });
    if (path.startsWith("dashboards/")) return route.fulfill({ json: DASHBOARD });
    if (path === "pins") return route.fulfill({ json: { pins: [pin] } });
    if (url.pathname.endsWith("/health")) return route.fulfill({ json: { status: "ok" } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  return { sent, pin };
}

test("a card's chart type changes through a patch of that card alone, and Undo takes it back", async ({ page }) => {
  const { sent, pin } = await mockApi(page);
  await page.goto("/dashboard");
  await expect(page.getByRole("button", { name: "Undo", exact: true })).toHaveCount(0);

  await page.getByRole("button", { name: "More actions for Sales by region" }).click();
  await page.getByRole("menuitem", { name: "Chart type…" }).click();
  const looks = page.getByRole("group", { name: "Chart type for Sales by region" });
  await expect(looks.getByRole("button", { name: "Automatic" })).toHaveAttribute("aria-pressed", "true");
  await looks.getByRole("button", { name: "Line" }).click();

  await expect.poll(() => sent.filter((s) => s.method === "PATCH").length).toBe(1);
  const [patch] = sent.filter((s) => s.method === "PATCH");
  expect(patch.path).toBe("dashboards/dash_main/document");
  expect(patch.body).toEqual({ version: 3, operations: [{ op: "replace", path: "/cards/pin_a/chart", value: "line" }], summary: "Drew “Sales by region” as line" });
  expect(pin.chart).toBe("line");

  const undo = page.getByRole("button", { name: "Undo: Drew “Sales by region” as line" });
  await expect(undo).toBeEnabled();
  await page.locator("body").press("Control+z");
  await expect.poll(() => sent.filter((s) => s.path.endsWith("/undo")).map((s) => s.body)).toEqual([{ version: 4 }]);
  await expect(page.getByRole("button", { name: "Redo: Drew “Sales by region” as line" })).toBeEnabled();
  expect(pin.chart).toBe("auto");
});
