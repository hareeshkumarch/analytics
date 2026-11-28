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

  // The centrepiece is an interactive drawing with real controls under it.
  const scatter = page.getByRole("button", { name: "Scatter into rows" });
  await expect(scatter).toBeVisible();
  await scatter.click();
  await expect(page.getByRole("button", { name: "Gather the answer" })).toBeVisible();
  const churn = page.getByRole("group", { name: "Answer shown" }).getByRole("button", { name: "Churn" });
  await churn.click();
  await expect(churn).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("link", { name: "Ask a question" }).click();
  await expect(page).toHaveURL(/\/ask$/);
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
