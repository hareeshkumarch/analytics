import { allDigits, dropSuffix } from "@/lib/scan";
import type { AnswerChart } from "@/components/AnswerCharts";
import type { Criterion } from "@/components/AnswerVerification";
import type { AssumptionOut, RunContextOut, RunErrorCode, RunOut, RunPageOut } from "@/lib/api/types";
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
  errorCode: string | null;
  /** Why the last stop, delete or clarification didn't go through. */
  actionError: string | null;
  createdAt: string | null;
  snapshotId: string | null;
  streaming: boolean;
  connectionLost: boolean;
  traceLoaded: boolean;
  lastSeq: number;
  clarificationPrompt: string | null;
  clarificationRevision: number;
  clarificationDraft: string;
  /** Readings the answer chose where the question left room; each can be flipped into a new answer. */
  assumptions: AssumptionOut[];
  /** What was on screen, a flipped assumption, and messages added while the answer was written. */
  context: RunContextOut | null;
}

export interface AddedMessage {
  id: string;
  text: string;
  applied: boolean;
}

/** Messages added to a question while its answer was being written, and whether the analyst has taken each one in. */
export function addedMessages(s: Session): AddedMessage[] {
  const texts = new Map<string, string>((s.context?.added_messages ?? []).map((m) => [m.message_id, m.text]));
  const applied = new Set<string>();
  for (const e of s.events) {
    if (e.type === "message.added" && typeof e.payload.message_id === "string") texts.set(e.payload.message_id, String(e.payload.text ?? ""));
    if (e.type === "message.applied" && Array.isArray(e.payload.message_ids)) e.payload.message_ids.forEach((id) => applied.add(String(id)));
  }
  return [...texts].map(([id, text]) => ({ id, text, applied: isTerminal(s.status) || applied.has(id) }));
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
  explain_change: "Why it changed",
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
    errorCode: run.error_code ?? null,
    actionError: null,
    createdAt: run.created_at ?? null,
    snapshotId: run.snapshot_id ?? null,
    streaming: false,
    connectionLost: false,
    traceLoaded: false,
    lastSeq: 0,
    clarificationPrompt: run.clarification_prompt ?? null,
    clarificationRevision: run.clarification_revision ?? 0,
    clarificationDraft: "",
    assumptions: run.answer?.assumptions ?? [],
    context: run.context ?? null,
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
    next.actionError = null;
    if (typeof evt.payload.outcome === "string") next.outcome = evt.payload.outcome;
    if (Array.isArray(evt.payload.criteria)) next.criteria = evt.payload.criteria as Criterion[];
    if (Array.isArray(evt.payload.limitations)) next.limitations = evt.payload.limitations.map(String);
    if (evt.payload.error) {
      next.error = String(evt.payload.error);
      next.errorCode = String(evt.payload.error_code ?? "unexpected");
    }
  }
  return next;
}

type FailureStep = "retry" | "settings" | "narrow" | "rephrase";

interface FailureHelp {
  title: string;
  hint: string;
  next: FailureStep;
  /** The part of Settings that can help. */
  settings?: "providers" | "answers" | "advanced";
}

/** Every reason a run can fail, in plain words, with the one next step that can help. */
export const FAILURES: Record<RunErrorCode, FailureHelp> = {
  no_provider: {
    title: "No AI provider is ready",
    hint: "Add an API key or choose another model in Settings, then ask again.",
    next: "settings",
    settings: "providers",
  },
  provider_paused: {
    title: "The AI provider is paused",
    hint: "Resume it in Settings, under Advanced, or choose a model from another provider.",
    next: "settings",
    settings: "advanced",
  },
  key_refused: {
    title: "The AI provider refused the key",
    hint: "Nothing is wrong with your question or your data. Check the key in Settings, then ask again.",
    next: "settings",
    settings: "providers",
  },
  out_of_credit: {
    title: "The AI account is out of credit",
    hint: "Nothing is wrong with your question or your data. Add credit or raise the limit with the provider, or use another provider in Settings.",
    next: "settings",
    settings: "providers",
  },
  provider_unavailable: {
    title: "The AI provider isn't answering",
    hint: "Nothing is wrong with your question or your data. Wait a moment, then try again.",
    next: "retry",
  },
  provider_timeout: {
    title: "The AI model took too long to respond",
    hint: "Try again, or choose Faster under Prefer in Settings.",
    next: "retry",
  },
  unusable_reply: {
    title: "The AI model gave no usable answer",
    hint: "Try again. If it keeps happening, choose another model in Settings.",
    next: "retry",
  },
  request_rejected: {
    title: "The AI provider rejected the request",
    hint: "Another model may accept it: choose one in Settings, then ask again. The server log shows what the provider replied.",
    next: "settings",
    settings: "answers",
  },
  model_refused: {
    title: "The AI model declined to answer",
    hint: "Ask it another way, or choose another model in Settings.",
    next: "rephrase",
  },
  time_limit: {
    title: "This question ran out of time",
    hint: "A narrower question takes less time.",
    next: "narrow",
  },
  run_limit: {
    title: "This question was too big for one run",
    hint: "Ask for less at once, for example one period or one breakdown.",
    next: "narrow",
  },
  spending_limit: {
    title: "This question hit the spending limit",
    hint: "A narrower question costs less. The limit itself is in Settings.",
    next: "narrow",
    settings: "answers",
  },
  interrupted: {
    title: "The server stopped while answering",
    hint: "Try again. If it keeps happening, ask for less at once or check the server log.",
    next: "retry",
  },
  database_unavailable: {
    title: "The app couldn't reach its database",
    hint: "Wait a moment, then try again. If it keeps happening, check that the database is running.",
    next: "retry",
  },
  unexpected: {
    title: "Something went wrong while answering",
    hint: "Try again, or ask it another way.",
    next: "retry",
  },
};

