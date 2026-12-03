import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("the landing page explains the product without the app shell and leads into the app", async ({ page }) => {
  // Reduced motion shows the page settled straight away, so the test doesn't wait on an animation.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: /Ask your data\.\s*Check every number\./ })).toBeVisible();
  // It stands on its own: the app's sidebar is not drawn around it.
  await expect(page.getByRole("complementary", { name: "Sidebar" })).toHaveCount(0);

  // The page explains figures in plain words and never shows a query.
  await expect(page.getByText(/\bSELECT\b/)).toHaveCount(0);

  // The centrepiece is an interactive drawing with real controls: a button that pulls the answer apart, and
  // example questions that each gather it into their own answer.
  const scatter = page.getByRole("button", { name: "Show the rows" });
  await expect(scatter).toBeVisible();
  await scatter.click();
  await expect(page.getByRole("button", { name: "Show the answer" })).toBeVisible();
  const payouts = page.getByRole("group", { name: "Example questions" }).getByRole("button", { name: "Confirmed payouts" });
  await payouts.click();
  await expect(payouts).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "Show the rows" })).toBeVisible();
  // The figure is the example data's checked answer (fixtures/inr_acceptance/expected_answers.json).
  await expect(page.getByRole("status")).toHaveText("Payouts confirmed so far: ₹2,600.");
  // Picking an example also puts its question in the box, ready to ask.
  const box = page.getByRole("textbox", { name: "Ask a question about your data" });
  await expect(box).toHaveValue("What is the total of confirmed payouts?");

  // The hero's box is the way in: Enter opens Ask with the question filled in, not sent, and the address cleaned.
  await box.fill("Which customers refunded the most?");
  await box.press("Enter");
  await expect(page).toHaveURL(/\/ask$/);
  await expect(page.getByRole("textbox", { name: "Your question" })).toHaveValue("Which customers refunded the most?");
});

test("the landing path lights each stage and reaches the answer", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  const path = page.locator("#how ol");
  // With reduced motion the path is drawn complete: every stage and the answer are there to read.
  await expect(path.getByRole("listitem")).toHaveCount(5);
  await expect(path.getByRole("heading", { level: 3, name: "A checked answer" })).toBeVisible();
  // The figure, and the total line its working adds up to.
  await expect(path.getByText("₹3,000")).toHaveCount(2);
  await expect(path.getByText("₹3,000").first()).toBeVisible();
  await expect(path.getByText("Net sales", { exact: true })).toBeVisible();
});

test("the landing top bar lists the page's sections and opens the product's pages", async ({ page }) => {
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

test("typing a question of your own scatters the example's answer", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Show the rows" })).toBeVisible();
  await page.getByRole("textbox", { name: "Ask a question about your data" }).fill("Which region grew fastest?");
  await expect(page.getByText("Ask opens the app with your question.")).toBeVisible();
  await expect(page.getByText("Net sales in October, after refunds.")).toHaveCount(0);
});
