import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("the landing page explains the product without the app shell and leads into the app", async ({ page }) => {
  // Reduced motion shows the page settled straight away, so the test doesn't wait on an animation.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: /Ask your data\.\s*Check every number\./ })).toBeVisible();
  // It stands on its own: the app's sidebar is not drawn around it.
  await expect(page.getByRole("complementary", { name: "Workspace Navigation" })).toHaveCount(0);

  // The page explains figures in plain words and never shows a query.
  await expect(page.getByText(/\bSELECT\b/)).toHaveCount(0);

  // The centrepiece is an interactive drawing with real controls: a button that pulls the answer apart, and
  // example questions that each gather it into their own answer.
  const scatter = page.getByRole("button", { name: "Scatter into rows" });
  await expect(scatter).toBeVisible();
  await scatter.click();
  await expect(page.getByRole("button", { name: "Gather the answer" })).toBeVisible();
  const refunds = page.getByRole("group", { name: "Example questions" }).getByRole("button", { name: /refund rate/ });
  await refunds.click();
  await expect(refunds).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "Scatter into rows" })).toBeVisible();
  await expect(page.getByRole("status")).toHaveText("Refund rate in September: 3.1%.");

  await page.getByRole("link", { name: "Ask a question", exact: true }).click();
  await expect(page).toHaveURL(/\/ask$/);
});

test("the landing top bar lists the page's sections and opens the product's pages", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  const bar = page.getByRole("banner");
  await expect(bar.getByRole("link", { name: "Ledgerline home" })).toBeVisible();

  // A section link scrolls to its section and is then marked as the place being read.
  const faq = bar.getByRole("link", { name: "FAQ" });
  await faq.click();
  await expect(page).toHaveURL(/#faq$/);
  await expect(page.getByRole("heading", { name: "Asked before the first question" })).toBeInViewport();
  await expect(faq).toHaveAttribute("aria-current", "location");

  // "Product" opens the app's pages as links; Escape closes it and hands focus back.
  const product = bar.getByRole("button", { name: "Product" });
  await product.click();
  await expect(bar.getByRole("link", { name: /^Dashboard/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(bar.getByRole("link", { name: /^Dashboard/ })).toHaveCount(0);
  await expect(product).toBeFocused();
  await product.click();
  await bar.getByRole("link", { name: /^Data/ }).click();
  await expect(page).toHaveURL(/\/data$/);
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
    await page.addInitScript((t) => localStorage.setItem("ledgerline.theme", t), theme);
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
