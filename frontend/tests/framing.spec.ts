import { expect, test } from "@playwright/test";

test("pages tell browsers not to show them inside another site's frame", async ({ page }) => {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 404, json: {} }));
  const response = await page.goto("/ask");
  const headers = response?.headers() ?? {};
  expect(headers["x-frame-options"]).toBe("DENY");
  expect(headers["content-security-policy"]).toBe("frame-ancestors 'none'");
});
