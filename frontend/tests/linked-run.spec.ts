import { test, expect, type Page } from "@playwright/test";

const at = (minutesAgo: number) => new Date(Date.now() - minutesAgo * 60_000).toISOString();
const RECENT = {
  run_id: "run_recent",
  workspace_id: "default",
  conversation_id: "conv_recent",
  question: "What were sales this week?",
  mode: "quick",
  status: "completed",
  snapshot_id: "s1",
  created_at: at(5),
  answer: { summary_markdown: "Sales this week were 900." },
};
const OLD = {
  ...RECENT,
  run_id: "run_old",
  conversation_id: "conv_old",
  question: "What were refunds last year?",
  created_at: at(60 * 24 * 400),
  answer: { summary_markdown: "Refunds last year were 4,300." },
};

async function mockApi(page: Page) {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: [RECENT], next_before: `${RECENT.created_at}|run_recent` } });
    if (path.endsWith("/runs/run_recent")) return route.fulfill({ json: RECENT });
    if (path.endsWith("/runs/run_old")) return route.fulfill({ json: OLD });
    if (path.endsWith("/providers")) return route.fulfill({ json: { providers: [{ provider_id: "openai", configured: true, key_status: "ready" }], models: [] } });
    if (path.endsWith("/snapshots")) {
      return route.fulfill({
        json: { snapshots: [{ snapshot_id: "s1", source_id: "src", display_name: "Shop data", version: 1, total_rows: 1, tables: ["t"], approved: true, created_at: OLD.created_at }] },
      });
    }
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [] } });
    return route.fulfill({ status: 404, json: { detail: "Run not found" } });
  });
}

test("a link to a question older than the first page opens it", async ({ page }) => {
  await mockApi(page);
  await page.goto("/ask?run=run_old");
  await expect(page.getByText("Refunds last year were 4,300.")).toBeVisible();
});

test("a link to a deleted question says so instead of showing an empty page", async ({ page }) => {
  await mockApi(page);
  await page.goto("/ask?run=run_deleted");
  await expect(page.getByRole("status").filter({ hasText: "That question isn't in this workspace's history" })).toBeVisible();
});
