import type { AnswerChart } from "@/components/AnswerCharts";
import type { Criterion } from "@/components/AnswerVerification";
import type { RunOut, RunPageOut } from "@/lib/api/types";
import type { SseEnvelope } from "@/lib/sse";
import type { RunMode } from "@/lib/types";
import { humanize, type RunLimits } from "@/lib/workspace";

export interface Session {
  id: string;
  question: string;
  mode: RunMode;
  runId: string | null;
  status: string;
  answer: string;
  charts: AnswerChart[];
  outcome: string | null;
  criteria: Criterion[];
  limitations: string[];
  /** Suggested next questions, sent with the finished answer. */
  followUps: string[];
  conversationId: string | null;
  /** The answer text came from the saved run; replayed answer.delta events must not be appended again. */
  answerFromServer: boolean;
  events: SseEnvelope[];
  error: string | null;
  createdAt: string | null;
  snapshotId: string | null;
  streaming: boolean;
  connectionLost: boolean;
  traceLoaded: boolean;
  lastSeq: number;
  clarificationPrompt: string | null;
  clarificationRevision: number;
  clarificationDraft: string;
}

export type StoredRun = RunOut;
export type RunPage = RunPageOut;
export type HistoryFilter = "all" | "done" | "running" | "failed";

export const TERMINAL = new Set(["completed", "failed", "cancelled"]);
export const STREAM_FLUSH_MS = 80;
export const FINISHED_MESSAGES: Record<string, string> = {
  completed: "Answer ready.",
  failed: "The run failed.",
  cancelled: "The run was cancelled.",
};
export const isTerminal = (status: string) => TERMINAL.has(status);
// Browsers allow about six HTTP/1.1 connections per host; the rest stay free for API calls.
export const MAX_LIVE_STREAMS = 3;

export const OPERATION_LABELS: Record<string, string> = {
  aggregate: "Summary",
  detail: "Rows",
  compare_periods: "Period comparison",
  contribution_breakdown: "Breakdown",
  distribution: "Distribution",
  reconciliation_lookup: "Reconciliation",
  trend: "Trend",
  percentiles: "Percentiles",
  outliers: "Outliers",
};

export const BUDGET_RESOURCES: Record<string, string> = {
  model_calls: "Model calls",
  tokens: "Tokens",
};

export const ROUTE_LABELS: Record<string, string> = {
  direct_query: "One analyst, no planning step",
  standard: "Planned",
  deep: "Deep investigation",
};

export function budgetCopy(limits: RunLimits | undefined): string {
  if (!limits) return "";
  const minutes = Math.round(limits.active_seconds / 60);
  return `up to ${minutes} min`;
}

export function fromStored(run: StoredRun): Session {
  const answer = run.answer?.summary_markdown ?? "";
  return {
    id: run.run_id,
    question: run.question || "Untitled question",
    mode: run.mode ?? "quick",
    runId: run.run_id,
    status: run.status,
    answer,
    charts: run.answer?.charts ?? [],
    outcome: run.answer?.outcome ?? null,
    criteria: run.answer?.criteria ?? [],
    limitations: run.answer?.limitations ?? [],
    followUps: run.answer?.follow_ups ?? [],
    conversationId: run.conversation_id ?? null,
    answerFromServer: Boolean(answer),
    events: [],
    error: run.error ?? null,
    createdAt: run.created_at ?? null,
    snapshotId: run.snapshot_id ?? null,
    streaming: false,
    connectionLost: false,
    traceLoaded: false,
    lastSeq: 0,
    clarificationPrompt: run.clarification_prompt ?? null,
    clarificationRevision: run.clarification_revision ?? 0,
    clarificationDraft: "",
  };
}

export function applyEvents(s: Session, evts: SseEnvelope[]): Partial<Session> {
  let state = s;
  for (const evt of evts) state = { ...state, ...applyEvent(state, evt) };
  const kept = evts.filter((e) => e.type !== "answer.delta");
  return {
    ...state,
    events: kept.length ? [...s.events, ...kept] : s.events,
    lastSeq: Math.max(s.lastSeq, ...evts.map((e) => e.sequence)),
  };
}

export function applyEvent(s: Session, evt: SseEnvelope): Partial<Session> {
  const next: Partial<Session> = {};
  if (evt.type === "answer.reset") {
    next.answer = "";
    next.answerFromServer = false;
  }
  if (evt.type === "answer.delta" && !s.answerFromServer) next.answer = s.answer + String(evt.payload.text ?? "");
  if (evt.type === "run.status" || evt.type === "run.finished") {
    next.status = String(evt.payload.status ?? (evt.type === "run.finished" ? "completed" : s.status));
    if (evt.payload.status === "queued" || evt.payload.status === "running") {
      next.clarificationPrompt = null;
      next.clarificationDraft = "";
    }
    if (evt.payload.revision !== undefined) {
      next.clarificationRevision = Number(evt.payload.revision);
    }
  }
  if (evt.type === "clarification.required") {
    next.status = "awaiting_input";
    next.clarificationPrompt = String(evt.payload.prompt ?? "Please clarify your question.");
    next.clarificationRevision = Number(evt.payload.revision ?? s.clarificationRevision);
  }
  if (evt.type === "run.finished") {
    next.streaming = false;
    next.connectionLost = false;
    if (typeof evt.payload.outcome === "string") next.outcome = evt.payload.outcome;
    if (Array.isArray(evt.payload.criteria)) next.criteria = evt.payload.criteria as Criterion[];
    if (Array.isArray(evt.payload.limitations)) next.limitations = evt.payload.limitations.map(String);
    const failedTasks = Number(evt.payload.failed_tasks ?? 0);
    if (evt.payload.error) next.error = String(evt.payload.error);
    else if (failedTasks > 0) {
      next.error = `${failedTasks} step${failedTasks === 1 ? "" : "s"} failed, so the answer may be partial.`;
    }
  }
  return next;
}

