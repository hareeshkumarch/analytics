import { test, expect } from "@playwright/test";

const at = (minutesAgo: number) => new Date(Date.now() - minutesAgo * 60_000).toISOString();
const FIRST = {
  run_id: "run_first",
  workspace_id: "default",
  conversation_id: "conv_1",
  question: "What were sales in October?",
  mode: "quick",
  status: "completed",
  snapshot_id: "s1",
  created_at: at(10),
  answer: { summary_markdown: "October sales were 1,200." },
};
const FAILED = {
  ...FIRST,
  run_id: "run_failed",
  question: "And by region?",
  status: "failed",
  error: "OpenAI did not answer within 60 seconds",
  error_code: "provider_timeout",
  created_at: at(5),
  answer: null,
};

test("retrying a failed follow-up keeps it in the same conversation", async ({ page }) => {
  const created: Record<string, unknown>[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/runs") && request.method() === "POST") {
      created.push(request.postDataJSON());
      return route.fulfill({ status: 202, json: { run_id: "run_retry", status: "queued" } });
    }
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: [FAILED, FIRST], next_before: null } });
    if (path.endsWith("/runs/run_failed")) return route.fulfill({ json: FAILED });
    if (path.endsWith("/runs/run_first")) return route.fulfill({ json: FIRST });
    if (path.endsWith("/providers")) return route.fulfill({ json: { providers: [{ provider_id: "openai", configured: true, key_status: "ready" }], models: [] } });
    if (path.endsWith("/snapshots")) {
      return route.fulfill({
        json: { snapshots: [{ snapshot_id: "s1", source_id: "src", display_name: "Shop data", version: 1, total_rows: 1, tables: ["t"], approved: true, created_at: FIRST.created_at }] },
      });
    }
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  await page.goto("/ask?run=run_failed");

  await page.getByRole("button", { name: "Retry question" }).click();
  await expect.poll(() => created.length).toBe(1);
  expect(created[0]).toMatchObject({ question: "And by region?", follow_up_of: "run_first" });
});
