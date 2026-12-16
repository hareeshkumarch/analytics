import { test, expect, type Page } from "@playwright/test";

test("navigates the main views in journey order", async ({ page }) => {
  await page.goto("/ask");
  await expect(page.getByRole("heading", { name: "What would you like to know?" })).toBeVisible();
  const deep = page.getByRole("radiogroup", { name: "Run mode" }).getByRole("radio", { name: "Deep" });
  await deep.click();
  await expect(deep).toHaveAttribute("aria-checked", "true");

  const nav = page.getByRole("navigation", { name: "Primary Navigation" }).first();
  await nav.getByRole("link", { name: "Data" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Data" })).toBeVisible();
  await nav.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Dashboard" })).toBeVisible();
  await nav.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
});

/** A server that is up, with nothing in it yet: these tests check the pages, not the API. */
async function emptyServer(page: Page) {
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/health") || path.endsWith("/ready")) return route.fulfill({ json: { status: "ok" } });
    if (path.endsWith("/snapshots")) return route.fulfill({ json: { snapshots: [] } });
    if (path.endsWith("/usage")) return route.fulfill({ json: { runs: [], run_count: 0, matched_count: 0, models: [], tools: [], buckets: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
}

test("connector catalog search, category filter and selection", async ({ page }) => {
  await emptyServer(page);
  await page.goto("/data");
  // The main ways in come first; every other source waits under "More sources".
  const main = page.getByRole("list", { name: "Main ways to add data" });
  await expect(main.getByRole("button", { name: /Upload a file/ })).toBeVisible();
  await expect(main.getByRole("button", { name: /Google Sheets/ })).toBeVisible();
  // With no data yet, the sample is the third main way in.
  await expect(main.getByRole("button", { name: /Try sample data/ })).toBeVisible();
  await expect(page.getByRole("list", { name: "Connectors" })).toHaveCount(0);
  const more = page.getByRole("button", { name: /More sources/ });
  await more.click();
  const catalog = page.getByRole("list", { name: "Connectors" });

  await page.getByRole("searchbox", { name: "Search connectors" }).fill("stripe");
  await expect(catalog.getByRole("button")).toHaveCount(1);
  await catalog.getByRole("button", { name: /Stripe/ }).click();
  await expect(page.getByRole("heading", { name: "Stripe" })).toBeVisible();
  await page.getByRole("button", { name: "Change source" }).click();

  await more.click();
  await page.getByRole("group", { name: "Connector category" }).getByRole("button", { name: /Databases/ }).click();
  await expect(catalog.getByRole("button", { name: /PostgreSQL/ }).first()).toBeVisible();
  await expect(catalog.getByRole("button", { name: /Upload a file/ })).toHaveCount(0);

  // One Google Sheets choice; a private sheet is a link away from it.
  await main.getByRole("button", { name: /Google Sheets/ }).click();
  await page.getByRole("button", { name: /Sheet is private/ }).click();
  await expect(page.getByRole("heading", { name: "Google Sheets (private)" })).toBeVisible();
  await page.getByRole("button", { name: /Use the link instead/ }).click();
  await expect(page.getByRole("heading", { name: "Google Sheets", exact: true })).toBeVisible();
});

test("unknown pages show a way back", async ({ page }) => {
  await page.goto("/does-not-exist");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
  await page.getByRole("link", { name: "Go to Ask" }).click();
  await expect(page).toHaveURL(/\/ask/);
});

test("usage filters survive a reload through the URL", async ({ page }) => {
  await emptyServer(page);
  await page.goto("/usage");
  const windows = page.getByRole("group", { name: "Time window" });
  await windows.getByRole("button", { name: "30 days" }).click();
  await expect(page).toHaveURL(/window=30d/);
  await page.reload();
  await expect(page.getByRole("group", { name: "Time window" }).getByRole("button", { name: "30 days" })).toHaveAttribute("aria-pressed", "true");
});

test("run mode radiogroup moves selection with arrow keys", async ({ page }) => {
  await page.goto("/ask");
  const group = page.getByRole("radiogroup", { name: "Run mode" });
  const quick = group.getByRole("radio", { name: "Quick" });
  await expect(quick).toHaveAttribute("aria-checked", "true");
  await quick.focus();
  await page.keyboard.press("ArrowRight");
  const deep = group.getByRole("radio", { name: "Deep" });
  await expect(deep).toHaveAttribute("aria-checked", "true");
  await expect(deep).toBeFocused();
  await expect(quick).toHaveAttribute("tabindex", "-1");
});