type ErrorNextStep = "retry" | "settings" | "data" | "quick" | "rephrase" | null;

/**
 * Turns a run's error into plain words and the one next step that can help. Retry is offered only where a second try
 * can succeed; setup problems lead to the page that fixes them. Server messages are written for people, so one that
 * isn't recognised is shown as it is rather than hidden behind a generic title.
 */
export function friendlyError(raw: string): { title: string; hint: string | null; next: ErrorNextStep; showRaw: boolean } {
  const r = raw.toLowerCase();
  if (r.includes("may be partial")) return { title: raw, hint: null, next: null, showRaw: false };
  if (r.includes("setup_required") || r.includes("api key") || r.includes("not configured") || r.includes("no eligible"))
    return { title: "No AI provider is ready", hint: "Add an API key in Settings, then ask again.", next: "settings", showRaw: true };
  if (r.includes("paused"))
    return { title: "New questions are paused", hint: "They can be resumed in Settings, under Advanced.", next: "settings", showRaw: true };
  if (r.includes("budget") || r.includes("ceiling"))
    return {
      title: "This question hit the spending limit",
      hint: "Quick mode or a narrower question costs less. The limit itself is in Settings.",
      next: "quick",
      showRaw: true,
    };
  if (r.includes("not approved"))
    return { title: "This dataset isn't approved yet", hint: "Approve what Ask can count on the Data page.", next: "data", showRaw: true };
  if (r.includes("timeout") || r.includes("timed out"))
    return { title: "The model took too long to respond", hint: "Try again, or choose Faster under Prefer in Settings.", next: "retry", showRaw: true };
  if (r.includes("circuit") || r.includes("busy") || r.includes("rate limit"))
    return { title: "The AI provider is busy", hint: "Wait a moment, then try again.", next: "retry", showRaw: true };
  if (r.includes("reach") && r.includes("api")) return { title: raw, hint: null, next: "retry", showRaw: false };
  if (r.includes("unexpected"))
    return { title: "Something went wrong while answering", hint: "Try again. If it happens again, the server log has the details.", next: "retry", showRaw: false };
  // Anything else is the server explaining why this data can't answer the question: asking again won't help.
  return { title: "This data can't answer that", hint: raw, next: "rephrase", showRaw: false };
}

/**
 * How a failed run is labelled on its heading line and in history: setup problems and limits in amber, a question the
 * data can't answer in grey, and only faults worth retrying in red.
 */
export function failureLook(error: string | null): { label: string; tone: "err" | "warn" | "neutral" } {
  const next = error ? friendlyError(error).next : "retry";
  if (next === "settings" || next === "data") return { label: "Needs setup", tone: "warn" };
  if (next === "quick") return { label: "Over the limit", tone: "warn" };
  if (next === "rephrase") return { label: "Not answered", tone: "neutral" };
  return { label: "Failed", tone: "err" };
}

export function statusTone(status: string): "ok" | "err" | "neutral" | "warn" {
  if (status === "completed") return "ok";
  if (status === "failed") return "err";
  if (status === "cancelled") return "neutral";
  return "warn";
}

export function statusLabel(status: string): string {
  if (status === "completed") return "Done";
  if (status === "queued") return "Queued";
  if (status === "running") return "Working";
  if (status === "awaiting_input") return "Needs your input";
  return humanize(status);
}

const SUMMARY_FIELDS = ["status", "task_id", "tool", "provider_id", "model_id", "revision", "row_count", "truncated", "code"];

export function eventSummary(payload: Record<string, unknown>): string {
  return SUMMARY_FIELDS.filter((k) => ["string", "number", "boolean"].includes(typeof payload[k]))
    .map((k) => `${k}=${String(payload[k])}`)
    .join(" ");
}

export function taskName(taskId: string): string {
  return humanize(taskId.replace(/^t\d+_/, ""));
}

const STEP_WORDS: Record<string, string> = {
  plan: "Planning the steps",
  schema: "Reading the tables",
  analyze: "Working out the figures",
  analysis: "Working out the figures",
  reconcile: "Cross-checking the figures",
  review: "Reviewing the evidence",
  compose: "Writing the answer",
  answer: "Writing the answer",
  check: "Checking the answer against the data",
  correct: "Correcting the answer",
};

/** A step as a person would say it: the planner's own objective when it is known, otherwise plain words for its kind. */
export function stepLabel(taskId: string, objective: string | null): string {
  const text = objective?.trim().replace(/\.$/, "");
  if (text) return text.charAt(0).toUpperCase() + text.slice(1);
  const kind = taskId.replace(/^t\d+_/, "").toLowerCase();
  const words = kind.replace(/_/g, " ");
  return STEP_WORDS[kind] ?? words.charAt(0).toUpperCase() + words.slice(1);
}
