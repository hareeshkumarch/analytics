import { test, expect } from "@playwright/test";

test("an owner adds a person and changes a role from Settings", async ({ page }) => {
  const members = [
    { user_id: "usr_owner", email: "owner@example.com", role: "owner", added_at: "2026-12-23T10:00:00+00:00" },
    { user_id: "usr_viewer", email: "viewer@example.com", role: "viewer", added_at: "2026-12-23T11:00:00+00:00" },
  ];
  const sent: { method: string; path: string; body: unknown }[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/auth/status")) {
      return route.fulfill({
        json: { sign_in_required: true, needs_first_account: false, user: { user_id: "usr_owner", email: "owner@example.com", workspaces: ["default"], roles: { default: "owner" } } },
      });
    }
    if (path.endsWith("/members") && request.method() === "GET") {
      return route.fulfill({ json: { members, you: "usr_owner", sign_in_required: true } });
    }
    if (path.endsWith("/members") && request.method() === "POST") {
      const body = JSON.parse(request.postData() ?? "{}");
      sent.push({ method: "POST", path, body });
      const added = { user_id: "usr_new", email: body.email, role: body.role, added_at: "2026-12-23T12:00:00+00:00" };
      members.push(added);
      return route.fulfill({ status: 201, json: added });
    }
    if (path.includes("/members/") && request.method() === "PATCH") {
      const body = JSON.parse(request.postData() ?? "{}");
      sent.push({ method: "PATCH", path, body });
      const member = members.find((m) => path.endsWith(`/${m.user_id}`))!;
      member.role = body.role;
      return route.fulfill({ json: member });
    }
    if (path.endsWith("/events")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: ": idle\n\n" });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });

  await page.goto("/settings#people");
  const people = page.getByRole("region", { name: "People" });
  await expect(people.getByRole("list", { name: "People in this workspace" }).getByRole("listitem")).toHaveCount(2);
  await expect(people.getByText("You are owner")).toBeVisible();

  await people.getByLabel("Email").fill("editor@example.com");
  await people.getByLabel("First password").fill("a long enough passphrase");
  await people.getByRole("button", { name: "Add person" }).click();
  await expect(people.getByText("editor@example.com", { exact: true })).toBeVisible();

  await people.getByRole("combobox", { name: "Role for viewer@example.com" }).click();
  await page.getByRole("option").filter({ hasText: "Also imports data" }).click();

  await expect.poll(() => sent.length).toBe(2);
  expect(sent[0]).toEqual({ method: "POST", path: "/api/v1/workspaces/default/members", body: { email: "editor@example.com", role: "viewer", password: "a long enough passphrase" } });
  expect(sent[1]).toEqual({ method: "PATCH", path: "/api/v1/workspaces/default/members/usr_viewer", body: { role: "editor" } });
});
