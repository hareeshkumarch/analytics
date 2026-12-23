import type { SseEnvelope } from "@/lib/sse";
import type { TaskRecordOut } from "@/lib/api/types";

/** A step of a running answer; `objective` is the planner's own description of it, once the task records arrive. */
export type StepProgress = { taskId: string; status: string; queries: number; objective: string | null };

const NOT_SOURCES = new Set(["inspect_schema", "remember", "propose_dashboard", "state_assumptions", "read_dashboard", "edit_dashboard"]);

/** Whether a tool result is a query or calculation the answer can cite, rather than a look at the schema or a kept note. */
export function isSourceTool(tool: unknown): boolean {
  return !NOT_SOURCES.has(String(tool));
}

const RANK: Record<string, number> = { pending: 0, running: 1, completed: 2, failed: 2, cancelled: 2, superseded: 2 };

function rank(status: string | undefined): number {
  return status === undefined ? -1 : (RANK[status] ?? 0);
}

export function progressSteps(events: SseEnvelope[], records: TaskRecordOut[] | undefined): StepProgress[] {
  const plan = [...events].reverse().find((e) => e.type === "plan.updated");
  const planned = Array.isArray(plan?.payload.tasks) ? (plan!.payload.tasks as unknown[]).map(String) : [];
  const fromEvents = new Map<string, string>();
  const queries = new Map<string, number>();
  for (const e of events) {
    const taskId = typeof e.payload.task_id === "string" ? e.payload.task_id : null;
    if (!taskId) continue;
    if (e.type === "task.status") {
      const status = String(e.payload.status ?? "");
      if (status === "running") fromEvents.delete(taskId);
      fromEvents.set(taskId, status);
    }
    if (e.type === "tool.result" && isSourceTool(e.payload.tool)) queries.set(taskId, (queries.get(taskId) ?? 0) + 1);
  }
  const recorded = new Map((records ?? []).map((r) => [r.task_id, r.status]));
  const objectives = new Map((records ?? []).map((r) => [r.task_id, r.objective?.trim() || null]));
  const order = records?.length ? [...records].sort((a, b) => a.plan_revision - b.plan_revision).map((r) => r.task_id) : planned;
  const ids = [...order, ...planned.filter((t) => !order.includes(t))];
  const unplanned = [...fromEvents.keys()].filter((t) => !ids.includes(t));
  return [...ids, ...unplanned].map((taskId) => {
    const stored = recorded.get(taskId);
    const live = fromEvents.get(taskId);
    const status = rank(live) > rank(stored) ? live! : (stored ?? live ?? "pending");
    return { taskId, status, queries: queries.get(taskId) ?? 0, objective: objectives.get(taskId) ?? null };
  });
}