/** Setup problems and limits in amber, a question the model turned down in grey, and only faults worth retrying in red. */
const FAILURE_LOOKS: Record<FailureStep, { label: string; tone: "err" | "warn" | "neutral" }> = {
  retry: { label: "Failed", tone: "err" },
  settings: { label: "Needs setup", tone: "warn" },
  narrow: { label: "Over the limit", tone: "warn" },
  rephrase: { label: "Not answered", tone: "neutral" },
};

/** Runs that failed before codes existed, and codes this page doesn't know yet, read as an unexpected failure. */
export function failureOf(code: string | null) {
  const help = FAILURES[code as RunErrorCode] ?? FAILURES.unexpected;
  return { ...help, ...FAILURE_LOOKS[help.next] };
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

function withoutStepNumber(taskId: string): string {
  const mark = taskId.indexOf("_");
  return taskId.startsWith("t") && mark > 1 && allDigits(taskId.slice(1, mark)) ? taskId.slice(mark + 1) : taskId;
}

export function taskName(taskId: string): string {
  return humanize(withoutStepNumber(taskId));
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
  added_messages: "Adding what you sent while it worked",
};

/** A step as a person would say it: the planner's own objective when it is known, otherwise plain words for its kind. */
export function stepLabel(taskId: string, objective: string | null): string {
  const text = objective ? dropSuffix(objective.trim(), ".") : "";
  if (text) return text.charAt(0).toUpperCase() + text.slice(1);
  const kind = withoutStepNumber(taskId).toLowerCase();
  const words = kind.replaceAll("_", " ");
  return STEP_WORDS[kind] ?? words.charAt(0).toUpperCase() + words.slice(1);
}

export type KeptNote = { noteId: string; text: string };

/** Rules the person gave in this turn that were kept as notes on the data source, in the order they were kept. */
export function keptNotes(events: SseEnvelope[]): KeptNote[] {
  const kept = new Map<string, string>();
  for (const e of events) {
    if (e.type === "tool.result" && e.payload.tool === "remember" && typeof e.payload.note_id === "string" && typeof e.payload.note === "string") {
      kept.set(e.payload.note_id, e.payload.note);
    }
  }
  return [...kept].map(([noteId, text]) => ({ noteId, text }));
}

export type DashboardEdit = { dashboardId: string; dashboardName: string; change: string };

export function dashboardEdits(events: SseEnvelope[]): DashboardEdit[] {
  return events.flatMap((e) =>
    e.type === "tool.result" &&
    e.payload.tool === "edit_dashboard" &&
    e.payload.ok === true &&
    typeof e.payload.dashboard_id === "string" &&
    typeof e.payload.change === "string"
      ? [{ dashboardId: e.payload.dashboard_id, dashboardName: String(e.payload.dashboard_name ?? ""), change: e.payload.change }]
      : [],
  );
}

export type ProposedCard = {
  part: string;
  title: string;
  shows: "figure" | "chart" | "table";
  value?: string;
  rows?: number;
  chart?: AnswerChart;
};
export type ProposedDashboard = { name: string; cards: ProposedCard[] };

/** The dashboard the answer laid out last, for the person to preview and create, or null when it proposed none. */
export function proposedDashboard(events: SseEnvelope[]): ProposedDashboard | null {
  const proposed = [...events].reverse().find((e) => e.type === "tool.result" && e.payload.tool === "propose_dashboard" && e.payload.dashboard);
  const dashboard = proposed?.payload.dashboard as Partial<ProposedDashboard> | undefined;
  if (!dashboard || typeof dashboard.name !== "string" || !Array.isArray(dashboard.cards)) return null;
  const cards = dashboard.cards.filter((card): card is ProposedCard => typeof card?.part === "string" && typeof card?.title === "string");
  return cards.length ? { name: dashboard.name, cards } : null;
}
