import { expect, test } from "@playwright/test";

const SNAPSHOT = {
  snapshot_id: "snap_1",
  workspace_id: "default",
  source_id: "src_orders",
  version: 1,
  tables: ["orders"],
  total_rows: 3,
  approved: true,
  display_name: "Orders",
  source_family: "uploaded_file",
  created_at: new Date().toISOString(),
  table_details: [{ name: "orders", row_count: 3, columns: [] }],
};

test("the data preview is one Tab stop, and the arrow keys move between its cells", async ({ page }) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/snapshots")) return route.fulfill({ json: { snapshots: [SNAPSHOT] } });
    if (path.endsWith("/preview")) {
      return route.fulfill({
        json: {
          columns: ["order_id", "status", "amount"],
          rows: [
            { order_id: "ORD-1", status: "paid", amount: 100 },
            { order_id: "ORD-2", status: "refunded", amount: null },
            { order_id: "ORD-3", status: "paid", amount: 300 },
          ],
          row_count: 3,
        },
      });
    }
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });

  await page.goto("/data?dataset=snap_1");
  const table = page.getByRole("table", { name: "Preview of orders" });
  await expect(table.getByRole("button", { name: "ORD-1" })).toBeVisible();
  // Nine cells, one place in the Tab order.
  await expect(table.locator('button[tabindex="0"]')).toHaveCount(1);

  await table.getByRole("button", { name: "ORD-1" }).focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowDown");
  await expect(table.getByRole("button", { name: "refunded" })).toBeFocused();
  // An empty cell is reachable too, so the arrows never skip over it, but it opens nothing.
  await page.keyboard.press("ArrowRight");
  await expect(table.getByRole("button", { name: "Empty" })).toBeFocused();
  await page.keyboard.press("Control+End");
  await expect(table.getByRole("button", { name: "300" })).toBeFocused();
  await expect(table.locator('button[tabindex="0"]')).toHaveText("300");

  // Enter opens the value; closing it returns to the same cell.
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(table.getByRole("button", { name: "300" })).toBeFocused();

  // One Tab leaves the table.
  await page.keyboard.press("Tab");
  await expect(table.locator("button:focus")).toHaveCount(0);
});
