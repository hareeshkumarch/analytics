import { test, expect, type Page } from "@playwright/test";

const CREATED = new Date().toISOString();
const RUN = {
  run_id: "run_rule1",
  question: "From now on, leave out orders from the test region.",
  mode: "quick",
  status: "completed",
  outcome: "answered",
  created_at: CREATED,
  snapshot_id: "snap_orders",
  answer: { answer_id: "ans_1", summary_markdown: "Got it: I'll leave out the test region from now on.", charts: [] },
};
const SNAPSHOT = {
  snapshot_id: "snap_orders",
  source_id: "src_orders",
  source_family: "uploaded_file",
  display_name: "Orders",
  version: 1,
  total_rows: 120,
  tables: ["orders"],
  approved: true,
  created_at: CREATED,
};
const NOTE = "Leave out orders from the test region.";

function frame(sequence: number, type: string, payload: Record<string, unknown>): string {
  const evt = { schema_version: 1, event_id: `evt_${sequence}`, sequence, workspace_id: "default", run_id: RUN.run_id, type, occurred_at: CREATED, payload };
  return `id: ${sequence}\nevent: ${type}\ndata: ${JSON.stringify(evt)}\n\n`;
}

async function mockApi(page: Page, deleted: string[]) {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: [RUN], next_before: null } });
    if (path.endsWith(`/runs/${RUN.run_id}`)) return route.fulfill({ json: RUN });
    if (path.endsWith("/snapshots")) return route.fulfill({ json: { snapshots: [SNAPSHOT] } });
    if (path.endsWith("/events")) {
      const body = [
        frame(1, "tool.result", { task_id: "t1_analyze", tool: "remember", ok: true, note_id: "note_abc", note: NOTE }),
        frame(2, "run.finished", { status: "completed", answer_id: "ans_1" }),
      ].join("");
      return route.fulfill({ status: 200, contentType: "text/event-stream", body });
    }
    if (method === "DELETE" && path.endsWith("/snapshots/snap_orders/notes/note_abc")) {
      deleted.push(path);
      return route.fulfill({ json: { note_id: "note_abc", deleted: true } });
    }
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
}

test("a rule kept for later questions shows under the answer and can be undone", async ({ page }) => {
  const deleted: string[] = [];
  await mockApi(page, deleted);
  await page.goto(`/ask?run=${RUN.run_id}`);
  const kept = page.getByRole("list", { name: "Notes kept for this data" });
  await expect(kept.getByText(NOTE)).toBeVisible();
  await expect(kept.getByText("Kept for later questions:")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Sources/ })).toHaveCount(0);
  await kept.getByRole("button", { name: `Undo keeping the note: ${NOTE}` }).click();
  await expect(kept.getByText("Removed:")).toBeVisible();
  await expect(kept.getByRole("button", { name: /Undo/ })).toHaveCount(0);
  expect(deleted).toEqual(["/api/v1/workspaces/default/snapshots/snap_orders/notes/note_abc"]);
});
