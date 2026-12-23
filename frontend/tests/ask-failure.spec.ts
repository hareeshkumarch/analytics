import { test, expect, type Page } from "@playwright/test";

const RUN = {
  run_id: "run_1",
  workspace_id: "default",
  conversation_id: "conv_1",
  question: "Which marketing channel brought the most revenue?",
  mode: "quick",
  status: "failed",
  outcome: null,
  error: null as string | null,
  error_code: null as string | null,
  snapshot_id: "s1",
  created_at: new Date().toISOString(),
  answer: null as Record<string, unknown> | null,
};

async function openRun(page: Page, run: typeof RUN) {
  const asked: Record<string, unknown>[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/runs") && request.method() === "POST") {
      asked.push(request.postDataJSON());
      return route.fulfill({ status: 202, json: { run_id: "run_again", status: "queued" } });
    }
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: [run], next_before: null } });
    if (path.endsWith("/runs/run_1")) return route.fulfill({ json: run });
    if (path.endsWith("/providers")) return route.fulfill({ json: { providers: [{ provider_id: "openai", configured: true, key_status: "ready" }], models: [] } });
    if (path.endsWith("/snapshots")) {
      return route.fulfill({
        json: { snapshots: [{ snapshot_id: "s1", source_id: "src", display_name: "Shop data", version: 1, total_rows: 1, tables: ["t"], approved: true, created_at: RUN.created_at }] },
      });
    }
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  await page.goto("/ask?run=run_1");
  return asked;
}

test("a refused key is told as a refused key, with the way to fix it and to ask again", async ({ page }) => {
  const asked = await openRun(page, { ...RUN, error: "OpenAI refused the API key (HTTP 401)", error_code: "key_refused" });

  const notice = page.getByRole("status").filter({ hasText: "The AI provider refused the key" });
  await expect(notice).toContainText("OpenAI refused the API key (HTTP 401)");
  await expect(notice).toContainText("Nothing is wrong with your question or your data.");
  await expect(page.getByText("Needs setup").first()).toBeVisible();
  await expect(notice.getByRole("link", { name: "Open Settings" })).toHaveAttribute("href", "/settings#providers");
  await expect(page.getByRole("link", { name: "What's in Shop data" })).toHaveCount(0);

  await notice.getByRole("button", { name: "Retry question" }).click();
  await expect.poll(() => asked.length).toBe(1);
  expect(asked[0]).toMatchObject({ question: RUN.question, mode: "quick" });
});

test("a model that declines leaves the question open to be asked another way in the same thread", async ({ page }) => {
  await openRun(page, { ...RUN, error: "gpt-6.1-sol declined to answer this request", error_code: "model_refused" });

  const notice = page.getByRole("status").filter({ hasText: "The AI model declined to answer" });
  await expect(page.getByText("Not answered").first()).toBeVisible();
  await expect(notice.getByRole("button", { name: "Retry question" })).toHaveCount(0);
  await notice.getByRole("button", { name: "Ask differently" }).click();
  const box = page.getByLabel("Ask a follow-up");
  await expect(box).toBeFocused();
  await expect(box).toHaveAttribute("placeholder", "Ask differently…");
});

test("an investigation over its limit can be asked again in Quick mode", async ({ page }) => {
  const asked = await openRun(page, {
    ...RUN,
    mode: "deep",
    error: "The question would cost more than the limit of $0.5 for one question.",
    error_code: "spending_limit",
  });

  const notice = page.getByRole("status").filter({ hasText: "This question hit the spending limit" });
  await expect(notice.getByRole("link", { name: "Spending limit" })).toHaveAttribute("href", "/settings#answers");
  await notice.getByRole("button", { name: "Ask again in Quick mode" }).click();
  await expect.poll(() => asked.length).toBe(1);
  expect(asked[0]).toMatchObject({ question: RUN.question, mode: "quick" });
});

test("only an answer that says the data falls short points to what is in the data", async ({ page }) => {
  await openRun(page, {
    ...RUN,
    status: "completed",
    answer: {
      summary_markdown: "Shop data has no marketing channel column, so revenue can't be split by channel.",
      outcome: "insufficient_data",
      criteria: [],
      limitations: [],
      follow_ups: [],
      charts: [],
    },
  });

  await expect(page.getByText("no marketing channel column")).toBeVisible();
  await expect(page.getByText("Not enough data").first()).toBeVisible();
  await expect.poll(() => page.getByRole("link", { name: "What's in Shop data" }).getAttribute("href")).toContain("dataset=s1&tab=profile");
});
