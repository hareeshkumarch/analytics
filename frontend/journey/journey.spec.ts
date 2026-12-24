import { test, expect, type Page } from "@playwright/test";

const FOLDER = process.env.JOURNEY_FOLDER ?? "/tmp/stitch-journey";
const WAREHOUSE = `${FOLDER}/trap_warehouse.duckdb`;
const OWNER = { email: "owner@example.com", password: "a long enough passphrase" };
const VIEWER = { email: "viewer@example.com", password: "another long passphrase" };
const FIRST = "What was revenue from completed orders by channel in 2025?";
const FOLLOW_UP = "Only the web channel now, by quarter.";
const SIZES = { desktop: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
const ANSWER_SECONDS = 90_000;

test.describe.configure({ mode: "serial" });

function camera(page: Page, size: keyof typeof SIZES) {
  let step = 0;
  return async (name: string) => {
    step += 1;
    await page.screenshot({ path: `test-results/journey/${size}/${String(step).padStart(2, "0")}-${name}.png`, fullPage: true });
  };
}

async function signIn(page: Page, who: { email: string; password: string }, first = false) {
  await page.goto("/data");
  await expect(page).toHaveURL((url) => url.pathname === "/signin");
  await expect(page.getByRole("heading", { name: first ? "Create the first account" : "Sign in" })).toBeVisible();
  await page.getByLabel("Email").fill(who.email);
  await page.getByLabel("Password").fill(who.password);
  await page.getByRole("button", { name: first ? "Create account" : "Sign in" }).click();
  await expect(page).toHaveURL((url) => url.pathname === "/data");
}

async function importWarehouse(page: Page, again: boolean) {
  if (again) await page.getByRole("button", { name: "Add data" }).click();
  await page.getByRole("list", { name: "Main ways to add data" }).getByRole("button", { name: /Upload a file/ }).click();
  await page.locator('input[type="file"]').setInputFiles(WAREHOUSE);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: /^Import \d+ tables?$/ }).click();
  await page.getByRole("button", { name: "Approve definitions" }).click();
  await expect(page.getByText("Approved", { exact: true }).first()).toBeVisible();
}

async function ask(page: Page, box: string, question: string, answers: number) {
  const field = page.getByRole("textbox", { name: box });
  await field.fill(question);
  await field.press("Enter");
  await expect(page.getByRole("button", { name: /Pin to Dashboard|Pinned/ })).toHaveCount(answers, { timeout: ANSWER_SECONDS });
}

async function walk(page: Page, size: keyof typeof SIZES, first: boolean) {
  const shot = camera(page, size);
  await page.setViewportSize(SIZES[size]);
  await signIn(page, OWNER, first);
  await shot("data-empty");
  await importWarehouse(page, !first);
  await shot("data-approved");

  await page.goto("/ask");
  await shot("ask-empty");
  await ask(page, "Your question", FIRST, 1);
  await shot("answer");
  await ask(page, "Ask a follow-up", FOLLOW_UP, 2);
  await shot("follow-up");

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "More" }).last().click();
  await page.getByRole("menuitem", { name: "Export as web page (HTML)" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.html$/);

  await page.getByRole("button", { name: "Pin to Dashboard" }).last().click();
  await expect(page.getByText(/Pinned · open/)).toBeVisible();
  await shot("pinned");
  await page.getByText(/Pinned · open/).click();
  await expect(page).toHaveURL((url) => url.pathname.startsWith("/dashboard"));
  await shot("dashboard");

  await page.getByRole("button", { name: "Edit layout" }).click();
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByRole("menuitem", { name: "Text card" }).click();
  await page.getByLabel("Text", { exact: true }).fill(`## Read on ${size}\n\nWeb revenue by quarter.`);
  await page.getByRole("button", { name: "Add text card" }).click();
  await page.getByRole("button", { name: "Save layout" }).click();
  await expect(page.getByRole("button", { name: "Edit layout" })).toBeVisible();
  await shot("dashboard-edited");

  await page.goto("/settings");
  await shot("settings");
}

test("a new owner signs up, imports, asks, follows up, exports, pins and edits on a desktop", async ({ page }) => {
  await walk(page, "desktop", true);
  const people = page.getByRole("region", { name: "People" });
  await people.getByLabel("Email").fill(VIEWER.email);
  await people.getByLabel("First password").fill(VIEWER.password);
  await people.getByRole("button", { name: "Add person" }).click();
  await expect(people.getByText(VIEWER.email, { exact: true })).toBeVisible();
  await camera(page, "desktop")("people");
});

test("the owner does it all again on a phone", async ({ page }) => {
  await walk(page, "phone", false);
});

test("a viewer opens the dashboard and can't change data or layout", async ({ page }) => {
  const shot = camera(page, "phone");
  await page.setViewportSize(SIZES.phone);
  await signIn(page, VIEWER);
  await expect(page.getByRole("button", { name: "Add data" })).toHaveCount(0);
  await shot("viewer-data");
  await page.goto("/dashboard");
  await shot("viewer-dashboards");
  await page.getByRole("link").filter({ hasText: /Dashboard/ }).first().click();
  await expect(page.getByRole("button", { name: "Edit layout" })).toHaveCount(0);
  await shot("viewer-dashboard");
});
