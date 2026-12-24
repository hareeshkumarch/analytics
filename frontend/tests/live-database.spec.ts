import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const now = new Date().toISOString();
const table = (name: string, rows: number, estimated = false) => ({
  name,
  row_count: rows,
  row_count_estimated: estimated,
  normalized_bytes: 0,
  columns: [{ name: "amount", type: "decimal128(38, 2)", nullable: true, source_name: "amount", source_type: "numeric(12,2)" }],
});
const LIVE = {
  snapshot_id: "snap_live_1",
  source_id: "src_1",
  version: 1,
  total_rows: 12_000_000,
  total_normalized_bytes: 0,
  tables: ["public.orders"],
  table_details: [table("public.orders", 12_000_000, true)],
  display_name: "shop on db.example.com",
  approved: true,
  created_at: now,
  source_family: "postgresql",
  consistency_level: "live",
  live: { connected_at: now, can_write: true },
};
const CHANGED = { ...LIVE, snapshot_id: "snap_live_2", version: 2, approved: false };
const DEFINITIONS = (snapshot_id: string) => ({ semantic_version_id: "sem_1", snapshot_id, version: 1, approved: false, metrics: [], carried_over_from: null });

async function mockApi(page: Page, options: { ports?: number[]; known?: object[]; runs?: { run_id: string }[]; changes?: string[] } = {}) {
  const sent: { path: string; body: Record<string, unknown> }[] = [];
  let known = options.known ?? [];
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST") sent.push({ path, body: JSON.parse(request.postData() || "{}") });
    if (path.endsWith("/health")) {
      return route.fulfill({
        json: { status: "ok", connectors: ["postgresql", "mysql"], live_connectors: ["postgresql"], database_ports: { postgresql: options.ports ?? [5432], mysql: [3306] }, providers: [] },
      });
    }
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: options.runs ?? [] } });
    const run = options.runs?.find((one) => path.endsWith(`/runs/${one.run_id}`));
    if (run) return route.fulfill({ json: run });
    if (path.endsWith("/snapshots")) return route.fulfill({ json: { snapshots: known } });
    if (path.endsWith("/connectors/probe")) return route.fulfill({ json: { ok: true, family: "postgresql", message: "ok" } });
    if (path.endsWith("/connectors/discover")) return route.fulfill({ json: { tables: [{ name: "public.orders", estimated_rows: 12_000_000, columns: [] }] } });
    if (path.endsWith("/connectors/live")) {
      known = [LIVE];
      return route.fulfill({ status: 201, json: { snapshot: LIVE, semantics: DEFINITIONS(LIVE.snapshot_id) } });
    }
    if (path.endsWith("/live/check")) {
      const changes = options.changes ?? [];
      if (changes.length) known = [CHANGED, LIVE];
      return route.fulfill({ json: { changes, snapshot: changes.length ? CHANGED : null, semantics: changes.length ? DEFINITIONS(CHANGED.snapshot_id) : null } });
    }
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  return sent;
}

async function openDetails(page: Page) {
  await page.goto("/data");
  return fillDetails(page);
}

async function fillDetails(page: Page) {
  const add = page.getByRole("region", { name: "Add data" });
  await add.getByRole("button", { name: "More sources" }).click();
  await add.getByRole("searchbox", { name: "Search connectors" }).fill("timescale");
  await add.getByRole("list", { name: "Connectors" }).getByRole("button", { name: "PostgreSQL" }).click();
  await add.getByLabel("Host").fill("db.example.com");
  await add.getByLabel("Database").fill("shop");
  await add.getByLabel("Username").fill("reader");
  await add.getByLabel("Password", { exact: true }).fill("s3cret");
  return add;
}

