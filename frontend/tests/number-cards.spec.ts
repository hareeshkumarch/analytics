import { expect, test, type Page } from "@playwright/test";
import { idAfter } from "./text";

const now = new Date().toISOString();
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const TREND = {
  grain: "month",
  evidence_id: "ev_cccccccccccc",
  points: MONTHS.map((month, i) => ({
    start: `2026-${String(i + 1).padStart(2, "0")}-01`, label: `${month} 2026`, value: 4000 + i * 100, text: `₹${(4000 + i * 100).toLocaleString("en-US")}`,
    current: i === 11, partial: i === 11,
  })),
};
const KPI = {
  label: "Net sales", text: "₹5,100", start: "2026-12-01", end: "2026-12-20", period: "1–20 Dec 2026", so_far: true, evidence_id: "ev_aaaaaaaaaaaa",
  is_change: false, polarity: "higher_is_better", compare: "previous_period", answer_compared: false, note: null as string | null,
  previous: { text: "₹4,550", start: "2026-11-01", end: "2026-11-20", period: "1–20 Nov 2026", evidence_id: "ev_bbbbbbbbbbbb" },
  change: { direction: "up", text: "12.1%", difference: "+₹550", tone: "good" },
  summary: "Up 12.1% from ₹4,550, 1–20 Dec 2026 so far compared with 1–20 Nov 2026.", trend: TREND,
};
const LAST_YEAR = {
  ...KPI, compare: "previous_year", summary: "Down 15% from ₹6,000, 1–20 Dec 2026 so far compared with 1–20 Dec 2025.",
  previous: { text: "₹6,000", start: "2025-12-01", end: "2025-12-20", period: "1–20 Dec 2025", evidence_id: "ev_bbbbbbbbbbbb" },
  change: { direction: "down", text: "15%", difference: "-₹900", tone: "bad" },
};

