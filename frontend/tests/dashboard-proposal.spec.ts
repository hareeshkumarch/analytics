import { test, expect, type Page } from "@playwright/test";

const CREATED = new Date().toISOString();
const RUN = {
  run_id: "run_board1",
  question: "Build me a sales dashboard",
  mode: "quick",
  status: "completed",
  outcome: "success",
  created_at: CREATED,
  snapshot_id: null,
  answer: { answer_id: "ans_1", summary_markdown: "Here is a sales overview with **17.5** in total.", charts: [] },
};
const CHART = {
  chart_id: "chart_1",
  chart_type: "bar",
  title: "Total by region",
  x_field: "region",
  y_fields: ["total"],
  evidence_id: "ev_000000000002",
  rows: [["north", 12.5], ["south", 5]],
  truncated: false,
};
const PROPOSAL = {
  name: "Sales overview",
  cards: [
    { part: "ev_000000000001/total", title: "Total sales", shows: "figure", value: "17.50" },
    { part: "ev_000000000002", title: "Sales by region", shows: "chart", rows: 2, chart: CHART },
    { part: "ev_000000000003", title: "Every order", shows: "table", rows: 40 },
  ],
};

function frame(sequence: number, type: string, payload: Record<string, unknown>): string {
  const evt = { schema_version: 1, event_id: `evt_${sequence}`, sequence, workspace_id: "default", run_id: RUN.run_id, type, occurred_at: CREATED, payload };
  return `id: ${sequence}\nevent: ${type}\ndata: ${JSON.stringify(evt)}\n\n`;
}

async function mockApi(page: Page, sent: unknown[]) {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: [RUN], next_before: null } });
    if (path.endsWith(`/runs/${RUN.run_id}`)) return route.fulfill({ json: RUN });
    if (path.endsWith("/snapshots")) return route.fulfill({ json: { snapshots: [] } });
    if (path.endsWith("/events")) {
      const body = [
        frame(1, "tool.result", { task_id: "t1_analyze", tool: "propose_dashboard", ok: true, dashboard: PROPOSAL }),
        frame(2, "run.finished", { status: "completed", answer_id: "ans_1" }),
      ].join("");
      return route.fulfill({ status: 200, contentType: "text/event-stream", body });
    }
    if (path.endsWith("/dashboards") && method === "POST") {
      sent.push(JSON.parse(route.request().postData() ?? "{}"));
      return route.fulfill({
        status: 201,
        json: { dashboard_id: "dsh_new", name: "Weekly sales", description: "", is_default: false, card_count: 2, created_at: CREATED, updated_at: CREATED, layout: null, layout_version: 1 },
      });
    }
    if (path.endsWith("/dashboards")) return route.fulfill({ json: { dashboards: [] } });
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
}

test("a dashboard the answer laid out is previewed, trimmed, named and created", async ({ page }) => {
  const sent: unknown[] = [];
  await mockApi(page, sent);
  await page.goto(`/ask?run=${RUN.run_id}`);
  const proposal = page.getByRole("region", { name: "Proposed dashboard" });
  await expect(proposal.getByText("Total sales")).toBeVisible();
  await expect(proposal.getByText("17.50")).toBeVisible();
  await expect(proposal.getByRole("img", { name: /total by region, 2 points/ })).toBeVisible();
  await expect(proposal.getByText("Table of 40 rows")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Sources/ })).toHaveCount(0);

  await proposal.getByRole("checkbox", { name: /Every order/ }).uncheck();
  await proposal.getByLabel("Name").fill("Weekly sales");
  await proposal.getByRole("button", { name: "Create dashboard with 2 cards" }).click();

  await expect(page.getByText("Dashboard “Weekly sales” created with 2 cards")).toBeVisible();
  await expect(page.getByRole("link", { name: "Open Weekly sales" })).toHaveAttribute("href", "/dashboard/dsh_new");
  expect(sent).toEqual([
    {
      name: "Weekly sales",
      from_answer: {
        run_id: RUN.run_id,
        cards: [
          { part: "ev_000000000001/total", title: "Total sales" },
          { part: "ev_000000000002", title: "Sales by region" },
        ],
      },
    },
  ]);
});
