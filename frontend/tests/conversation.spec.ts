import { test, expect, type Page, type Request } from "@playwright/test";

const CREATED = new Date().toISOString();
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
const CHART = {
  chart_id: "chart_abc",
  chart_type: "bar",
  title: "Sales by region",
  x_field: "region",
  y_fields: ["total"],
  evidence_id: "ev_aaaaaaaaaaaa",
  rows: [["north", 12.5], ["south", 5]],
};
const DONE = {
  run_id: "run_done",
  conversation_id: "conv_1",
  question: "Total sales by region?",
  mode: "quick",
  status: "completed",
  outcome: "verified",
  created_at: CREATED,
  snapshot_id: SNAPSHOT.snapshot_id,
  answer: {
    answer_id: "ans_1",
    summary_markdown: "North leads [ev_aaaaaaaaaaaa].",
    charts: [CHART],
    assumptions: [
      { assumption_id: "asm_rows", about: "rows", assumed: "every order counted", alternatives: ["paid orders only", "refunds left out"], evidence_ids: ["ev_aaaaaaaaaaaa"] },
    ],
  },
};
const RUNNING = { ...DONE, run_id: "run_live", status: "running", outcome: null, answer: { question: DONE.question } };

function frame(runId: string, sequence: number, type: string, payload: Record<string, unknown>): string {
  const evt = { schema_version: 1, event_id: `evt_${sequence}`, sequence, workspace_id: "default", run_id: runId, type, occurred_at: CREATED, payload };
  return `id: ${sequence}\nevent: ${type}\ndata: ${JSON.stringify(evt)}\n\n`;
}

async function mockApi(page: Page, run: typeof DONE | typeof RUNNING, sent: Request[]) {
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST" && path.endsWith("/messages")) {
      sent.push(request);
      return route.fulfill({ status: 202, json: { run_id: run.run_id, message_id: "msg_1" } });
    }
    if (request.method() === "POST" && path.endsWith("/runs")) {
      sent.push(request);
      return route.fulfill({ status: 202, json: { run_id: "run_next", status: "queued", status_url: "", events_url: "" } });
    }
    if (path.endsWith("/runs")) return route.fulfill({ json: { runs: [run], next_before: null } });
    if (path.endsWith(`/runs/${run.run_id}`)) return route.fulfill({ json: run });
    if (path.endsWith("/snapshots")) return route.fulfill({ json: { snapshots: [SNAPSHOT] } });
    if (path.endsWith("/events")) {
      const body = run.status === "completed" ? frame(run.run_id, 1, "run.finished", { status: "completed", answer_id: "ans_1" }) : frame(run.run_id, 1, "run.status", { status: "running" });
      return route.fulfill({ status: 200, contentType: "text/event-stream", body });
    }
    if (path.endsWith("/pins")) return route.fulfill({ json: { pins: [] } });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
}

test("a message typed while the answer is written is added to that answer", async ({ page }) => {
  const sent: Request[] = [];
  await mockApi(page, RUNNING, sent);
  await page.goto(`/ask?run=${RUNNING.run_id}`);
  const box = page.getByRole("textbox", { name: "Add to this answer" });
  await box.fill("Only the north region");
  await box.press("Enter");
  await expect.poll(() => sent.length).toBe(1);
  expect(new URL(sent[0].url()).pathname).toContain("/runs/run_live/messages");
  expect(sent[0].postDataJSON()).toEqual({ text: "Only the north region" });
  await expect(box).toHaveValue("");
});

test("flipping an assumption asks the same question again with the other reading", async ({ page }) => {
  const sent: Request[] = [];
  await mockApi(page, DONE, sent);
  await page.goto(`/ask?run=${DONE.run_id}`);
  const assumptions = page.getByRole("region", { name: "Assumptions in this answer" });
  await expect(assumptions.getByText("every order counted")).toBeVisible();
  await assumptions.getByRole("button", { name: "Answer again with refunds left out instead of every order counted" }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0].postDataJSON()).toMatchObject({
    question: DONE.question,
    follow_up_of: DONE.run_id,
    flip: { assumption_id: "asm_rows", choice: 1 },
  });
  await expect(page.getByText("Asked again with")).toBeVisible();
});

test("asking about a chart sends which result the question is about", async ({ page }) => {
  const sent: Request[] = [];
  await mockApi(page, DONE, sent);
  await page.goto(`/ask?run=${DONE.run_id}`);
  await page.getByRole("button", { name: "Ask about Sales by region" }).click();
  const box = page.getByLabel("Ask a follow-up");
  await expect(page.getByRole("button", { name: "Stop asking about Sales by region" })).toBeVisible();
  await box.fill("Why is north so high?");
  await box.press("Enter");
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0].postDataJSON()).toMatchObject({
    follow_up_of: DONE.run_id,
    about: { kind: "answer_result", run_id: DONE.run_id, evidence_id: CHART.evidence_id },
  });
});
