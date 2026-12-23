import { describe, expect, it } from "vitest";
import { isSourceTool, progressSteps } from "./progress";
import type { SseEnvelope } from "./sse";
import type { TaskRecordOut } from "./api/types";

const ev = (type: string, payload: Record<string, unknown>, sequence = 1): SseEnvelope =>
  ({ type, payload, sequence }) as unknown as SseEnvelope;

const rec = (task_id: string, status: string, plan_revision = 1): TaskRecordOut =>
  ({ task_id, status, plan_revision }) as TaskRecordOut;

describe("progressSteps", () => {
  it("falls back to events before any task record exists", () => {
    const steps = progressSteps(
      [ev("plan.updated", { tasks: ["t1_analyze", "t2_review"] }), ev("task.status", { task_id: "t1_analyze", status: "running" }), ev("tool.result", { task_id: "t1_analyze", tool: "run_query_ir" })],
      undefined,
    );
    expect(steps).toEqual([
      { taskId: "t1_analyze", status: "running", queries: 1, objective: null },
      { taskId: "t2_review", status: "pending", queries: 0, objective: null },
    ]);
  });

  it("uses records as the authority, including restored and replanned tasks", () => {
    const steps = progressSteps(
      [ev("plan.updated", { tasks: ["t1_analyze", "t2_review"] })],
      [rec("t1_analyze", "completed"), rec("t2_review", "failed"), rec("t3_remediate", "running", 2)],
    );
    expect(steps.map((s) => [s.taskId, s.status])).toEqual([
      ["t1_analyze", "completed"],
      ["t2_review", "failed"],
      ["t3_remediate", "running"],
    ]);
  });

  it("carries each task's objective from its record", () => {
    const steps = progressSteps([], [{ ...rec("t1_analyze", "running"), objective: "Add up paid orders in October." } as TaskRecordOut]);
    expect(steps[0].objective).toBe("Add up paid orders in October.");
  });

  it("adds the check and the correction, which no plan lists, in the order they last started", () => {
    const step = (task_id: string, status: string) => ev("task.status", { task_id, status });
    const events = [ev("plan.updated", { tasks: ["t1_analyze"] }), step("t1_analyze", "completed"), step("check", "running")];
    const shown = () => progressSteps(events, [rec("t1_analyze", "completed")]).map((s) => [s.taskId, s.status]);
    expect(shown()).toEqual([["t1_analyze", "completed"], ["check", "running"]]);
    events.push(step("check", "completed"), step("correct", "running"));
    expect(shown().slice(1)).toEqual([["check", "completed"], ["correct", "running"]]);
    events.push(step("correct", "completed"), step("check", "running"));
    expect(shown().slice(1)).toEqual([["correct", "completed"], ["check", "running"]]);
  });

  it("lets a newer live event win until the records are refetched", () => {
    const steps = progressSteps([ev("task.status", { task_id: "t1_analyze", status: "completed" })], [rec("t1_analyze", "running")]);
    expect(steps[0].status).toBe("completed");
  });

  it("counts queries, not looks at the schema or kept notes", () => {
    const steps = progressSteps(
      [
        ev("plan.updated", { tasks: ["t1_analyze"] }),
        ev("tool.result", { task_id: "t1_analyze", tool: "inspect_schema" }),
        ev("tool.result", { task_id: "t1_analyze", tool: "remember", note_id: "note_1", note: "Leave out test orders." }),
        ev("tool.result", { task_id: "t1_analyze", tool: "calculate" }),
      ],
      undefined,
    );
    expect(steps[0].queries).toBe(1);
    expect([isSourceTool("run_query_ir"), isSourceTool("remember"), isSourceTool("inspect_schema")]).toEqual([true, false, false]);
  });
});
