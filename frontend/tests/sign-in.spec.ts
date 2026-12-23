import { test, expect } from "@playwright/test";

test("a signed-out visit goes to sign-in, makes the first account and comes back", async ({ page }) => {
  let signedIn = false;
  const sent: unknown[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/auth/status")) {
      return route.fulfill({
        json: { sign_in_required: true, needs_first_account: !signedIn, user: signedIn ? { user_id: "usr_1", email: "owner@example.com", workspaces: ["default"] } : null },
      });
    }
    if (path.endsWith("/auth/first-account")) {
      sent.push(JSON.parse(route.request().postData() ?? "{}"));
      signedIn = true;
      return route.fulfill({ status: 201, json: { sign_in_required: true, needs_first_account: false, user: { user_id: "usr_1", email: "owner@example.com", workspaces: ["default"] } } });
    }
    if (!signedIn) return route.fulfill({ status: 401, json: { code: "sign_in_required", message: "Sign in to use Stitch" } });
    if (path.endsWith("/events")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: ": idle\n\n" });
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: [], next_before: null } });
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [] } });
    if (path.endsWith("/snapshots")) return route.fulfill({ json: { snapshots: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });

  await page.goto("/data");
  await expect(page).toHaveURL((url) => url.pathname === "/signin" && url.searchParams.get("next") === "/data");
  await expect(page.getByRole("heading", { name: "Create the first account" })).toBeVisible();
  await page.getByLabel("Email").fill("owner@example.com");
  await page.getByLabel("Password").fill("a long enough passphrase");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL((url) => url.pathname === "/data");
  expect(sent).toEqual([{ email: "owner@example.com", password: "a long enough passphrase" }]);
});