async function mockApi(page: Page, kpi: object = KPI) {
  const sent: { method: string; path: string; body: unknown }[] = [];
  const result = {
    card_id: "card_1", result_id: "cres_1", trigger: "pin", snapshot_id: "snap_1", executed_at: now, duration_ms: 9, result_hash: "h1", kpi,
    headline: { label: "Net sales", detail: "", text: "₹5,100", value: 5100, percent: false, change: false, evidence_id: "ev_aaaaaaaaaaaa" },
    figures: [], charts: [], tables: [], notes: [],
    periods: [{ role: "current", label: "this month so far", text: "1–20 Dec 2026", start: "2026-12-01", end: "2026-12-20" }],
  };
  const card = { card_id: "card_1", repeatable: true, dates: { mode: "rolling", can_roll: true }, compare: null, error: null, result };
  const pin = {
    pin_id: "pin_1", title: "Sales this month", question_text: "What are net sales this month so far?", run_id: "run_1", version: 1, created_at: now, card,
    shown_run: { run_id: "run_1", snapshot_id: "snap_1", status: "completed", created_at: now, answer: { summary_markdown: "Net sales so far this month are **₹5,100**." } },
    snapshot: { snapshot_id: "snap_1", source_id: "src_1", version: 1, total_rows: 240, tables: ["orders"], approved: true, created_at: now }, newer_version: null,
  };
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "PATCH" && path.endsWith("/cards/card_1")) {
      const body = JSON.parse(request.postData() || "null");
      sent.push({ method: "PATCH", path, body });
      Object.assign(card, { compare: body.compare, result: { ...result, result_id: "cres_2", trigger: "edit", kpi: LAST_YEAR } });
      return route.fulfill({ json: card });
    }
    const evidence = idAfter(path, "/evidence/");
    if (evidence) {
      const purpose = evidence === TREND.evidence_id ? "Net sales by month" : "Net sales, 1–20 Nov 2026";
      return route.fulfill({
        json: { evidence_id: evidence, operation: "aggregate", purpose, sql: "SELECT 1", columns: ["net_sales"], rows: [[4550]], row_count: 1, truncated: false, snapshot_id: "snap_1", query_ir_hash: "q", result_hash: "r" },
      });
    }
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [pin] } });
    if (path.endsWith("/health")) return route.fulfill({ json: { status: "ok" } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  await page.goto("/dashboard");
  return { sent, card: page.getByRole("listitem").filter({ hasText: "Sales this month" }) };
}

test("a number card shows its change, both ranges and its trend", async ({ page }) => {
  const { card } = await mockApi(page);
  const change = card.getByText("12.1%").locator("..");
  await expect(change).toHaveText("Up 12.1% better than ₹4,550");
  await expect(change).toHaveAttribute("title", KPI.summary);
  await expect(card.getByText("Net sales · 1–20 Dec 2026 so far, compared with 1–20 Nov 2026")).toBeVisible();

  const trend = card.getByRole("img", { name: "Net sales by month, Jan 2026 – Dec 2026. Lowest: ₹4,000 in Jan 2026. Highest: ₹5,100 in Dec 2026." });
  const box = (await trend.boundingBox())!;
  await expect(trend.locator(".recharts-line").first()).toBeVisible();
  await page.mouse.move(box.x + box.width - 7, box.y + box.height / 2);
  await expect(trend.getByText("Dec 2026 so far")).toBeVisible();
  await expect(trend.getByText("Net sales: ₹5,100")).toBeVisible();
});

test("the earlier figure and the trend open their queries", async ({ page }) => {
  const { card } = await mockApi(page);
  await card.getByRole("button", { name: "₹4,550, Net sales · 1–20 Nov 2026" }).click();
  await expect(page.getByRole("dialog").getByText("Net sales · 1–20 Nov 2026: ₹4,550")).toBeVisible();
  await page.keyboard.press("Escape");
  await card.getByRole("button", { name: "By month, Jan 2026 – Dec 2026" }).click();
  await expect(page.getByRole("dialog").getByRole("heading", { name: "Net sales by month" })).toBeVisible();
});

test("a card can be compared with another period", async ({ page }) => {
  const { sent, card } = await mockApi(page);
  await card.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: "Compare with…" }).click();
  const form = card.getByRole("form", { name: "Comparison for Sales this month" });
  await form.getByRole("combobox").click();
  await expect(page.getByRole("option", { name: "The dates in the answer" })).toHaveCount(0);
  await page.getByRole("option", { name: "Dates I choose" }).click();
  await form.getByLabel("First day").fill("2026-11-25");
  await form.getByRole("button", { name: "Save" }).click();
  await expect(form.getByRole("alert")).toHaveText("The first day comes after the last.");
  expect(sent).toEqual([]);

  await form.getByRole("combobox").click();
  await page.getByRole("option", { name: "A year earlier" }).click();
  await form.getByRole("button", { name: "Save" }).click();
  await expect(card.getByText("15%").locator("..")).toHaveText("Down 15% worse than ₹6,000");
  await expect(form).toHaveCount(0);
  expect(sent.map((s) => s.body)).toEqual([{ compare: { mode: "previous_year" } }]);
});

test("a figure with nothing before it, or no fair comparison, says so", async ({ page }) => {
  const first = {
    ...KPI, previous: { ...KPI.previous, text: "₹0" }, change: { direction: "new", text: "", difference: "+₹5,100", tone: "neutral" }, trend: null,
  };
  const { card } = await mockApi(page, first);
  await expect(card.getByText("New", { exact: true }).locator("..")).toHaveText("New up from ₹0");
  await page.unrouteAll();
  const late = { ...KPI, previous: null, change: null, trend: null, note: "The data starts on 10 Nov 2026, too late to compare with 1–20 Nov 2026." };
  const { card: without } = await mockApi(page, late);
  await expect(without.getByText(late.note)).toBeVisible();
  await expect(without.getByText("better than")).toHaveCount(0);
  await expect(without.getByText("worse than")).toHaveCount(0);
});
