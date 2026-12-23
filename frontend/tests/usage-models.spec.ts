import { test, expect } from "@playwright/test";

const model = (provider_id: string, model_id: string, calls: number, cost: string) => ({
  provider_id,
  model_id,
  calls,
  unsettled_calls: 0,
  total_tokens: calls * 1000,
  total_cost_usd: cost,
  cost_unknown: false,
  avg_latency_ms: 1200,
});

test("usage breaks model calls down by model and filters by provider", async ({ page }) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/usage")) {
      return route.fulfill({
        json: {
          workspace_id: "default",
          run_count: 1,
          runs: [{ run_id: "run_1", used_attempts: 6, total_tokens: 6000, total_cost_usd: "0.50", incomplete: false, mode: "quick", status: "completed", created_at: new Date().toISOString(), question: "Fees?" }],
          models: [model("openai", "gpt-x", 4, "0.40"), model("anthropic", "claude-y", 2, "0.10")],
        },
      });
    }
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  await page.goto("/usage");
  const section = page.getByRole("region", { name: "By model" });
  await expect(section.getByRole("row")).toHaveCount(3);
  await expect(section.getByRole("cell", { name: "gpt-x" })).toBeVisible();
  await expect(section.getByText("1.2 s").first()).toBeVisible();
  await section.getByRole("combobox", { name: "Provider" }).click();
  await page.getByRole("option", { name: "Anthropic" }).click();
  await expect(section.getByRole("row")).toHaveCount(2);
  await expect(page).toHaveURL((url) => url.searchParams.get("provider") === "anthropic");
});

test("on a phone, the stacked questions table sorts from a visible select and leaves no invisible Tab stops", async ({ page }) => {
  const sorts: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/usage")) {
      sorts.push(`${url.searchParams.get("sort")} ${url.searchParams.get("order")}`);
      return route.fulfill({
        json: {
          workspace_id: "default",
          run_count: 2,
          runs: ["Fees?", "Refunds?"].map((question, i) => ({ run_id: `run_${i}`, used_attempts: 2, total_tokens: 900, total_cost_usd: "0.20", incomplete: false, mode: "quick", status: "completed", created_at: new Date().toISOString(), question })),
          models: [model("openai", "gpt-x", 4, "0.40")],
        },
      });
    }
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/usage");
  await expect(page.getByRole("link", { name: "Refunds?" })).toBeVisible();

  for (let i = 0; i < 40; i++) {
    await page.keyboard.press("Tab");
    const shown = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return true;
      const r = el.getBoundingClientRect();
      const hit = r.width && r.height ? document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) : null;
      return !!hit && (el.contains(hit) || hit.contains(el));
    });
    expect(shown, `Tab stop ${i + 1} is on screen`).toBe(true);
  }

  await page.getByRole("combobox", { name: "Sort questions asked by" }).click();
  await page.getByRole("option", { name: "Cost" }).click();
  await expect.poll(() => sorts.at(-1)).toBe("cost desc");
  await page.getByRole("button", { name: "switch to ascending" }).click();
  await expect.poll(() => sorts.at(-1)).toBe("cost asc");
});
