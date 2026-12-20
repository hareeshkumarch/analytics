import { test, expect, type Page } from "@playwright/test";

const RUN = {
  run_id: "run_chart1",
  question: "Sales by region",
  mode: "quick",
  status: "completed",
  created_at: new Date().toISOString(),
  snapshot_id: null,
  answer: {
    answer_id: "ans_1",
    summary_markdown: "North leads with 12.5.",
    charts: [
      {
        chart_id: "chart_abc",
        chart_type: "bar",
        title: "Total amount by region",
        x_field: "region",
        y_fields: ["total"],
        evidence_id: "ev_0123456789ab",
        rows: [["north", 12.5], ["south", 5]],
        truncated: false,
      },
    ],
  },
};

const SNAPSHOT = {
  snapshot_id: "snap_pg",
  source_id: "src_pg",
  source_family: "postgresql",
  display_name: "Orders",
  version: 2,
  total_rows: 120,
  tables: ["orders"],
  approved: true,
  created_at: RUN.created_at,
};

type MockRun = Omit<typeof RUN, "snapshot_id"> & { snapshot_id: string | null };

async function mockApi(page: Page, exports: string[], run: MockRun = RUN, snapshot: typeof SNAPSHOT | null = null) {
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const method = route.request().method();
    if (url.pathname.endsWith("/runs")) return route.fulfill({ json: { runs: [run], next_before: null } });
    if (url.pathname.endsWith("/snapshots")) return route.fulfill({ json: { snapshots: snapshot ? [snapshot] : [] } });
    if (url.pathname.endsWith("/pins")) {
      return route.fulfill({ json: { pins: [{ pin_id: "pin_1", title: "Sales by region", question_text: "Sales by region", run_id: run.run_id, version: 1, created_at: run.created_at, shown_run: { ...run, workspace_id: "default" }, latest_run_status: null, snapshot, newer_version: null }] } });
    }
    if (url.pathname.endsWith("/exports") && method === "POST") {
      exports.push(JSON.parse(route.request().postData() ?? "{}").format);
      return route.fulfill({ status: 201, json: { artifact_id: "exp_1", format: "pdf" } });
    }
    if (url.pathname.endsWith("/exports/exp_1")) return route.fulfill({ body: "%PDF-1.4", contentType: "application/octet-stream" });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
}

test("a finished answer shows its chart, data table and export menu", async ({ page }) => {
  const exports: string[] = [];
  await mockApi(page, exports);
  await page.goto(`/ask?run=${RUN.run_id}`);
  const answer = page.getByRole("region", { name: "Answer" });
  await expect(answer.getByText("North leads with 12.5.")).toBeVisible();
  const chart = answer.getByRole("figure");
  await expect(chart.getByText("Total amount by region")).toBeVisible();
  await expect(chart.getByRole("img", { name: /total by region, 2 points/ })).toBeVisible();
  await chart.getByText("Show data").click();
  await expect(chart.getByRole("cell", { name: "north" })).toBeVisible();

  await answer.getByRole("button", { name: "More actions" }).click();
  const menu = page.getByRole("menu", { name: "Answer actions" });
  await expect(menu.getByRole("menuitem", { name: "Copy answer" })).toBeFocused();
  await expect(menu.getByRole("menuitem", { name: "Export as PDF" })).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: "Delete answer…" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await answer.getByRole("button", { name: "More actions" }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("menuitem", { name: "Export as PDF" }).click();
  expect((await download).suggestedFilename()).toBe("sales-by-region.pdf");
  expect(exports).toEqual(["pdf"]);
});

test("a pinned answer with one chart shows it on the dashboard", async ({ page }) => {
  await mockApi(page, []);
  await page.goto("/dashboard");
  await expect(page.getByRole("figure").getByText("Total amount by region")).toBeVisible();
});

test("a pinned answer shows every chart and the connector its data came from", async ({ page }) => {
  const monthly = { ...RUN.answer.charts[0], chart_id: "chart_monthly", title: "Monthly revenue", evidence_id: "ev_monthly000000" };
  const run = { ...RUN, snapshot_id: SNAPSHOT.snapshot_id, answer: { ...RUN.answer, charts: [...RUN.answer.charts, monthly] } };
  await mockApi(page, [], run, SNAPSHOT);
  await page.goto("/dashboard");
  const card = page.getByRole("list", { name: "Pinned chart sets" }).getByRole("listitem");
  await expect(card.getByRole("figure")).toHaveCount(2);
  await expect(card.getByText("Total amount by region")).toBeVisible();
  await expect(card.getByText("Monthly revenue")).toBeVisible();
  await expect(card.getByText("Orders v2 · PostgreSQL")).toBeVisible();
});

test("a thread names the connector its dataset came from", async ({ page }) => {
  await mockApi(page, [], { ...RUN, snapshot_id: SNAPSHOT.snapshot_id }, SNAPSHOT);
  await page.goto(`/ask?run=${RUN.run_id}`);
  await expect(page.getByText("Orders v2 · PostgreSQL")).toBeVisible();
});

test("a weekly trend is drawn with one point per week", async ({ page }) => {
  const weeks = Array.from({ length: 12 }, (_, i) => new Date(Date.UTC(2026, 0, 5 + 7 * i)).toISOString().slice(0, 10));
  const chart = {
    ...RUN.answer.charts[0],
    chart_id: "chart_weekly",
    chart_type: "line",
    title: "Weekly revenue",
    x_field: "period",
    y_fields: ["revenue", "moving_average"],
    rows: weeks.map((week, i) => [week, 100 + i, 100 + i]),
  };
  await mockApi(page, [], { ...RUN, answer: { ...RUN.answer, charts: [chart] } });
  await page.goto(`/ask?run=${RUN.run_id}`);
  const figure = page.getByRole("region", { name: "Answer" }).getByRole("figure");
  await expect(figure.getByRole("img", { name: /12 points/ })).toBeVisible();
  await expect(figure.locator(".recharts-line-dots circle")).toHaveCount(24);
});
