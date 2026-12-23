import { expect, test, type Page } from "@playwright/test";
import { idAfter } from "./text";

const now = new Date().toISOString();
const SNAPSHOT = { snapshot_id: "snap_1", source_id: "src_1", version: 1, total_rows: 240, tables: ["orders"], approved: true, created_at: now };
const NEWEST = { ...SNAPSHOT, snapshot_id: "snap_2", version: 2 };
const NOVEMBER = { role: "current", label: "last month", text: "Nov 2026", start: "2026-11-01", end: "2026-11-30" };
const REFUSED = "Couldn't re-run: column `amount` is no longer in `orders`.";

const figure = (label: string, text: string, evidence: string, changes = {}) => ({
  label, detail: "", text, value: 1, percent: false, change: false, evidence_id: evidence, ...changes,
});
const result = (changes = {}) => ({
  card_id: "card_1", result_id: "cres_1", trigger: "pin", snapshot_id: "snap_1", executed_at: now, duration_ms: 9, result_hash: "h1",
  headline: figure("Net sales", "₹2,400", "ev_aaaaaaaaaaaa"), figures: [], charts: [], tables: [], periods: [NOVEMBER], notes: [], ...changes,
});
const RERUN = result({
  result_id: "cres_2", trigger: "manual", snapshot_id: "snap_2",
  headline: figure("Net sales", "₹4,800", "ev_bbbbbbbbbbbb"),
  figures: [figure("Change", "+100.0%", "ev_cccccccccccc", { detail: "vs the month before", percent: true, change: true })],
});
const EVIDENCE: Record<string, object> = {
  ev_bbbbbbbbbbbb: { operation: "compare_periods", purpose: "Net sales last month", sql: "SELECT SUM(amount) FROM orders", columns: ["current_value", "previous_value"], rows: [[4800, 2400]] },
  ev_cccccccccccc: {
    operation: "calculate:percent_change", purpose: "Change against the month before", sql: "percent_change(a, b)", columns: ["result"], rows: [["100"]],
    inputs: [
      { evidence_id: "ev_bbbbbbbbbbbb", row: 0, column: "current_value", value: "4800" },
      { evidence_id: "ev_bbbbbbbbbbbb", row: 0, column: "previous_value", value: "2400" },
    ],
  },
};

async function mockApi(page: Page, options: { refuses?: boolean } = {}) {
  const sent: { method: string; path: string; body: unknown }[] = [];
  const card = {
    card_id: "card_1", repeatable: true, dates: { mode: "rolling", can_roll: true }, error: null as string | null, result: result(),
  };
  const pin = {
    pin_id: "pin_1", title: "Net sales last month", question_text: "What were net sales last month?", run_id: "run_1", version: 1, created_at: now, card,
    latest_run_id: null as string | null, latest_run_status: null as string | null,
    shown_run: { run_id: "run_1", snapshot_id: "snap_1", status: "completed", created_at: now, answer: { summary_markdown: "Net sales were **₹2,400** in the pinned answer." } },
    snapshot: SNAPSHOT, newer_version: 2 as number | null,
  };
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() !== "GET") {
      const body = JSON.parse(request.postData() || "null");
      sent.push({ method: request.method(), path, body });
      if (path.endsWith("/refresh") && body?.ask_again) {
        Object.assign(pin, { latest_run_id: "run_2", latest_run_status: "running" });
        return route.fulfill({ status: 202, json: { pin_id: "pin_1", refresh_run_id: "run_2", status: "queued", already_running: false } });
      }
      if (path.endsWith("/refresh") && options.refuses) {
        card.error = REFUSED;
        return route.fulfill({ status: 409, json: { code: "card_refused", message: REFUSED } });
      }
      if (path.endsWith("/refresh")) {
        card.result = RERUN;
        Object.assign(pin, { snapshot: NEWEST, newer_version: null });
        return route.fulfill({ status: 202, json: { pin_id: "pin_1", refresh_run_id: null, status: "completed", already_running: false } });
      }
      if (path.endsWith("/cards/card_1")) {
        card.dates.mode = body.dates;
        return route.fulfill({ json: card });
      }
    }
    const evidence = idAfter(path, "/cards/card_1/results/cres_2/evidence/");
    if (evidence) return route.fulfill({ json: { evidence_id: evidence, row_count: 1, truncated: false, snapshot_id: "snap_2", query_ir_hash: "q", result_hash: "r", ...EVIDENCE[evidence] } });
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [pin] } });
    if (path.endsWith("/health")) return route.fulfill({ json: { status: "ok" } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  await page.goto("/dashboard");
  return { sent, card: page.getByRole("listitem").filter({ hasText: "Net sales last month" }) };
}

test("Re-run replaces a card's figures at once, without asking the AI", async ({ page }) => {
  const { sent, card } = await mockApi(page);
  await expect(card.getByText("Net sales were ₹2,400 in the pinned answer.")).toBeVisible();
  await card.getByRole("button", { name: "Re-run on new data" }).click();

  await expect(card.getByRole("button", { name: "₹4,800, Net sales · Nov 2026" })).toBeVisible();
  await expect(card.getByText("Change vs the month before")).toBeVisible();
  await expect(card.getByText("Updating")).toHaveCount(0);
  await expect(card.getByText("Newer data available")).toHaveCount(0);
  await expect(page.getByText("Planning")).toHaveCount(0);
  expect(sent.map((s) => [s.path.split("/").slice(-3).join("/"), s.body])).toEqual([["pins/pin_1/refresh", { ask_again: false }]]);
  // The older sentence stays, dated and folded away, so it can't be read as current.
  const written = card.getByText("Net sales were ₹2,400 in the pinned answer.");
  await expect(written).toBeHidden();
  await card.getByText("What the answer said on").click();
  await expect(written).toBeVisible();
});

test("every figure on a re-run card opens its query and rows", async ({ page }) => {
  const { card } = await mockApi(page);
  await card.getByRole("button", { name: "Re-run on new data" }).click();
  await card.getByRole("button", { name: "+100.0%" }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Change vs the month before: +100.0%")).toBeVisible();
  await expect(drawer.getByText("Previous value 2,400")).toBeVisible();
  await drawer.getByRole("button", { name: "Show its query and rows" }).first().click();
  await drawer.getByText("How it was calculated (SQL)").click();
  await expect(drawer.getByText("SELECT SUM(amount) FROM orders")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(card.getByRole("button", { name: "+100.0%" })).toBeFocused();
});

test("a card that can't re-run says why and offers to ask again", async ({ page }) => {
  const { sent, card } = await mockApi(page, { refuses: true });
  await card.getByRole("button", { name: "Re-run on new data" }).click();
  await expect(card.getByText(REFUSED)).toBeVisible();
  await expect(page.getByText(REFUSED)).toHaveCount(1);
  await expect(card.getByText("₹2,400", { exact: true })).toBeVisible();
  await card.getByRole("button", { name: "Ask again" }).click();
  await expect(card.getByText("Updating")).toBeVisible();
  expect(sent.at(-1)?.body).toEqual({ ask_again: true });
});

test("a card's dates can be held or follow the calendar", async ({ page }) => {
  const { sent, card } = await mockApi(page);
  await card.getByRole("button", { name: "More actions" }).click();
  const follow = page.getByRole("menuitemcheckbox", { name: "Dates follow the calendar" });
  await expect(follow).toHaveAttribute("aria-checked", "true");
  await follow.click();
  await expect(card.getByText("Fixed dates")).toBeVisible();
  expect(sent.at(-1)).toMatchObject({ method: "PATCH", body: { dates: "fixed" } });
});
