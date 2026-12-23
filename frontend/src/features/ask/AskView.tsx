"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "@/lib/toast";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE, ApiError, addRunMessage, apiFetch, cancelRun, clarifyRun, createRun, deleteRun, errorHint, errorMessage, newId } from "@/lib/api/client";
import { subscribeRunEvents, SseEnvelope } from "@/lib/sse";
import { useUiStore } from "@/lib/store";
import { type RoutingPreset, useRoutingPolicy } from "@/lib/routing";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { EvidencePanel } from "@/features/ask/EvidencePanel";
import { Icon } from "@/components/Icon";
import { DatasetSource } from "@/components/DatasetSource";
import { SectionRule } from "@/components/Rule";
import { Badge, FilterChips, Notice, SearchInput, SkeletonRows, btn, btnSm, chipBtnCls, cx, navActiveCls, navIdleCls, pageTitleCls, popoverCls } from "@/components/ui";
import {
  relativeTime,
  useHealth,
  useServerDown,
  useProviders,
  useSnapshots,
  useWorkspace,
  workspacePath,
} from "@/lib/workspace";
import { scrollBehavior } from "@/lib/motion";
import { citedSentence } from "@/lib/text";
import { setUrlParam } from "@/lib/url";
import { SampleDataButton } from "@/components/SampleDataButton";
import { SAMPLE_QUESTIONS, isSampleDataset } from "@/lib/sample";
import type { AnswerResultOnScreen, AssumptionFlip, AssumptionOut, CreatePinRequest, DashboardCardOnScreen, PinListOut, RunContextOut } from "@/lib/api/types";
import { outcomeLook } from "@/components/AnswerVerification";
import { AskComposer, ClarificationReply } from "@/features/ask/AskComposer";
import { AskThreadTurn } from "@/features/ask/AskThreadTurn";
import { PinToDialog, pinTitle, type PinTarget } from "@/features/dashboard/PinToDialog";
import {
  FINISHED_MESSAGES,
  HistoryFilter,
  MAX_LIVE_STREAMS,
  RunPage,
  STREAM_FLUSH_MS,
  Session,
  StoredRun,
  applyEvents,
  budgetCopy,
  failureOf,
  fromStored,
  isTerminal,
  statusLabel,
} from "@/features/ask/askTypes";
import type { RunMode } from "@/lib/types";

const FAILURE_DOT = { err: "bg-err-dot", warn: "bg-warn-dot", neutral: "bg-secondary" } as const;

const HistoryItem = React.memo(function HistoryItem({
  id,
  runId,
  question,
  status,
  outcome,
  errorCode,
  mode,
  createdAt,
  active,
  followUp,
  onSelect,
}: {
  id: string;
  runId: string | null;
  question: string;
  status: string;
  outcome: string | null;
  errorCode: string | null;
  mode: string;
  createdAt: string | null;
  active: boolean;
  followUp: boolean;
  onSelect: (id: string, runId: string | null) => void;
}) {
  const label = status === "completed" ? outcomeLook(outcome).label : status === "failed" ? failureOf(errorCode).label : statusLabel(status);
  const dot =
    status === "completed"
      ? outcomeLook(outcome).dot
      : status === "failed"
        ? FAILURE_DOT[failureOf(errorCode).tone]
        : isTerminal(status)
          ? null
          : "animate-pulse bg-warn-dot";
  return (
    <button
      type="button"
      aria-current={active ? "true" : undefined}
      onClick={() => onSelect(id, runId)}
      className={cx("block w-full rounded-md px-2 py-1 text-left text-ink transition-colors", active ? navActiveCls : navIdleCls)}
    >
      {followUp && <span className="sr-only">Follow-up: </span>}
      <span className={cx("line-clamp-2 text-sm leading-snug", active && "font-medium")}>{question}</span>
      {/* A dot only where a row needs a look (partly verified, failed, still running); a verified answer goes quiet. */}
      <span className="mt-0.5 flex items-center gap-1.5 text-xs text-secondary">
        {dot && <span aria-hidden="true" className={cx("h-1.5 w-1.5 rounded-full", dot)} />}
        {label} · {mode === "deep" ? "Deep" : "Quick"} · {relativeTime(createdAt)}
      </span>
    </button>
  );
});

/** A link can't be trusted to keep a question short; the composer enforces the server's own limit when it is sent. */
const MAX_QUESTION_CHARS_FROM_URL = 2000;

function AskUrlSync({
  onRunParam,
  onDatasetParam,
  onQuestionParam,
  onAboutCardParam,
}: {
  onRunParam: (runId: string | null) => void;
  onDatasetParam: (snapshotId: string) => void;
  onQuestionParam: (question: string) => void;
  onAboutCardParam: (cardId: string, title: string) => void;
}) {
  const searchParams = useSearchParams();
  const run = searchParams.get("run");
  const dataset = searchParams.get("dataset");
  const question = searchParams.get("q");
  const aboutCard = searchParams.get("about_card");
  const aboutTitle = searchParams.get("about_title");

  // "Ask about this card" on a dashboard arrives as ?about_card=: the next question is asked about that card.
  useEffect(() => {
    if (!aboutCard) return;
    onAboutCardParam(aboutCard, (aboutTitle || "A dashboard card").slice(0, MAX_QUESTION_CHARS_FROM_URL));
    const url = new URL(window.location.href);
    url.searchParams.delete("about_card");
    url.searchParams.delete("about_title");
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  }, [aboutCard, aboutTitle, onAboutCardParam]);
  const prevRun = useRef<string | null | undefined>(undefined);
  const prevDataset = useRef<string | null>(null);

  // A question typed on the landing page arrives as ?q=. It fills the question box once (it is never sent on its
  // own) and is then taken out of the address, so reloading the page doesn't put it back over later edits.
  useEffect(() => {
    if (!question) return;
    onQuestionParam(question.slice(0, MAX_QUESTION_CHARS_FROM_URL));
    const url = new URL(window.location.href);
    url.searchParams.delete("q");
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  }, [question, onQuestionParam]);

  useEffect(() => {
    if (prevRun.current !== run) {
      const first = prevRun.current === undefined;
      prevRun.current = run;
      if (!first || run) onRunParam(run);
    }
  }, [run, onRunParam]);

  useEffect(() => {
    if (dataset && dataset !== prevDataset.current) {
      prevDataset.current = dataset;
      onDatasetParam(dataset);
    }
  }, [dataset, onDatasetParam]);

  return null;
}

