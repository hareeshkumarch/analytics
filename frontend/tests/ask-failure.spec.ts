import { test, expect } from "@playwright/test";

const RUN = {
  run_id: "run_fail",
  workspace_id: "default",
  conversation_id: "conv_fail",
  question: "Which marketing channel brought the most revenue?",
  mode: "quick",
  status: "failed",
  outcome: null,
  error: "The data has no marketing channel column, so this can't be answered from Shop data.",
  snapshot_id: "s1",
  created_at: new Date().toISOString(),
  answer: null,
};

test("a question the data can't answer is told plainly, with a way to ask again in the same thread", async ({ page }) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: [RUN], next_before: null } });
    if (path.endsWith("/runs/run_fail")) return route.fulfill({ json: RUN });
    if (path.endsWith("/providers")) return route.fulfill({ json: { providers: [{ provider_id: "openai", configured: true, key_status: "ready" }], models: [] } });
    if (path.endsWith("/snapshots")) {
      return route.fulfill({
        json: { snapshots: [{ snapshot_id: "s1", source_id: "src", display_name: "Shop data", version: 1, total_rows: 1, tables: ["t"], approved: true, created_at: RUN.created_at }] },
      });
    }
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  await page.goto("/ask?run=run_fail");

  const card = page.getByRole("status").filter({ hasText: "This data can't answer that" });
  await expect(card).toContainText("no marketing channel column");
  await expect(page.getByText("Not answered").first()).toBeVisible();
  await expect(card.getByRole("button", { name: "Retry question" })).toHaveCount(0);
  await expect(card.getByRole("link", { name: /What's in Shop data/ })).toHaveAttribute("href", /dataset=s1&tab=profile/);

  // The box under the thread stays in this conversation instead of starting a new one.
  await card.getByRole("button", { name: "Ask differently" }).click();
  const box = page.getByLabel("Ask a follow-up");
  await expect(box).toBeFocused();
  await expect(box).toHaveAttribute("placeholder", "Ask differently…");
});
