import { describe, expect, it } from "vitest";
import { isLetter, words } from "@/lib/scan";
import type { RunOut } from "@/lib/api/types";
import type { SseEnvelope } from "@/lib/sse";
import { FAILURES, applyEvents, dashboardEdits, failureOf, fromStored, keptNotes, proposedDashboard, stepLabel } from "./askTypes";

const RUN = { run_id: "run_1", workspace_id: "default", conversation_id: null, question: "Total?", status: "running" } as unknown as RunOut;

const finish = (payload: Record<string, unknown>) =>
  applyEvents(fromStored(RUN), [{ event_id: "e1", sequence: 1, type: "run.finished", payload } as unknown as SseEnvelope]);

describe("a failed run", () => {
  it("is told by the server's code, whatever the words say", () => {
    const words = "timeout budget api key paused rate limit unexpected";
    expect(failureOf(finish({ status: "failed", error: words, error_code: "model_refused" }).errorCode!)).toMatchObject({
      title: "The AI model declined to answer",
      next: "rephrase",
      label: "Not answered",
      tone: "neutral",
    });
    expect(failureOf(fromStored({ ...RUN, status: "failed", error: words, error_code: "key_refused" }).errorCode)).toMatchObject({
      title: "The AI provider refused the key",
      next: "settings",
      label: "Needs setup",
      tone: "warn",
    });
  });

  it("reads as unexpected when its code is missing or newer than this page", () => {
    const old = finish({ status: "failed", error: "t1_analyze: OpenAI rejected the request" });
    expect(old.error).toBe("t1_analyze: OpenAI rejected the request");
    for (const code of [old.errorCode!, null, "a_later_code"])
      expect(failureOf(code)).toMatchObject({ title: "Something went wrong while answering", label: "Failed", tone: "err" });
  });

  it("is never blamed on the data, and always has a way forward", () => {
    for (const [code, failure] of Object.entries(FAILURES)) {
      expect(words([...failure.title.toLowerCase()].map((ch) => (isLetter(ch) ? ch : " ")).join("")), code).not.toContain("data");
      if (failure.next === "settings") expect(failure.settings, code).toBeTruthy();
    }
  });
});

it("a finished answer carries no error, even when one of its steps failed", () => {
  const done = finish({ status: "completed", outcome: "partial_success" });
  expect([done.status, done.error, done.errorCode]).toEqual(["completed", null, null]);
});

it("a run that ends clears why it couldn't be stopped", () => {
  const stuck = { ...fromStored(RUN), actionError: "Can't reach the Stitch API." };
  const ended = applyEvents(stuck, [{ event_id: "e1", sequence: 1, type: "run.finished", payload: { status: "completed" } } as unknown as SseEnvelope]);
  expect(ended.actionError).toBeNull();
});

it("names a progress step in plain words", () => {
  expect(stepLabel("t1_analyze", "add up paid orders in October.")).toBe("Add up paid orders in October");
  expect(stepLabel("t2_reconcile", null)).toBe("Cross-checking the figures");
  expect(stepLabel("check", null)).toBe("Checking the answer against the data");
  expect(stepLabel("t3_custom_step", null)).toBe("Custom step");
});

describe("kept notes", () => {
  const tool = (payload: Record<string, unknown>) => ({ type: "tool.result", payload }) as unknown as SseEnvelope;

  it("lists each rule kept in the turn once, and nothing else", () => {
    const events = [
      tool({ tool: "run_query_ir", evidence_id: "ev_000000000001" }),
      tool({ tool: "remember", note_id: "note_a", note: "Revenue means after refunds." }),
      tool({ tool: "remember", already_kept: true }),
      tool({ tool: "remember", note_id: "note_a", note: "Revenue means after refunds." }),
      tool({ tool: "remember", note_id: "note_b", note: "Leave out test orders." }),
    ];
    expect(keptNotes(events)).toEqual([
      { noteId: "note_a", text: "Revenue means after refunds." },
      { noteId: "note_b", text: "Leave out test orders." },
    ]);
  });
});

describe("a proposed dashboard", () => {
  const tool = (payload: Record<string, unknown>) => ({ type: "tool.result", payload }) as unknown as SseEnvelope;
  const card = (part: string, title: string) => ({ part, title, shows: "figure", value: "17.50" });

  it("is the latest proposal of the turn, with its well-formed cards", () => {
    const events = [
      tool({ tool: "propose_dashboard", dashboard: { name: "First try", cards: [card("ev_000000000001/total", "Total")] } }),
      tool({ tool: "run_query_ir", evidence_id: "ev_000000000002" }),
      tool({ tool: "propose_dashboard", ok: false }),
      tool({ tool: "propose_dashboard", dashboard: { name: "Sales", cards: [card("ev_000000000001/total", "Total"), { part: 3 }] } }),
    ];
    expect(proposedDashboard(events)).toEqual({ name: "Sales", cards: [card("ev_000000000001/total", "Total")] });
    expect(proposedDashboard([tool({ tool: "run_query_ir" })])).toBeNull();
    expect(proposedDashboard([tool({ tool: "propose_dashboard", dashboard: { name: "Empty", cards: [] } })])).toBeNull();
  });
});

describe("dashboard edits", () => {
  const tool = (payload: Record<string, unknown>) => ({ type: "tool.result", payload }) as unknown as SseEnvelope;

  it("lists each change that was saved, in order, and leaves out reads and refusals", () => {
    const events = [
      tool({ tool: "read_dashboard", ok: true, dashboard_id: "dash_1" }),
      tool({ tool: "edit_dashboard", ok: false, dashboard_id: "dash_1", change: "Refused" }),
      tool({ tool: "edit_dashboard", ok: true, dashboard_id: "dash_1", dashboard_name: "Sales", change: "Region chart as a line" }),
      tool({ tool: "edit_dashboard", ok: true, dashboard_id: "dash_2", change: "Renamed the card" }),
    ];
    expect(dashboardEdits(events)).toEqual([
      { dashboardId: "dash_1", dashboardName: "Sales", change: "Region chart as a line" },
      { dashboardId: "dash_2", dashboardName: "", change: "Renamed the card" },
    ]);
  });
});
