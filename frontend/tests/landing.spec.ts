import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("the landing page explains the product without the app shell and leads into the app", async ({ page }) => {
  // Reduced motion shows the page settled straight away, so the test doesn't wait on an animation.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: /Ask your data\.\s*Check every number\./ })).toBeVisible();
  // It stands on its own: the app's sidebar is not drawn around it.
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toHaveCount(0);

  // The hero's figure is the sample data's checked answer, described in full for screen readers.
  await expect(page.getByRole("figure", { name: /Net sales in October, after refunds: ₹3,000, from 4 paid orders and 2 refunds/ })).toBeAttached();

  // The page explains figures in plain words and never shows a query.
  await expect(page.getByText(/\bSELECT\b/)).toHaveCount(0);

  // What a first answer needs is said under the box, before anyone asks.
  await expect(page.getByRole("link", { name: "Add your key" })).toHaveAttribute("href", "/settings#providers");

  // The hero's box is the way in: Enter opens Ask with the question filled in, not sent, and the address cleaned.
  const box = page.getByRole("textbox", { name: "Ask a question about your data" });
  await box.fill("Which customers refunded the most?");
  await box.press("Enter");
  await expect(page).toHaveURL(/\/ask$/);
  await expect(page.getByRole("textbox", { name: "Your question" })).toHaveValue("Which customers refunded the most?");
});

test("the answer preview traces a line of the working to its source rows", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  const preview = page.getByRole("figure", { name: "An answer from the sample data" });
  // The figure is the example data's checked answer (fixtures/inr_acceptance/expected_answers.json).
  await expect(preview.getByText("₹3,000").first()).toBeVisible();
  await expect(preview.getByText("Verified")).toBeVisible();

  const refunds = preview.getByRole("button", { name: /Refunds/ });
  await refunds.click();
  await expect(refunds).toHaveAttribute("aria-pressed", "true");
  await expect(preview.getByRole("status")).toHaveText("2 rows make up Refunds.");

  // Each example question shows its own answer and rows.
  const payouts = preview.getByRole("group", { name: "Example questions" }).getByRole("button", { name: "Payouts" });
  await payouts.click();
  await expect(payouts).toHaveAttribute("aria-pressed", "true");
  await expect(preview.getByText("₹2,600").first()).toBeVisible();
  await expect(preview.getByText("Still in transit, left out")).toBeVisible();
});

test("the landing top bar lists the page's sections and leads to the first steps", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  const bar = page.getByRole("banner");
  await expect(bar.getByRole("link", { name: "Stitch home" })).toBeVisible();

  // A section link scrolls to its section and is then marked as the place being read.
  const faq = bar.getByRole("link", { name: "FAQ" });
  await faq.click();
  await expect(page).toHaveURL(/#faq$/);
  await expect(page.getByRole("heading", { name: "Asked before the first question" })).toBeInViewport();
  await expect(faq).toHaveAttribute("aria-current", "location");

  await bar.getByRole("link", { name: "Get started" }).click();
  await expect(page).toHaveURL(/#start$/);
  await expect(page.getByRole("heading", { name: "Your first answer in three steps" })).toBeInViewport();
  await expect(page.getByRole("link", { name: "Add a key" })).toHaveAttribute("href", "/settings#providers");
});

test("on a phone the landing top bar folds its links into a menu", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 375, height: 740 });
  await page.goto("/");
  const bar = page.getByRole("banner");
  await expect(bar.getByRole("link", { name: "How it works" })).toHaveCount(0);

  const menuButton = bar.getByRole("button", { name: "Menu" });
  await menuButton.click();
  const menu = page.getByRole("navigation", { name: "Menu" });
  await expect(menu.getByRole("link", { name: "Settings" })).toBeVisible();
  await menu.getByRole("link", { name: "How it works" }).click();
  await expect(menu).toHaveCount(0);
  await expect(page).toHaveURL(/#how$/);
  await expect(page.getByRole("heading", { name: "From raw tables to an answer you can check" })).toBeInViewport();

  // Nothing on the page is wider than the phone.
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

for (const theme of ["light", "dark"] as const) {
  test(`the landing page (${theme}) has no serious accessibility violations`, async ({ page }) => {
    await page.addInitScript((t) => localStorage.setItem("stitch.theme", t), theme);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    await expect(page.getByRole("main")).toBeVisible();
    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    const serious = results.violations
      .filter((v) => v.impact === "serious" || v.impact === "critical")
      .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
    expect(serious).toEqual([]);
  });
}

test("the theme button names the theme in force and opens the three choices", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce", colorScheme: "light" });
  await page.goto("/");
  const button = page.getByRole("button", { name: "Theme: System (light)" });
  await button.click();
  const menu = page.getByRole("menu", { name: "Theme" });
  await expect(menu.getByRole("menuitemradio", { name: "System" })).toHaveAttribute("aria-checked", "true");
  await expect(menu.getByRole("menuitemradio", { name: "System" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(menu).toHaveCount(0);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("button", { name: "Theme: Dark" })).toBeFocused();
});
