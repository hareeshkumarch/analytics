import { expect, test } from "@playwright/test";

test("the time zone list is named by place and offset, and opens on the zone in use", async ({ page }) => {
  let saved: string | null = null;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/health") || path.endsWith("/ready")) return route.fulfill({ json: { status: "ok" } });
    if (path.endsWith("/settings") && route.request().method() === "PUT") {
      saved = (JSON.parse(route.request().postData() ?? "{}") as { business_timezone: string }).business_timezone;
      return route.fulfill({ json: { workspace_id: "default", business_timezone: saved } });
    }
    if (path.endsWith("/settings")) return route.fulfill({ json: { workspace_id: "default", business_timezone: "Asia/Kolkata" } });
    if (path.endsWith("/providers")) return route.fulfill({ json: { providers: [], models: [] } });
    if (path.endsWith("/routing")) return route.fulfill({ json: { preset: "balanced", fallback_enabled: true, policy_version: 1, role_routes: {} } });
    if (path.endsWith("/ops/switches")) return route.fulfill({ json: { switches: [], available: [], history: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  await page.goto("/settings");
  const select = page.getByRole("combobox", { name: /Time zone/ });
  await expect(select).toContainText("Kolkata (GMT+5:30)");
  await select.click();
  const list = page.getByRole("listbox");
  expect(await list.getByRole("option").count()).toBeGreaterThan(100);
  await expect(list.getByRole("option", { selected: true })).toContainText("Kolkata");
  await page.getByRole("searchbox").fill("Tokyo");
  await list.getByRole("option", { name: /Tokyo/ }).click();
  await expect.poll(() => saved).toBe("Asia/Tokyo");
  await expect(select).toContainText("Tokyo (GMT+9)");
});