export function AskView() {
  const queryClient = useQueryClient();
  const { id: workspaceId } = useWorkspace();
  const draftQuestion = useUiStore((s) => s.draftQuestion);
  const setDraftQuestion = useUiStore((s) => s.setDraftQuestion);
  const runMode = useUiStore((s) => s.runMode);
  const setRunMode = useUiStore((s) => s.setRunMode);

  const routing = useRoutingPolicy(workspaceId);
  const health = useHealth();
  const serverDown = useServerDown();
  const providers = useProviders();
  const snapshotsQuery = useSnapshots();
  const runsQuery = useQuery({
    queryKey: ["runs", workspaceId],
    queryFn: () => apiFetch<RunPage>(workspacePath(workspaceId, "/runs")),
    // Poll only while a recent run is unfinished; an old "running" record is stale and must not poll forever.
    refetchInterval: (q) => {
      const now = Date.now();
      const ages = (q.state.data?.runs ?? [])
        .filter((r) => !isTerminal(r.status))
        .map((r) => now - (r.created_at ? Date.parse(r.created_at) : now));
      const youngest = ages.filter((a) => !Number.isNaN(a) && a < 60 * 60 * 1000);
      if (!youngest.length) return false;
      return Math.min(...youngest) < 5 * 60 * 1000 ? 8000 : 30000;
    },
  });
  const pinsQuery = useQuery({
    queryKey: ["pins", workspaceId],
    queryFn: () => apiFetch<PinListOut>(workspacePath(workspaceId, "/pins")),
  });

  const snapshots = useMemo(() => snapshotsQuery.data?.snapshots ?? [], [snapshotsQuery.data]);
  const approvedSnapshots = snapshots.filter((s) => s.approved);
  const [chosenSnapshot, setChosenSnapshot] = useState<string | null>(null);
  const snapshot = approvedSnapshots.find((s) => s.snapshot_id === chosenSnapshot) ?? approvedSnapshots[0] ?? null;
  const snapshotById = useMemo(() => new Map(snapshots.map((s) => [s.snapshot_id, s])), [snapshots]);

  const budget = budgetCopy(health.data?.run_limits?.[runMode]);
  const inputLimits = health.data?.input_limits;
  const [sessions, setSessions] = useState<Session[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [pendingRunParam, setPendingRunParam] = useState<string | null>(null);
  const [linkedRun, setLinkedRun] = useState<StoredRun | null>(null);
  const [linkedRunError, setLinkedRunError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<{ message: string; hint: string | null } | null>(null);
  const [pinningRunId, setPinningRunId] = useState<string | null>(null);
  const [pinnedRunIds, setPinnedRunIds] = useState<Set<string>>(() => new Set());
  const [pinError, setPinError] = useState<string | null>(null);
  const [pinTarget, setPinTarget] = useState<PinTarget | null>(null);
  const [clarificationSubmitting, setClarificationSubmitting] = useState(false);
  const [openEvidence, setOpenEvidence] = useState<{ runId: string; evidenceId: string } | null>(null);
  const [historyQuery, setHistoryQuery] = useState("");
  const [historyFilter, setHistoryFilter] = useState<HistoryFilter>("all");
  const [historyOpen, setHistoryOpen] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const closeEvidence = useCallback(() => setOpenEvidence(null), []);
  const handleOpenEvidence = useCallback((runId: string, evidenceId: string) => setOpenEvidence({ runId, evidenceId }), []);
  const closers = useRef(new Map<string, () => void>());
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const historyAsideRef = useRef<HTMLElement>(null);
  const historyButtonRef = useRef<HTMLButtonElement>(null);
  const dockRef = useRef<HTMLDivElement>(null);
  const followUpRef = useRef<HTMLTextAreaElement>(null);
  const turnRefs = useRef(new Map<string, HTMLElement | null>());
  const fetchedDetailsRef = useRef(new Set<string>());
  const unmounted = useRef(false);

  const handleUrlRun = useCallback((runId: string | null) => {
    setLinkedRunError(null);
    if (runId) {
      setPendingRunParam(runId);
    } else {
      setPendingRunParam(null);
      setActiveId(null);
      setOpenEvidence(null);
      setConfirmDeleteId(null);
      setPinError(null);
    }
  }, []);

  const handleUrlDataset = useCallback((datasetId: string) => {
    setChosenSnapshot(datasetId);
  }, []);

  const handleAboutCard = useCallback((cardId: string, title: string) => {
    setAbout({ request: { kind: "dashboard_card", card_id: cardId }, title });
    setActiveId(null);
  }, []);

  useEffect(() => {
    unmounted.current = false;
    const map = closers.current;
    return () => {
      unmounted.current = true;
      map.forEach((close) => close());
      map.clear();
    };
  }, []);

  const [olderRuns, setOlderRuns] = useState<{ runs: StoredRun[]; next: string | null | undefined }>({ runs: [], next: undefined });
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [olderError, setOlderError] = useState<string | null>(null);
  const [followUpDraft, setFollowUpDraft] = useState("");
  const [about, setAbout] = useState<{ request: AnswerResultOnScreen | DashboardCardOnScreen; title: string } | null>(null);
  // Messages sent too late for the answer being written: asked as the next question once it has finished.
  const queuedFollowUps = useRef(new Map<string, string[]>());
  const [liveMessage, setLiveMessage] = useState("");
  const olderCursor = olderRuns.next === undefined ? runsQuery.data?.next_before ?? null : olderRuns.next;

  async function loadOlderRuns() {
    if (!olderCursor || loadingOlder) return;
    setLoadingOlder(true);
    setOlderError(null);
    try {
      const page = await apiFetch<RunPage>(
        workspacePath(workspaceId, `/runs?before=${encodeURIComponent(olderCursor)}`)
      );
      setOlderRuns((prev) => ({ runs: [...prev.runs, ...page.runs], next: page.next_before }));
    } catch (err) {
      setOlderError(errorMessage(err, "Couldn't load older questions."));
    } finally {
      setLoadingOlder(false);
    }
  }

  // Merge saved runs: add unknown ones, and refresh status/answer of runs that aren't streaming here.
  useEffect(() => {
    const saved = runsQuery.data ? [...runsQuery.data.runs, ...olderRuns.runs, ...(linkedRun ? [linkedRun] : [])] : undefined;
    if (!saved) return;
    setSessions((prev) => {
      const byRun = new Map(saved.map((r) => [r.run_id, r]));
      const known = new Set(prev.map((s) => s.runId).filter((id): id is string => Boolean(id)));
      const updated = prev.map((s) => {
        if (!s.runId || s.streaming) return s;
        const r = byRun.get(s.runId);
        if (!r) return s;
        const serverAnswer = r.answer?.summary_markdown ?? "";
        const serverCharts = r.answer?.charts ?? s.charts;
        const sameCharts = serverCharts.map((c) => c.chart_id).join() === s.charts.map((c) => c.chart_id).join();
        const error = r.error ?? s.error;
        const errorCode = r.error_code ?? s.errorCode;
        const outcome = r.answer?.outcome ?? s.outcome;
        const followUps = r.answer?.follow_ups ?? s.followUps;
        const limitations = r.answer?.limitations ?? s.limitations;
        const prompt = r.clarification_prompt ?? null;
        const revision = r.clarification_revision ?? s.clarificationRevision;
        const assumptions = r.answer?.assumptions ?? s.assumptions;
        const context = r.context ?? s.context;
        if (
          r.status === s.status &&
          (!serverAnswer || serverAnswer === s.answer) &&
          sameCharts &&
          (r.conversation_id ?? null) === s.conversationId &&
          error === s.error &&
          errorCode === s.errorCode &&
          outcome === s.outcome &&
          followUps.join("\n") === s.followUps.join("\n") &&
          limitations.join("\n") === s.limitations.join("\n") &&
          prompt === s.clarificationPrompt &&
          revision === s.clarificationRevision &&
          JSON.stringify(assumptions) === JSON.stringify(s.assumptions) &&
          JSON.stringify(context) === JSON.stringify(s.context)
        ) return s;
        return {
          ...s,
          status: r.status,
          answer: serverAnswer || s.answer,
          charts: serverCharts,
          outcome,
          criteria: r.answer?.criteria ?? s.criteria,
          limitations,
          followUps,
          conversationId: r.conversation_id ?? s.conversationId,
          answerFromServer: Boolean(serverAnswer) || s.answerFromServer,
          error,
          errorCode,
          actionError: isTerminal(r.status) ? null : s.actionError,
          connectionLost: s.connectionLost && !isTerminal(r.status),
          clarificationPrompt: prompt,
          clarificationRevision: revision,
          assumptions,
          context,
        };
      });
      const added = saved.filter((r) => !known.has(r.run_id)).map(fromStored);
      return added.length || updated.some((s, i) => s !== prev[i]) ? [...updated, ...added] : prev;
    });
  }, [runsQuery.data, olderRuns.runs, linkedRun]);

  const pins = pinsQuery.data?.pins ?? [];
  useEffect(() => {
    setPinnedRunIds(new Set((pinsQuery.data?.pins ?? []).filter((pin) => !pin.part).map((pin) => pin.run_id)));
  }, [pinsQuery.data]);

  // Resolve ?run= once its session exists.
  useEffect(() => {
    if (!pendingRunParam) return;
    const match = sessions.find((s) => s.runId === pendingRunParam);
    if (match) {
      setActiveId(match.id);
      setPendingRunParam(null);
    }
  }, [pendingRunParam, sessions]);

  // A linked run older than the loaded pages is fetched on its own; one that no longer exists gets a notice.
  const pendingRunKnown = pendingRunParam !== null && sessions.some((s) => s.runId === pendingRunParam);
  useEffect(() => {
    if (!pendingRunParam || pendingRunKnown || !runsQuery.isSuccess) return;
    if ([...runsQuery.data.runs, ...olderRuns.runs].some((r) => r.run_id === pendingRunParam)) return;
    let stale = false;
    apiFetch<StoredRun>(workspacePath(workspaceId, `/runs/${encodeURIComponent(pendingRunParam)}`))
      .then((run) => {
        if (!stale) setLinkedRun(run);
      })
      .catch((err) => {
        if (stale) return;
        setPendingRunParam(null);
        setLinkedRunError(
          err instanceof ApiError && err.status === 404
            ? "That question isn't in this workspace's history. It may have been deleted."
            : errorMessage(err, "Couldn't open that question.")
        );
      });
    return () => {
      stale = true;
    };
  }, [pendingRunParam, pendingRunKnown, runsQuery.isSuccess, runsQuery.data, olderRuns.runs, workspaceId]);

  const patch = useCallback(
    (id: string, fn: (s: Session) => Partial<Session>) =>
      setSessions((prev) => prev.map((s) => (s.id === id ? { ...s, ...fn(s) } : s))),
    []
  );

  const pending = useRef(new Map<string, { events: SseEnvelope[]; timer: number }>());

  const flush = useCallback(
    (id: string) => {
      const queued = pending.current.get(id);
      if (!queued) return;
      pending.current.delete(id);
      window.clearTimeout(queued.timer);
      patch(id, (s) => applyEvents(s, queued.events));
    },
    [patch]
  );

  const enqueue = useCallback(
    (id: string, evt: SseEnvelope) => {
      const queued = pending.current.get(id);
      if (queued) queued.events.push(evt);
      else pending.current.set(id, { events: [evt], timer: window.setTimeout(() => flush(id), STREAM_FLUSH_MS) });
    },
    [flush]
  );

  const closeStream = useCallback(
    (id: string) => {
      flush(id);
      closers.current.get(id)?.();
      closers.current.delete(id);
    },
    [flush]
  );

  /** Subscribe a session to its run's events after `afterSeq`. One code path for live, resumed and replayed runs. */
  const attach = useCallback(
    (sessionId: string, runId: string, afterSeq: number) => {
      closeStream(sessionId);
      // Absolute URL: a path starting with "/" would resolve against the origin and drop the /api/v1 prefix.
      const url = `${API_BASE}${workspacePath(workspaceId, `/runs/${encodeURIComponent(runId)}/events`)}`;
      patch(sessionId, (s) => ({
        streaming: true,
        connectionLost: false,
        traceLoaded: true,
        answerFromServer: afterSeq === 0 ? s.answerFromServer || Boolean(s.answer) : s.answerFromServer,
      }));
      const close = subscribeRunEvents(url, afterSeq, {
        onEvent: (evt) => {
          enqueue(sessionId, evt);
          if (evt.type === "run.finished") {
            closeStream(sessionId);
            void queryClient.invalidateQueries({ queryKey: ["runs", workspaceId] });
            void queryClient.invalidateQueries({ queryKey: ["usage", workspaceId] });
            if (!fetchedDetailsRef.current.has(runId)) {
              fetchedDetailsRef.current.add(runId);
              void apiFetch<StoredRun>(workspacePath(workspaceId, `/runs/${encodeURIComponent(runId)}`))
                .then((detail) => {
                  if (unmounted.current) return;
                  const lims = detail.answer?.limitations;
                  if (Array.isArray(lims) && lims.length > 0) {
                    patch(sessionId, () => ({ limitations: lims }));
                  }
                })
                .catch(() => {});
            }
          }
        },
        onResetDraft: () => flush(sessionId),
        onDisconnected: () => {
          closers.current.delete(sessionId);
          patch(sessionId, (s) => (isTerminal(s.status) ? { streaming: false } : { streaming: false, connectionLost: true }));
        },
      });
      closers.current.set(sessionId, close);
      for (const [otherId] of closers.current) {
        if (closers.current.size <= MAX_LIVE_STREAMS) break;
        if (otherId === sessionId) continue;
        closeStream(otherId);
        patch(otherId, (s) =>
          isTerminal(s.status)
            ? { streaming: false }
            : { streaming: false, traceLoaded: false, events: [], lastSeq: 0, answer: "", answerFromServer: false }
        );
      }
    },
    [workspaceId, closeStream, enqueue, flush, patch, queryClient]
  );

  const active = sessions.find((s) => s.id === activeId) ?? null;
  const activeThread = useMemo(() => {
    if (!active) return [];
    if (!active.conversationId) return [active];
    return sessions
      .filter((s) => s.conversationId === active.conversationId)
      .sort((a, b) => (a.createdAt ?? "").localeCompare(b.createdAt ?? "") || a.id.localeCompare(b.id));
  }, [active, sessions]);
  const latestTurn = activeThread.length ? activeThread[activeThread.length - 1] : active;
  const hasDock = Boolean(latestTurn);

  // While the question box is docked at the bottom, the page keeps its height as scroll padding, so a control
  // reached with Tab (or a turn scrolled to) stops above the box instead of underneath it.
  useEffect(() => {
    const dock = dockRef.current;
    if (!hasDock || !dock) return;
    const root = document.documentElement;
    const update = () => {
      root.style.scrollPaddingBottom = `${dock.offsetHeight + (parseFloat(getComputedStyle(dock).bottom) || 0)}px`;
    };
    update();
    const watch = new ResizeObserver(update);
    watch.observe(dock);
    window.addEventListener("resize", update);
    return () => {
      watch.disconnect();
      window.removeEventListener("resize", update);
      root.style.scrollPaddingBottom = "";
    };
  }, [hasDock]);

  const watched = useRef<{ id: string | null; status: string | null }>({ id: null, status: null });
  const activeKey = active?.id ?? null;
  const activeStatus = active?.status ?? null;
  const activeOutcome = active?.outcome ?? null;

  useEffect(() => {
    const previous = watched.current;
    watched.current = { id: activeKey, status: activeStatus };
    if (previous.id !== activeKey) {
      setLiveMessage("");
      // Only a later turn is scrolled to; the first one is already at the top, under the History row.
      if (activeKey && activeThread.findIndex((t) => t.id === activeKey) > 0) {
        turnRefs.current.get(activeKey)?.scrollIntoView({ behavior: scrollBehavior(), block: "nearest" });
      }
      return;
    }
    const finished = activeStatus !== null && isTerminal(activeStatus);
    const wasRunning = previous.status !== null && !isTerminal(previous.status);
    if (finished && wasRunning) {
      const judged = activeStatus === "completed" && activeOutcome ? ` ${outcomeLook(activeOutcome).label}.` : "";
      setLiveMessage(`${FINISHED_MESSAGES[activeStatus] ?? ""}${judged}`);
    }
  }, [activeKey, activeStatus, activeOutcome, activeThread]);

  // Opening a conversation loads traces and single-run details (such as limitations) for its turns.
  useEffect(() => {
    for (const s of activeThread) {
      if (!s.runId) continue;
      if (s.status === "completed" && s.limitations.length === 0 && !fetchedDetailsRef.current.has(s.runId)) {
        const rid = s.runId;
        const sid = s.id;
        fetchedDetailsRef.current.add(rid);
        void apiFetch<StoredRun>(workspacePath(workspaceId, `/runs/${encodeURIComponent(rid)}`))
          .then((detail) => {
            if (unmounted.current) return;
            const lims = detail.answer?.limitations;
            if (Array.isArray(lims) && lims.length > 0) {
              patch(sid, () => ({ limitations: lims }));
            }
          })
          .catch(() => {});
      }
      if (!s.streaming && !closers.current.has(s.id) && !s.traceLoaded) {
        attach(s.id, s.runId, 0);
      }
    }
  }, [activeThread, workspaceId, attach, patch]);

  // Readiness: a provider key and an approved dataset are both required before asking.
  const anyProvider = providers.data ? providers.data.providers.some((p) => p.configured) : null;
  const hasApproved = snapshotsQuery.data ? approvedSnapshots.length > 0 : null;
  const blockers: { key: string; title: string; body: string; href: string; cta: string; sample?: boolean }[] = [];
  if (anyProvider === false) {
    blockers.push({
      key: "provider",
      title: "Connect an AI provider",
      body: "Stitch uses an AI service such as OpenAI, Anthropic or Gemini to write answers.",
      href: "/settings",
      cta: "Open Settings",
    });
  }
  if (hasApproved === false) {
    blockers.push({
      key: "data",
      title: snapshots.length ? "Approve a dataset" : "Connect your data",
      body: snapshots.length
        ? "Check what Ask can count in your data, then approve it."
        : "Upload a file or connect a Google Sheet on the Data page, or start with sample shop data.",
      href: "/data",
      cta: snapshots.length ? "Open Data" : "Add data",
      sample: !snapshots.length,
    });
  }
  const canAsk = blockers.length === 0 && Boolean(snapshot);
  // The start screen is laid out around the setup steps and sample questions, so it waits until both answers are in.
  const startKnown =
    (!providers.isPending || providers.failureCount > 0) && (!snapshotsQuery.isPending || snapshotsQuery.failureCount > 0);
  const showStart = !active && startKnown;

  const selectSession = useCallback((id: string, runId: string | null) => {
    setOpenEvidence(null);
    setPinError(null);
    setConfirmDeleteId(null);
    setActiveId(id);
    setHistoryOpen(false);
    setUrlParam("run", runId);
  }, []);

  async function startRun(
    question: string,
    target: {
      snapshotId: string;
      semanticVersionId?: string;
      followUpOf?: string;
      mode?: RunMode;
      about?: { request: AnswerResultOnScreen | DashboardCardOnScreen; title: string } | null;
      flip?: { assumption: AssumptionOut; choice: number };
    },
    restore: (question: string) => void
  ) {
    const context: RunContextOut | null =
      target.about || target.flip
        ? {
            added_messages: [],
            on_screen: target.about
              ? {
                  kind: target.about.request.kind,
                  title: target.about.title,
                  source_id: target.about.request.kind === "answer_result" ? target.about.request.run_id : target.about.request.card_id,
                }
              : null,
            changed_assumption: target.flip
              ? {
                  assumption_id: target.flip.assumption.assumption_id,
                  assumed: target.flip.assumption.assumed,
                  instead: target.flip.assumption.alternatives[target.flip.choice] ?? "",
                }
              : null,
          }
        : null;
    const flip: AssumptionFlip | undefined = target.flip ? { assumption_id: target.flip.assumption.assumption_id, choice: target.flip.choice } : undefined;
    const id = newId();
    const previousActiveId = activeId;
    const mode = target.mode ?? runMode;
    setSubmitError(null);
    setLinkedRunError(null);
    setConfirmDeleteId(null);
    setSessions((prev) => [
      {
        id,
        question,
        mode,
        runId: null,
        status: "queued",
        answer: "",
        charts: [],
        outcome: null,
        criteria: [],
        limitations: [],
        followUps: [],
        conversationId: target.followUpOf
          ? (sessions.find((s) => s.runId === target.followUpOf)?.conversationId ?? null)
          : null,
        answerFromServer: false,
        events: [],
        error: null,
        errorCode: null,
        actionError: null,
        createdAt: new Date().toISOString(),
        snapshotId: target.snapshotId,
        streaming: false,
        connectionLost: false,
        traceLoaded: true,
        lastSeq: 0,
        clarificationPrompt: null,
        clarificationRevision: 0,
        clarificationDraft: "",
        assumptions: [],
        context,
      },
      ...prev,
    ]);
    setActiveId(id);
    setOpenEvidence(null);
    setSubmitting(true);

    try {
      const res = await createRun(
        workspaceId,
        {
          question,
          mode,
          snapshot_id: target.snapshotId,
          semantic_version_id: target.semanticVersionId,
          follow_up_of: target.followUpOf,
          about: target.about?.request,
          flip,
        },
        newId()
      );
      if (unmounted.current) return;
      patch(id, () => ({ runId: res.run_id, status: res.status || "queued" }));
      attach(id, res.run_id, 0);
      setUrlParam("run", res.run_id);
      if (target.about) setAbout(null);
    } catch (err) {
      // Put the question back and stay on the active run for failed follow-ups so nothing typed is lost.
      setSessions((prev) => prev.filter((s) => s.id !== id));
      setActiveId(target.followUpOf ? previousActiveId : null);
      restore(question);
      setSubmitError({ message: errorMessage(err, "Couldn't start the run."), hint: errorHint(err) });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const question = draftQuestion.trim();
    if (!question || submitting || !canAsk || !snapshot) return;
    setDraftQuestion("");
    await startRun(
      question,
      { snapshotId: snapshot.snapshot_id, semanticVersionId: snapshot.semantic_version_id ?? undefined, about },
      setDraftQuestion
    );
  }

  async function handleFollowUp(e: React.FormEvent) {
    e.preventDefault();
    const question = followUpDraft.trim();
    const anchor = latestTurn ?? active;
    if (!question || submitting || !anchor?.runId) return;
    const targetSnapshotId =
      anchor.snapshotId && snapshotById.get(anchor.snapshotId)?.approved ? anchor.snapshotId : snapshot?.snapshot_id;
    if (!targetSnapshotId) return;
    setFollowUpDraft("");
    if (!isTerminal(anchor.status) && anchor.status !== "awaiting_input" && !about) {
      await addToAnswer(anchor, question);
      return;
    }
    await startRun(question, { snapshotId: targetSnapshotId, followUpOf: anchor.runId, about }, setFollowUpDraft);
  }

  /** Sends a message into the answer being written, or holds it as the next question once the answer has moved on. */
  async function addToAnswer(anchor: Session, text: string) {
    if (!anchor.runId) return;
    setSubmitError(null);
    try {
      await addRunMessage(workspaceId, anchor.runId, text);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        queuedFollowUps.current.set(anchor.id, [...(queuedFollowUps.current.get(anchor.id) ?? []), text]);
        setLiveMessage("This answer is almost written; your message will be asked next.");
        return;
      }
      setFollowUpDraft(text);
      setSubmitError({ message: errorMessage(err, "Couldn't add the message."), hint: errorHint(err) });
    }
  }

  const startRunRef = useRef(startRun);
  startRunRef.current = startRun;
  useEffect(() => {
    for (const [sessionId, texts] of queuedFollowUps.current) {
      const done = sessions.find((s) => s.id === sessionId);
      if (!done || !isTerminal(done.status) || !done.runId || !done.snapshotId) continue;
      queuedFollowUps.current.delete(sessionId);
      void startRunRef.current(texts.join("\n"), { snapshotId: done.snapshotId, followUpOf: done.runId }, setFollowUpDraft);
    }
  }, [sessions]);

  function askAbout(target: Session, evidenceId: string, title: string) {
    if (!target.runId) return;
    setAbout({ request: { kind: "answer_result", run_id: target.runId, evidence_id: evidenceId }, title });
    followUpRef.current?.focus();
  }

  function flipAssumption(target: Session, assumption: AssumptionOut, choice: number) {
    const targetId = target.snapshotId && snapshotById.get(target.snapshotId)?.approved ? target.snapshotId : snapshot?.snapshot_id;
    if (!targetId || !target.runId) return;
    void startRun(target.question, { snapshotId: targetId, followUpOf: target.runId, flip: { assumption, choice } }, setFollowUpDraft);
  }

  async function handleCancel(target: Session) {
    if (!target.runId) return;
    const id = target.id;
    patch(id, () => ({ actionError: null }));
    try {
      const r = await cancelRun(workspaceId, target.runId);
      patch(id, () => ({ status: r.status }));
      void queryClient.invalidateQueries({ queryKey: ["runs", workspaceId] });
      if (isTerminal(r.status)) closeStream(id);
    } catch (err) {
      patch(id, () => ({ actionError: errorMessage(err, "Couldn't stop the run.") }));
    }
  }

  async function handleConfirmDelete(target: Session) {
    if (!target.runId) return;
    const { id, runId } = target;
    setConfirmDeleteId(null);
    patch(id, () => ({ actionError: null }));
    try {
      await deleteRun(workspaceId, runId);
      closeStream(id);
      setOlderRuns((prev) => ({ ...prev, runs: prev.runs.filter((r) => r.run_id !== runId) }));
      queryClient.setQueryData<RunPage>(["runs", workspaceId], (page) =>
        page ? { ...page, runs: page.runs.filter((r) => r.run_id !== runId) } : page
      );
      setSessions((prev) => prev.filter((s) => s.id !== id));
      if (activeId === id) {
        const nextTurn = activeThread.find((t) => t.id !== id) ?? null;
        setActiveId(nextTurn ? nextTurn.id : null);
        setUrlParam("run", nextTurn?.runId ?? null);
      }
      if (openEvidence?.runId === runId) setOpenEvidence(null);
      void queryClient.invalidateQueries({ queryKey: ["pins", workspaceId] });
    } catch (err) {
      patch(id, () => ({ actionError: errorMessage(err, "Couldn't delete this question.") }));
    }
  }

  async function handleClarificationSubmit(target: Session, e: React.FormEvent) {
    e.preventDefault();
    if (!target.runId || !target.clarificationPrompt || clarificationSubmitting) return;
    const answer = target.clarificationDraft.trim();
    if (!answer) return;
    const id = target.id;
    setClarificationSubmitting(true);
    patch(id, () => ({ actionError: null }));
    try {
      const result = await clarifyRun(
        workspaceId,
        target.runId,
        target.clarificationRevision,
        answer
      );
      patch(id, () => ({
        status: result.status,
        clarificationRevision: result.revision,
        clarificationPrompt: null,
        clarificationDraft: "",
      }));
      void queryClient.invalidateQueries({ queryKey: ["runs", workspaceId] });
      if (!closers.current.has(id)) attach(id, target.runId, target.lastSeq);
    } catch (err) {
      patch(id, () => ({ actionError: errorMessage(err, "Couldn't send your clarification.") }));
      void queryClient.invalidateQueries({ queryKey: ["runs", workspaceId] });
    } finally {
      setClarificationSubmitting(false);
    }
  }

  async function handlePin(target: Session) {
    if (!target.runId || target.status !== "completed" || pinnedRunIds.has(target.runId)) return;
    const runId = target.runId;
    setPinningRunId(runId);
    setPinError(null);
    try {
      await apiFetch(workspacePath(workspaceId, "/pins"), {
        method: "POST",
        body: JSON.stringify({
          title: pinTitle(target.question, inputLimits?.max_pin_title_chars),
          question_text: target.question,
          run_id: runId,
        } satisfies CreatePinRequest),
      });
      setPinnedRunIds((previous) => new Set(previous).add(runId));
      toast("Pinned to Dashboard.");
      await queryClient.invalidateQueries({ queryKey: ["pins", workspaceId] });
    } catch (err) {
      setPinError(errorMessage(err, "Couldn't pin this answer."));
    } finally {
      setPinningRunId(null);
    }
  }

  function handleRetry(target: Session, mode?: RunMode) {
    const targetId = target.snapshotId && snapshotById.get(target.snapshotId)?.approved ? target.snapshotId : snapshot?.snapshot_id;
    if (!targetId) return;
    const followUpOf = sessions
      .filter(
        (s) =>
          s.id !== target.id &&
          s.runId &&
          target.conversationId &&
          s.conversationId === target.conversationId &&
          (s.createdAt ?? "") <= (target.createdAt ?? "\uffff")
      )
      .sort((a, b) => (b.createdAt ?? "").localeCompare(a.createdAt ?? ""))[0]?.runId;
    void startRun(
      target.question,
      { snapshotId: targetId, mode, followUpOf: followUpOf ?? undefined },
      followUpOf ? setFollowUpDraft : setDraftQuestion
    );
  }

  function startNew() {
    setActiveId(null);
    setOpenEvidence(null);
    setConfirmDeleteId(null);
    setPinError(null);
    setUrlParam("run", null);
    requestAnimationFrame(() => textareaRef.current?.focus());
  }

  const sortedSessions = useMemo(
    () => [...sessions].sort((a, b) => (b.createdAt ?? "").localeCompare(a.createdAt ?? "")),
    [sessions]
  );
  const hq = historyQuery.trim().toLowerCase();
  // The chip counts follow the search, so they always add up to what the list can show.
  const searched = hq ? sortedSessions.filter((s) => s.question.toLowerCase().includes(hq)) : sortedSessions;
  const historyCounts = {
    all: searched.length,
    done: searched.filter((s) => s.status === "completed").length,
    running: searched.filter((s) => !isTerminal(s.status)).length,
    failed: searched.filter((s) => s.status === "failed" || s.status === "cancelled").length,
  };
  const visibleHistory = searched.filter((s) => {
    if (historyFilter === "done") return s.status === "completed";
    if (historyFilter === "running") return !isTerminal(s.status);
    if (historyFilter === "failed") return s.status === "failed" || s.status === "cancelled";
    return true;
  });

  const threads: Session[][] = [];
  const threadByKey = new Map<string, Session[]>();
  for (const s of visibleHistory) {
    const key = s.conversationId ?? s.id;
    let thread = threadByKey.get(key);
    if (!thread) {
      thread = [];
      threadByKey.set(key, thread);
      threads.push(thread);
    }
    thread.unshift(s);
  }

  const changePreset = (preset: RoutingPreset) =>
    routing.update({ preset }, { onSuccess: () => toast("Preference saved."), onError: (err) => toast(errorMessage(err, "Couldn't save the preference.")) });
  const activeDataset = active?.snapshotId ? snapshotById.get(active.snapshotId) : undefined;
  const composer = (
    <AskComposer
      variant="new"
      value={draftQuestion}
      onChange={setDraftQuestion}
      onSubmit={handleSubmit}
      textareaRef={textareaRef}
      runMode={runMode}
      onRunModeChange={setRunMode}
      snapshots={snapshots}
      approvedCount={approvedSnapshots.length}
      selectedSnapshot={snapshot ?? undefined}
      onSnapshotChange={setChosenSnapshot}
      snapshotsLoading={snapshotsQuery.isLoading}
      canAsk={canAsk}
      submitting={submitting}
      preset={routing.data?.preset ?? null}
      onPresetChange={changePreset}
      maxLength={inputLimits?.max_question_chars}
      budget={budget}
      healthError={health.isError}
      serverDown={serverDown}
      setupPending={blockers.length > 0 && !serverDown}
      aboutTitle={about?.title ?? null}
      onClearAbout={() => setAbout(null)}
    />
  );

  const historyItem = (s: Session, followUp = false) => (
    <HistoryItem
      id={s.id}
      runId={s.runId}
      question={s.question}
      status={s.status}
      outcome={s.outcome}
      errorCode={s.errorCode}
      mode={s.mode}
      createdAt={s.createdAt}
      active={s.id === activeId}
      followUp={followUp}
      onSelect={selectSession}
    />
  );

  const showHistoryControls = sortedSessions.length > 0 || Boolean(hq) || historyFilter !== "all";
  // Below 1280px the history is a drop-down panel: Escape or a click elsewhere closes it, like a menu.
  useEffect(() => {
    if (!historyOpen) return;
    const onPointer = (e: PointerEvent) => {
      if (!historyAsideRef.current?.contains(e.target as Node)) setHistoryOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      // The search box uses Escape to clear its text first; only an unhandled Escape closes the panel.
      if (e.key !== "Escape" || e.defaultPrevented) return;
      setHistoryOpen(false);
      historyButtonRef.current?.focus();
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [historyOpen]);

  const history = (
    <nav aria-label="Question history" className="space-y-2 xl:flex xl:min-h-0 xl:flex-1 xl:flex-col">
      {showHistoryControls && (
        <>
          <SectionRule heading="p" label="History" meta={historyCounts.all} className="pt-1 max-xl:hidden" />
          <SearchInput dense label="Search history" placeholder="Search questions" value={historyQuery} onChange={setHistoryQuery} />
          <FilterChips
            fill
            label="Filter history"
            value={historyFilter}
            onChange={setHistoryFilter}
            options={[
              { value: "all", label: "All", count: historyCounts.all },
              { value: "done", label: "Done", count: historyCounts.done },
              // "Running 0" is noise: the chip shows only while something is running, or while it is the filter.
              ...(historyCounts.running > 0 || historyFilter === "running" ? [{ value: "running" as const, label: "Running", count: historyCounts.running }] : []),
              { value: "failed", label: "Failed", count: historyCounts.failed },
            ]}
          />
        </>
      )}
      {sortedSessions.length === 0 && runsQuery.isLoading && !serverDown ? (
        <SkeletonRows rows={5} rowClassName="h-11" />
      ) : sortedSessions.length === 0 ? (
        <p className="px-1 py-2 text-xs leading-relaxed text-secondary" role={runsQuery.error && !serverDown ? "alert" : undefined}>
          {serverDown
            ? "History will appear once the server is back."
            : runsQuery.error
            ? `Couldn't load history: ${errorMessage(runsQuery.error)}`
            : "Your questions will appear here."}
        </p>
      ) : visibleHistory.length === 0 ? (
        <p className="px-1 py-2 text-xs text-secondary">No questions match.</p>
      ) : (
        // In the panel below 1280px the list stops at half the window; in the rail it fills the height left and scrolls.
        <ul className="max-h-[50vh] space-y-0.5 overflow-y-auto xl:max-h-none xl:min-h-0 xl:flex-1">
          {threads.map((thread) => (
            <li key={thread[0].id}>
              {thread.length === 1 ? (
                historyItem(thread[0])
              ) : (
                <ul aria-label={`Conversation: ${thread[0].question}`} className="space-y-0.5">
                  {thread.map((s, i) => (
                    <li key={s.id} className={i > 0 ? "ml-2.5 border-l border-border pl-1.5" : undefined}>
                      {historyItem(s, i > 0)}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      {olderError && (
        <p role="alert" className="px-1 text-xs text-err">
          {olderError}
        </p>
      )}
      {olderCursor && (
        <button type="button" onClick={() => void loadOlderRuns()} disabled={loadingOlder} className={cx(btn.ghost, "mt-1 w-full")}>
          {loadingOlder ? "Loading…" : "Load older questions"}
        </button>
      )}
    </nav>
  );

  function jumpToHistory() {
    const target = Array.from(
      historyAsideRef.current?.querySelectorAll<HTMLElement>("button, input, a[href]") ?? [],
    ).find((el) => el.offsetParent !== null);
    target?.focus();
  }

  return (
    // History is a full-height second rail from 1280px (DOM order keeps the question first; the skip button below reaches
    // history directly). Below that the conversation gets the full width and history folds behind a button, so
    // the reading column doesn't shrink to ~450px on 1024-1280px laptops.
    // Both stay even while history is empty or loading, so the page never jumps when the list arrives.
    <div className="relative grid grid-cols-1 items-start gap-6 xl:grid-cols-[248px_minmax(0,1fr)] xl:gap-10">
      <Suspense fallback={null}>
        <AskUrlSync onRunParam={handleUrlRun} onDatasetParam={handleUrlDataset} onQuestionParam={setDraftQuestion} onAboutCardParam={handleAboutCard} />
      </Suspense>
      <p className="sr-only" aria-live="polite">
        {liveMessage}
      </p>
      {active && <h1 className="sr-only">Ask Stitch</h1>}
      {(active || showHistoryControls) && (
        // History is drawn first but comes after the whole conversation in the tab order; this lets keyboard users
        // get there in one step. Out of flow (sr-only, then absolute while focused) so it never shifts the layout.
        <button
          type="button"
          onClick={jumpToHistory}
          className={cx(
            btn.secondary,
            "sr-only focus:not-sr-only focus:absolute focus:left-1/2 focus:top-0 focus:z-20 focus:-translate-x-1/2",
          )}
        >
          Jump to question history
        </button>
      )}
      <div
        className={cx(
          "mx-auto w-full min-w-0 max-w-[760px]",
          // Before the first question the start screen fills the viewport left after the shell's chrome: centred
          // from tablet up, and on phones the question box sits at the bottom within thumb reach.
          // In a thread the column is at least as tall as the window too, so a short thread's question box sits at the
          // bottom (mt-auto below) instead of floating under the answer.
          active
            ? "flex min-h-[calc(100dvh-9.5rem)] flex-col sm:min-h-[calc(100dvh-8rem)] md:min-h-[calc(100dvh-4rem)]"
            : "flex min-h-[calc(100dvh-14rem)] flex-col gap-4 sm:min-h-[calc(100dvh-13rem)] sm:justify-center sm:pb-[6vh] md:min-h-[calc(100dvh-8rem)] xl:min-h-[calc(100dvh-4rem)]"
        )}
      >
        {showStart && (
          <header className="relative isolate flex flex-1 flex-col items-center justify-center gap-3 py-4 text-center sm:flex-none sm:pb-2 sm:pt-0">
            <div aria-hidden="true" className="bg-dot-grid pointer-events-none absolute -inset-x-4 -bottom-4 top-0 -z-10 sm:-inset-x-5 md:-inset-x-6" />
            <h1 className={pageTitleCls}>What would you like to know?</h1>
            <p className="max-w-[560px] text-base leading-relaxed text-secondary">
              Ask in your own words. Every number in the answer shows where it came from.
            </p>
          </header>
        )}

        {showStart && blockers.length > 0 && !serverDown && (
          <section aria-label="Setup" className="rounded-xl border border-border bg-surface p-3.5 sm:p-4">
            <h2 className="text-md font-semibold">Before your first question</h2>
            <ol className="mt-2.5 space-y-1.5">
              {blockers.map((b, i) => (
                <li key={b.key} className="flex flex-wrap items-center gap-x-3 gap-y-2.5 rounded-lg bg-panel px-3 py-2.5">
                  <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent text-xs font-semibold text-on-accent" aria-hidden="true">
                    {i + 1}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-base font-medium text-ink">{b.title}</span>
                    <span className="block text-xs text-secondary">{b.body}</span>
                  </span>
                  <span className="flex basis-full flex-wrap items-center gap-2 pl-9 sm:basis-auto sm:pl-0">
                    {b.sample && (
                      <SampleDataButton
                        className={btnSm.secondary}
                        onImported={(snap) => setChosenSnapshot(snap.snapshot_id)}
                      />
                    )}
                    <Link href={b.href} className={i === 0 ? btnSm.primary : btnSm.secondary}>
                      {b.cta}
                    </Link>
                  </span>
                </li>
              ))}
            </ol>
          </section>
        )}

        {showStart && composer}
        {showStart && isSampleDataset(snapshot) && (
          <section aria-label="Example questions" className="space-y-2">
            <p className="text-xs text-secondary">Questions to try on the sample data:</p>
            <ul className="flex flex-wrap gap-2">
              {SAMPLE_QUESTIONS.map((q) => (
                <li key={q}>
                  <button
                    type="button"
                    className={chipBtnCls}
                    onClick={() => {
                      setDraftQuestion(q);
                      textareaRef.current?.focus();
                    }}
                  >
                    {q}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {/* In a conversation the same message appears just above the pinned question box, where the user is typing. */}
        {submitError && showStart && (
          <Notice tone="err" title={submitError.message}>
            {submitError.hint}
          </Notice>
        )}
        {linkedRunError && showStart && <Notice tone="warn" title={linkedRunError} />}

        {active && (
          <div className="flex flex-1 flex-col gap-6">
            {/* One quiet line of context; "New question" lives at the top of the history column. */}
            <div className="flex min-w-0 flex-wrap items-center gap-2 border-b border-border pb-3 text-xs text-secondary">
              {activeDataset ? (
                <DatasetSource snapshot={activeDataset} className="font-medium text-ink" />
              ) : latestTurn?.snapshotId && !snapshotsQuery.isLoading ? (
                <Badge tone="neutral">Removed dataset</Badge>
              ) : null}
              <span>
                {activeThread.length} {activeThread.length === 1 ? "question" : "questions"}
              </span>
            </div>

            {pinError && <Notice tone="err" title={pinError} />}

            <div className="space-y-10">
              {activeThread.map((turn, idx) => (
                <AskThreadTurn
                  key={turn.id}
                  session={turn}
                  turnIndex={idx}
                  isFocusedTurn={turn.id === active.id}
                  isLatestTurn={idx === activeThread.length - 1}
                  snapshotsLoading={snapshotsQuery.isLoading}
                  snapshotById={snapshotById}
                  fallbackSnapshot={snapshot ?? undefined}
                  workspaceId={workspaceId}
                  canAsk={canAsk}
                  submitting={submitting}
                  pinningRunId={pinningRunId}
                  pinnedRunIds={pinnedRunIds}
                  pins={pins.filter((pin) => pin.run_id === turn.runId)}
                  confirmDeleteId={confirmDeleteId}
                  registerRef={(el) => {
                    if (el) turnRefs.current.set(turn.id, el);
                    else turnRefs.current.delete(turn.id);
                  }}
                  onPin={(s) => void handlePin(s)}
                  onPinTo={(s, part) => s.runId && setPinTarget({ runId: s.runId, question: s.question, charts: s.charts ?? [], part })}
                  onCancel={handleCancel}
                  onRequestDelete={(s) => setConfirmDeleteId(s.id)}
                  onConfirmDelete={(s) => void handleConfirmDelete(s)}
                  onCancelDelete={() => setConfirmDeleteId(null)}
                  onRetry={handleRetry}
                  onAskDifferently={() => followUpRef.current?.focus()}
                  onReconnect={(s) => s.runId && attach(s.id, s.runId, s.lastSeq)}
                  onOpenEvidence={handleOpenEvidence}
                  onAskAbout={askAbout}
                  onFlipAssumption={flipAssumption}
                  onAskSuggestion={(suggestion, s) => {
                    const targetId =
                      s.snapshotId && snapshotById.get(s.snapshotId)?.approved ? s.snapshotId : snapshot?.snapshot_id;
                    if (!targetId || !s.runId) return;
                    void startRun(suggestion, { snapshotId: targetId, followUpOf: s.runId }, setFollowUpDraft);
                  }}
                />
              ))}
            </div>

            {latestTurn && (
              // Pinned to the bottom of the viewport (above the phone tab bar) so the next question is always in
              // reach; the canvas-coloured fade lets the thread scroll underneath it.
              <div
                ref={dockRef}
                className="sticky bottom-[calc(3.5rem+env(safe-area-inset-bottom))] z-10 -mx-2 mt-auto bg-gradient-to-t from-canvas from-80% to-canvas/0 px-2 pb-3 pt-5 sm:bottom-0 sm:pb-5">
                {submitError && (
                  <Notice tone="err" title={submitError.message} className="mb-2">
                    {submitError.hint}
                  </Notice>
                )}
                {latestTurn.status === "awaiting_input" && latestTurn.clarificationPrompt ? (
                  <ClarificationReply
                    value={latestTurn.clarificationDraft}
                    onChange={(draft) => patch(latestTurn.id, () => ({ clarificationDraft: draft }))}
                    onSubmit={(e) => void handleClarificationSubmit(latestTurn, e)}
                    submitting={clarificationSubmitting}
                    maxLength={inputLimits?.max_clarification_chars}
                  />
                ) : latestTurn.runId ? (
                  // While the answer is still being written the box waits; after a failure it asks the question another
                  // way. Either way it stays in this conversation instead of starting a new one.
                  <AskComposer
                    variant="followup"
                    textareaRef={followUpRef}
                    value={followUpDraft}
                    onChange={setFollowUpDraft}
                    onSubmit={(e) => void handleFollowUp(e)}
                    runMode={runMode}
                    onRunModeChange={setRunMode}
                    snapshots={snapshots}
                    approvedCount={approvedSnapshots.length}
                    selectedSnapshot={
                      (latestTurn.snapshotId ? snapshotById.get(latestTurn.snapshotId) : undefined) ?? snapshot ?? undefined
                    }
                    onSnapshotChange={setChosenSnapshot}
                    snapshotsLoading={snapshotsQuery.isLoading}
                    canAsk={canAsk || approvedSnapshots.length > 0}
                    submitting={submitting}
                    isWorking={!isTerminal(latestTurn.status)}
                    afterFailure={latestTurn.status === "failed" || latestTurn.status === "cancelled"}
                    datasetRemoved={
                      Boolean(latestTurn.snapshotId) &&
                      !snapshotsQuery.isLoading &&
                      !snapshotById.get(latestTurn.snapshotId ?? "")
                    }
                    maxLength={inputLimits?.max_question_chars}
                    serverDown={serverDown}
                    aboutTitle={about?.title ?? null}
                    onClearAbout={() => setAbout(null)}
                  />
                ) : (
                  composer
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* From 1280px history is a column beside the conversation. Below that it is a panel that drops from the
          History button, sized like a menu, instead of spreading across the page and pushing everything down. */}
      <aside
        ref={historyAsideRef}
        className="relative order-first space-y-3 xl:sticky xl:top-0 xl:-my-[var(--shell-y)] xl:-ml-[var(--shell-x)] xl:flex xl:h-[100dvh] xl:flex-col xl:border-r xl:border-border xl:bg-sidebar/40 xl:px-5 xl:py-[var(--shell-y)] dark:xl:bg-transparent"
      >
        <div className="flex items-center gap-2">
          <button type="button" onClick={startNew} className={cx(btn.secondary, "xl:flex-1", !active && "hidden")}>
            <Icon name="plus" className="h-3.5 w-3.5" />
            New question
          </button>
          <button
            ref={historyButtonRef}
            type="button"
            className={cx(btn.secondary, "ml-auto xl:hidden")}
            aria-expanded={historyOpen}
            aria-controls="ask-history"
            onClick={() => setHistoryOpen((o) => !o)}
          >
            <Icon name="clock" className="h-3.5 w-3.5" />
            History{sortedSessions.length ? ` (${sortedSessions.length})` : ""}
          </button>
        </div>
        <div
          id="ask-history"
          className={cx(
            historyOpen ? "block animate-pop-in" : "hidden",
            "absolute right-0 top-full z-30 w-[min(380px,calc(100vw-2rem))] origin-top-right p-3",
            popoverCls,
            "xl:static xl:z-auto xl:flex xl:min-h-0 xl:w-auto xl:flex-1 xl:animate-none xl:flex-col xl:rounded-none xl:border-0 xl:bg-transparent xl:p-0 xl:shadow-none",
          )}
        >
          {history}
        </div>
      </aside>

      {openEvidence && (
        <ErrorBoundary key={openEvidence.runId} title="This evidence couldn't be shown">
          <EvidencePanel
            workspaceId={workspaceId}
            source={`/runs/${encodeURIComponent(openEvidence.runId)}`}
            evidenceId={openEvidence.evidenceId}
            quote={citedSentence(sessions.find((t) => t.runId === openEvidence.runId)?.answer ?? "", openEvidence.evidenceId)}
            onOpen={(evidenceId) => handleOpenEvidence(openEvidence.runId, evidenceId)}
            onClose={closeEvidence}
          />
        </ErrorBoundary>
      )}
      <PinToDialog target={pinTarget} pins={pins} onClose={() => setPinTarget(null)} />
    </div>
  );
}