async function expectAccessible(page: Page) {
  const found = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  expect(found.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
}

test("the live screens are readable in the dark theme and work by keyboard", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("stitch.theme", "dark"));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockApi(page, { known: [LIVE], changes: ["public.orders.region is gone."] });
  await page.goto("/data");
  await page.getByRole("button", { name: "Check tables" }).press("Enter");
  await expect(page.getByText("The tables have changed")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Add data" }).click();
  const add = await fillDetails(page);
  await add.getByRole("button", { name: "Test connection" }).press("Enter");
  await add.getByRole("radio", { name: "Import a copy" }).press("ArrowDown");
  await expect(add.getByRole("radio", { name: "Read it live" })).toBeChecked();
  await expectAccessible(page);
});

test("an answer on live data says when it was read", async ({ page }) => {
  const run = {
    run_id: "run_1",
    workspace_id: "default",
    conversation_id: "conv_1",
    question: "Net sales?",
    mode: "quick",
    status: "completed",
    created_at: new Date(Date.now() - 5 * 60_000).toISOString(),
    snapshot_id: LIVE.snapshot_id,
    answer: { summary_markdown: "Net sales were 100." },
  };
  await mockApi(page, { known: [LIVE], runs: [run] });
  await page.goto("/ask?run=run_1");
  await expect(page.getByText("read live 5 min ago")).toBeVisible();
});

test("a PostgreSQL database can be read live instead of imported", async ({ page }) => {
  const sent = await mockApi(page);
  const add = await openDetails(page);
  await expect(add.getByLabel("Port", { exact: true })).toHaveAttribute("readonly", "");
  await add.getByRole("button", { name: "Test connection" }).click();
  await expect(add.getByRole("radio", { name: "Import a copy" })).toBeChecked();
  await expect(add.getByRole("button", { name: "Import 1 table" })).toBeVisible();
  await add.getByRole("radio", { name: "Read it live" }).check();
  await expectAccessible(page);
  await add.getByRole("button", { name: "Connect 1 table live" }).click();
  await expect(page.getByRole("heading", { name: "shop on db.example.com" })).toBeVisible();
  const request = sent.find((one) => one.path.endsWith("/connectors/live"))!;
  expect(request.body).toMatchObject({ family: "postgresql", selected_tables: ["public.orders"], credentials: { username: "reader", password: "s3cret" } });
  expect(JSON.stringify(request.body.form)).not.toContain("s3cret");
  expect(sent.some((one) => one.path.endsWith("/connectors/extract"))).toBe(false);
});

test("the port can be changed only when the server allows more than one", async ({ page }) => {
  await mockApi(page, { ports: [5432, 6543] });
  const add = await openDetails(page);
  await add.getByLabel("Port", { exact: true }).fill("9999");
  await add.getByRole("button", { name: "Test connection" }).click();
  await expect(add.getByText("Use one of these ports: 5432, 6543.")).toBeVisible();
  await add.getByLabel("Port", { exact: true }).fill("6543");
  await add.getByRole("button", { name: "Test connection" }).click();
  await expect(add.getByRole("radio", { name: "Read it live" })).toBeVisible();
});

test("a live dataset says so and shows what changed in its tables", async ({ page }) => {
  await mockApi(page, { known: [LIVE], changes: ["public.orders.region is gone.", "public.orders.shop is new."] });
  await page.goto("/data");
  await expect(page.getByText("about 12,000,000 rows").first()).toBeVisible();
  await expect(page.getByText("This login can also change data")).toBeVisible();
  await expect(page.getByRole("button", { name: "Connect again" })).toHaveCount(0);
  await page.getByRole("button", { name: "Check tables" }).click();
  await expect(page.getByText("The tables have changed")).toBeVisible();
  await expect(page.getByText("public.orders.region is gone.")).toBeVisible();
  await page.getByRole("button", { name: "Review the new version" }).click();
  await expect(page.getByText("version 2")).toBeVisible();
});

test("a check that finds nothing new says so, and fits a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page, { known: [LIVE] });
  await page.goto("/data");
  await page.getByRole("button", { name: "Check tables" }).click();
  await expect(page.getByText("The tables are as they were")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});
