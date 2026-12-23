"use client";

import { dropSuffix } from "@/lib/scan";
import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AnswerCharts } from "@/components/AnswerCharts";
import { AnswerVerification, OutcomeBadge } from "@/components/AnswerVerification";
import { RuleLabel } from "@/components/Rule";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Icon } from "@/components/Icon";
import { EvidenceContext, SafeMarkdown } from "@/components/SafeMarkdown";
import { Badge, Notice, Skeleton, Spinner, btn, btnSm, chipBtnCls, coarseTallCls, cx, dangerConfirmBtnCls, textBtnCls, textBtnLgCls } from "@/components/ui";
import { AnswerMenu } from "@/features/ask/AnswerMenu";
import { DashboardProposal } from "@/features/ask/DashboardProposal";
import { DashboardEdits } from "@/features/ask/DashboardEdits";
import { KeptNotes } from "@/features/ask/KeptNotes";
import {
  BUDGET_RESOURCES,
  OPERATION_LABELS,
  addedMessages,
  ROUTE_LABELS,
  type Session,
  eventSummary,
  failureOf,
  isTerminal,
  dashboardEdits,
  keptNotes,
  proposedDashboard,
  statusLabel,
  statusTone,
  stepLabel,
  taskName,
} from "@/features/ask/askTypes";
import type { PinRef } from "@/features/dashboard/PinToDialog";
import type { AssumptionOut, SnapshotOut, TaskRecordListOut } from "@/lib/api/types";
import { apiFetch } from "@/lib/api/client";
import { dashboardHref, useDashboards } from "@/lib/api/dashboards";
import { isSourceTool, progressSteps } from "@/lib/progress";
import { citationNumbers, stripEvidenceIds } from "@/lib/text";
import { toast } from "@/lib/toast";
import type { RunMode } from "@/lib/types";
import { datasetLabel, relativeTime, workspacePath } from "@/lib/workspace";
import type { SseEnvelope } from "@/lib/sse";

export function RunProgress({
  events,
  workspaceId,
  runId,
  status,
  mode,
  showInitial,
}: {
  events: SseEnvelope[];
  workspaceId: string;
  runId: string | null;
  status: string;
  mode: RunMode;
  showInitial: boolean;
}) {
  const changes = events.filter((e) => e.type === "task.status" || e.type === "plan.updated").length;
  const records = useQuery({
    queryKey: ["run-tasks", workspaceId, runId, changes],
    queryFn: () => apiFetch<TaskRecordListOut>(workspacePath(workspaceId, `/runs/${encodeURIComponent(runId!)}/tasks`)),
    enabled: Boolean(runId) && changes > 0,
    placeholderData: (previous) => previous,
  });
  const steps = progressSteps(events, records.data?.tasks);
  if (!steps.length) {
    if (!showInitial) return null;
    return (
      <p className="flex items-center gap-2.5 text-sm text-secondary">
        <span aria-hidden="true" className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-warn-dot" />
        <span>{status === "queued" ? "Queued…" : mode === "deep" ? "Planning the investigation…" : "Preparing query…"}</span>
      </p>
    );
  }
  return (
    <ol className="space-y-1.5" aria-label="Progress">
      {steps.map(({ taskId: t, status: st, queries, objective }) => (
        <li key={t} className="flex animate-fade-in items-center gap-2.5 text-sm">
          {/* A finished step's dot turns into a check mark; both markers take the same 14px. */}
          {st === "completed" ? (
            <span aria-hidden="true" className="flex h-3.5 w-3.5 shrink-0 animate-check-in items-center justify-center rounded-full bg-ok-dot text-white">
              <Icon name="check" className="h-2.5 w-2.5" strokeWidth={3} />
            </span>
          ) : (
            <span
              aria-hidden="true"
              className={cx(
                "mx-[3px] h-2 w-2 shrink-0 rounded-full",
                st === "failed" ? "bg-err-dot" : st === "running" ? "animate-pulse bg-warn-dot" : "bg-border-strong",
              )}
            />
          )}
          <span className={cx("min-w-0 truncate", st === "pending" ? "text-secondary" : "text-ink")} title={stepLabel(t, objective)}>
            {stepLabel(t, objective)}
          </span>
          <span className="shrink-0 text-xs text-secondary">
            {st === "running"
              ? "working"
              : st === "completed"
                ? "done"
                : st === "failed"
                  ? "failed"
                  : st === "superseded"
                    ? "replaced"
                    : st === "cancelled"
                      ? "skipped"
                      : "waiting"}
            {queries ? ` · ${queries} quer${queries === 1 ? "y" : "ies"}` : ""}
          </span>
        </li>
      ))}
    </ol>
  );
}

/** Why a question failed, in the server's own words, and what can be done about it. */
function FailureNotice({
  session: s,
  canRetry,
  submitting,
  onRetry,
  onAskDifferently,
}: { session: Session; canRetry: boolean } & Pick<AskThreadTurnProps, "submitting" | "onRetry" | "onAskDifferently">) {
  const failure = failureOf(s.errorCode);
  const narrowInQuick = failure.next === "narrow" && s.mode === "deep";
  return (
    <Notice
      tone={failure.tone}
      title={failure.title}
      action={
        <>
          {failure.next === "settings" && (
            <Link href={`/settings#${failure.settings}`} className={btn.secondary}>
              Open Settings
            </Link>
          )}
          {narrowInQuick && canRetry && (
            <button type="button" className={btn.secondary} disabled={submitting} onClick={() => onRetry(s, "quick")}>
              Ask again in Quick mode
            </button>
          )}
          {(failure.next === "rephrase" || failure.next === "narrow") && !narrowInQuick && (
            <button type="button" className={btn.secondary} onClick={onAskDifferently}>
              Ask differently
            </button>
          )}
          {(failure.next === "retry" || failure.next === "settings") && canRetry && (
            <button
              type="button"
              className={failure.next === "retry" ? btn.secondary : textBtnLgCls}
              disabled={submitting}
              onClick={() => onRetry(s)}
            >
              Retry question
            </button>
          )}
          {failure.next === "narrow" && failure.settings && (
            <Link href={`/settings#${failure.settings}`} className={textBtnLgCls}>
              Spending limit
            </Link>
          )}
        </>
      }
    >
      {s.error && <p className="break-words">{s.error}</p>}
      <p>{failure.hint}</p>
    </Notice>
  );
}

/** The quiet toggles at the right of an answer's footer row (Sources, Technical details). */
const toggleCls = `inline-flex min-h-[32px] ${coarseTallCls} items-center gap-1.5 px-1 text-sm text-secondary transition-colors hover:text-ink`;

interface AskThreadTurnProps {
  session: Session;
  turnIndex: number;
  isFocusedTurn: boolean;
  isLatestTurn: boolean;
  snapshotsLoading: boolean;
  snapshotById: Map<string, SnapshotOut>;
  fallbackSnapshot: SnapshotOut | undefined;
  workspaceId: string;
  canAsk: boolean;
  submitting: boolean;
  pinningRunId: string | null;
  pinnedRunIds: Set<string>;
  pins: PinRef[];
  confirmDeleteId: string | null;
  registerRef?: (el: HTMLElement | null) => void;
  onPin: (session: Session) => void;
  onPinTo: (session: Session, part: string | null) => void;
  /** Stops the run. The button shows "Stopping…" until the returned promise settles. */
  onCancel: (session: Session) => void | Promise<void>;
  onRequestDelete: (session: Session) => void;
  onConfirmDelete: (session: Session) => void;
  onCancelDelete: () => void;
  /** Asks the same question again, in the given mode if one is named. */
  onRetry: (session: Session, mode?: RunMode) => void;
  /** Moves focus to the box under the thread, to ask the question another way. */
  onAskDifferently: () => void;
  onReconnect: (session: Session) => void;
  onOpenEvidence: (runId: string, evidenceId: string) => void;
  onAskSuggestion: (suggestion: string, session: Session) => void;
  /** Asks the next question about one result of this answer, which the analyst then sees. */
  onAskAbout: (session: Session, evidenceId: string, title: string) => void;
  /** Answers the question again with one assumption read another way. */
  onFlipAssumption: (session: Session, assumption: AssumptionOut, choice: number) => void;
}

export function AskThreadTurn({
  session: s,
  turnIndex,
  isFocusedTurn,
  isLatestTurn,
  snapshotsLoading,
  snapshotById,
  fallbackSnapshot,
  workspaceId,
  canAsk,
  submitting,
  pinningRunId,
  pinnedRunIds,
  pins,
  confirmDeleteId,
  registerRef,
  onPin,
  onPinTo,
  onCancel,
  onRequestDelete,
  onConfirmDelete,
  onCancelDelete,
  onRetry,
  onAskDifferently,
  onReconnect,
  onOpenEvidence,
  onAskSuggestion,
  onAskAbout,
  onFlipAssumption,
}: AskThreadTurnProps) {
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState<string | null>(null);
  const [techOpen, setTechOpen] = useState(false);
  const techId = useId();
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const sourcesId = useId();
  const cancelDeleteRef = useRef<HTMLButtonElement>(null);
  const actionsRef = useRef<HTMLDivElement>(null);

  const confirmOpen = confirmDeleteId === s.id;
  useEffect(() => {
    if (confirmOpen) cancelDeleteRef.current?.focus();
  }, [confirmOpen]);

  const dataset = s.snapshotId ? snapshotById.get(s.snapshotId) : undefined;
  const datasetRemoved = Boolean(s.snapshotId) && !snapshotsLoading && !dataset;
  const isBusy = !isTerminal(s.status);
  const [stopping, setStopping] = useState(false);
  const isAwaitingInput = s.status === "awaiting_input";
  const isWorking = isBusy && !isAwaitingInput;
  const canCopy = s.status === "completed" && Boolean(s.runId && s.answer);
  const canDelete = Boolean(s.runId) && !isBusy && isTerminal(s.status);
  // A dashboard card needs a figure: "not enough data" and conversational replies have none.
  const canPin = s.status === "completed" && Boolean(s.runId) && s.outcome !== "insufficient_data" && s.outcome !== "answered";
  const hasTechDetails = Boolean(s.runId) || s.events.length > 0;
  const dashboards = useDashboards();
  const placeOf = (part: string | null) => {
    const pin = pins.find((p) => (p.part ?? null) === part);
    const dashboard = dashboards.find((d) => d.dashboard_id === pin?.dashboard_id);
    return { pinned: Boolean(pin), href: dashboard ? dashboardHref(dashboard) : "/dashboard", name: dashboard?.name ?? "Dashboard" };
  };
  const place = placeOf(null);

  const sourceNumbers = useMemo(() => citationNumbers(s.answer), [s.answer]);

  const toolEvents = s.events.filter((e) => e.type === "tool.result");
  const sourceEvents = toolEvents.filter(
    (e, i, all) =>
      isSourceTool(e.payload.tool) &&
      (typeof e.payload.evidence_id !== "string" || all.findIndex((o) => o.payload.evidence_id === e.payload.evidence_id) === i),
  );
  // Cited sources first, in the order of their [n] numbers; sources nothing in the text cites come after them.
  const citedNumber = (e: SseEnvelope) => (typeof e.payload.evidence_id === "string" ? sourceNumbers.get(e.payload.evidence_id) : undefined) ?? Infinity;
  const sources = [...sourceEvents].sort((a, b) => citedNumber(a) - citedNumber(b));
  const kept = keptNotes(s.events);
  const edits = dashboardEdits(s.events);
  const added = addedMessages(s);
  const onScreen = s.context?.on_screen ?? null;
  const changed = s.context?.changed_assumption ?? null;
  const canFlip = s.status === "completed" && Boolean(s.runId) && !datasetRemoved && s.assumptions.length > 0;
  const proposal = s.status === "completed" ? proposedDashboard(s.events) : null;
  const finishedEvent = [...s.events].reverse().find((e) => e.type === "run.finished");
  const timeLimited = Boolean(finishedEvent?.payload.time_budget_exceeded);
  const budgetWarnings = s.events.filter((e) => e.type === "budget.warning");
  const planEvent = [...s.events].reverse().find((e) => e.type === "plan.updated");
  const route = typeof planEvent?.payload.route === "string" ? planEvent.payload.route : null;
  const models = Array.from(
    new Set(s.events.filter((e) => e.type === "route.selected").map((e) => `${String(e.payload.provider ?? "")} · ${String(e.payload.model ?? "")}`)),
  );
  const showSteps = s.events.filter((e) => e.type !== "answer.delta");
  const failure = s.status === "failed" ? failureOf(s.errorCode) : null;

  async function copyAnswer() {
    if (!s.answer) return;
    setCopyError(null);
    try {
      await navigator.clipboard.writeText(stripEvidenceIds(s.answer));
      setCopied(true);
      toast("Answer copied.");
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
      setCopyError("Couldn't copy automatically; select and copy the answer text below.");
    }
  }

  return (
    <article
      ref={registerRef}
      aria-label={isFocusedTurn ? "Current question" : `Follow-up ${turnIndex}: ${s.question}`}
      // Scroll margins keep a scrolled-to turn clear of the sticky header and the pinned follow-up box.
      className="scroll-mb-40 scroll-mt-[calc(55px+1.5rem)] animate-fade-up space-y-4 md:scroll-mt-6"
    >
      <div className="flex flex-col items-end gap-1.5">
        {(onScreen || changed) && (
          <p className="max-w-[560px] text-right text-xs text-secondary">
            {onScreen && (
              <span>
                About <span className="font-medium text-ink">{onScreen.title}</span>
              </span>
            )}
            {onScreen && changed && <span aria-hidden="true"> · </span>}
            {changed && (
              <span>
                Asked again with <span className="font-medium text-ink">{changed.instead}</span> instead of {changed.assumed}
              </span>
            )}
          </p>
        )}
        <p className="max-w-[560px] whitespace-pre-wrap break-words rounded-xl bg-bubble px-4 py-2.5 text-base leading-relaxed">
          {s.question}
        </p>
        {added.length > 0 && (
          <ul aria-label="Added while the answer was written" className="flex max-w-[560px] flex-col items-end gap-1.5">
            {added.map((m) => (
              <li key={m.id} className="flex flex-col items-end gap-0.5">
                <p className="whitespace-pre-wrap break-words rounded-xl bg-bubble px-3.5 py-2 text-sm leading-relaxed">{m.text}</p>
                <span className="text-xs text-secondary">{m.applied ? "Taken into account" : "Adding to the answer…"}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <section
        aria-label={isFocusedTurn ? "Answer" : `Previous reply ${turnIndex + 1}: ${s.question}`}
        aria-busy={isWorking}
        className="space-y-4"
      >
        <div className="flex min-h-[32px] flex-wrap items-center gap-x-3 gap-y-2">
          <span className="flex min-w-0 flex-wrap items-center gap-1.5 text-xs text-secondary">
            <RuleLabel className="mr-1.5">{s.mode === "deep" ? "Deep investigation" : "Quick answer"}</RuleLabel>
            {dataset && <span className="max-sm:hidden">{datasetLabel(dataset)} v{dataset.version} ·</span>}
            {datasetRemoved && (
              <>
                <Badge tone="neutral">Removed dataset</Badge>
                <span aria-hidden="true">·</span>
              </>
            )}
            {s.createdAt && <span>{relativeTime(s.createdAt)}</span>}
          </span>
          <span aria-hidden="true" className="h-px min-w-6 flex-1 bg-border max-sm:hidden" />
          {s.status === "completed" ? (
            <OutcomeBadge outcome={s.outcome} />
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={failure?.tone ?? statusTone(s.status)} dot pulse={isWorking}>
                {failure?.label ?? statusLabel(s.status)}
              </Badge>
              {isBusy && s.runId && (
                <button
                  type="button"
                  disabled={stopping}
                  onClick={() => {
                    setStopping(true);
                    void Promise.resolve(onCancel(s)).finally(() => setStopping(false));
                  }}
                  className={btn.secondary}
                >
                  {stopping && <Spinner />}
                  {stopping ? "Stopping…" : "Stop"}
                </button>
              )}
            </div>
          )}
        </div>

        {s.connectionLost && isBusy && (
          <Notice
            tone="warn"
            title="Live updates stopped"
            action={
              <button type="button" className={btn.secondary} onClick={() => onReconnect(s)}>
                Reconnect
              </button>
            }
          >
            The run may still be working. This page also checks its status every few seconds.
          </Notice>
        )}

        {failure && (
          <FailureNotice
            session={s}
            canRetry={canAsk && Boolean(dataset?.approved || fallbackSnapshot)}
            submitting={submitting}
            onRetry={onRetry}
            onAskDifferently={onAskDifferently}
          />
        )}
        {s.actionError && <Notice tone="err" title={s.actionError} />}

        {timeLimited && (
          <Notice tone="warn" title="Stopped at the time limit">
            The answer may be incomplete. Try {s.mode === "deep" ? "Quick mode or " : ""}a narrower question.
          </Notice>
        )}
        {budgetWarnings.length > 0 && (
          <Notice tone="warn" title="This run is close to its budget">
            {budgetWarnings
              .map((e) => `${BUDGET_RESOURCES[String(e.payload.resource)] ?? String(e.payload.resource)}: ${Number(e.payload.used).toLocaleString()} of ${Number(e.payload.limit).toLocaleString()} used`)
              .join(" · ")}
            . Later steps may be skipped and the answer may be partial.
          </Notice>
        )}
        {copyError && <Notice tone="err" title={copyError} />}

        {isAwaitingInput && s.clarificationPrompt && (
          <Notice tone="warn" title="A detail is needed to continue">
            {s.clarificationPrompt} Answer in the box below.
          </Notice>
        )}

        {isWorking && (
          <RunProgress
            events={s.events}
            workspaceId={workspaceId}
            runId={s.runId ?? null}
            status={s.status}
            mode={s.mode}
            showInitial={!s.answer}
          />
        )}

        {s.answer && !failure ? (
          <ErrorBoundary title="This answer couldn't be formatted">
            <EvidenceContext.Provider value={s.runId ? (evId) => onOpenEvidence(s.runId!, evId) : null}>
              {/* While the answer streams in, a caret blinks after its last line (see .streaming-caret in globals.css). */}
              <div className={cx(isWorking && "streaming-caret")}>
                <SafeMarkdown content={s.answer} lead />
              </div>
              {/* What the answer leaves out, read with the answer rather than after the chart and checks. */}
              {s.status === "completed" && s.limitations.length > 0 && (
                <section aria-label="Limitations" className="mt-3 max-w-[34em] border-l-2 border-border-strong pl-3 text-base leading-relaxed text-body">
                  <p className="font-medium text-ink">Keep in mind</p>
                  {s.limitations.length === 1 ? (
                    <p>{s.limitations[0]}</p>
                  ) : (
                    <ul className="list-disc space-y-0.5 pl-4">
                      {s.limitations.map((lim, idx) => (
                        <li key={idx}>{lim}</li>
                      ))}
                    </ul>
                  )}
                </section>
              )}
              {s.status === "completed" && (
                <AnswerCharts
                  charts={s.charts}
                  renderPin={(chart) => {
                    const chartPlace = placeOf(chart.evidence_id);
                    const ask = s.runId && !datasetRemoved && (
                      <button type="button" className={textBtnCls} aria-label={`Ask about ${chart.title}`} onClick={() => onAskAbout(s, chart.evidence_id, chart.title)}>
                        Ask about this
                      </button>
                    );
                    if (!canPin) return ask || null;
                    return (
                      <span className="flex items-center gap-3">
                        {ask}
                        {chartPlace.pinned ? (
                          <Link href={chartPlace.href} className={textBtnCls}>
                            Pinned to {chartPlace.name}
                          </Link>
                        ) : (
                          <button type="button" className={textBtnCls} aria-label={`Pin chart ${chart.title}`} onClick={() => onPinTo(s, chart.evidence_id)}>
                            Pin chart…
                          </button>
                        )}
                      </span>
                    );
                  }}
                />
              )}
            </EvidenceContext.Provider>
            {s.status === "completed" && <AnswerVerification outcome={s.outcome} criteria={s.criteria} label={`Checks on answer ${turnIndex + 1}`} />}
          </ErrorBoundary>
        ) : (
          isWorking && (
            <div className="space-y-2.5" aria-hidden="true">
              <Skeleton className="h-3 w-[86%]" />
              <Skeleton className="h-3 w-[64%]" />
              <Skeleton className="h-3 w-[72%]" />
            </div>
          )
        )}

        {kept.length > 0 && s.snapshotId && (
          <KeptNotes notes={kept} workspaceId={workspaceId} snapshotId={s.snapshotId} sourceId={dataset?.source_id ?? null} />
        )}

        {proposal && s.runId && <DashboardProposal key={s.runId} proposal={proposal} runId={s.runId} />}

        {edits.length > 0 && <DashboardEdits edits={edits} />}

        {/* One row ends every answer: its actions on the left, the technical-details toggle on the right. */}
        {(canPin || canCopy || canDelete || hasTechDetails) && (
          <div className="flex flex-wrap items-center gap-2">
            <div ref={actionsRef} className="flex flex-wrap items-center gap-2">
              {canPin &&
                (pinnedRunIds.has(s.runId!) ? (
                  <Link href={place.href} className={cx(btn.secondary, "max-w-full")}>
                    <Icon name="check" className="h-3.5 w-3.5 text-ok" strokeWidth={2.25} />
                    <span className="truncate">Pinned · open {place.name}</span>
                  </Link>
                ) : (
                  <button type="button" onClick={() => onPin(s)} disabled={pinningRunId === s.runId} className={btn.secondary}>
                    <Icon name="grid" className="h-3.5 w-3.5" />
                    {pinningRunId === s.runId ? "Pinning…" : "Pin to Dashboard"}
                  </button>
                ))}
              {s.outcome === "insufficient_data" && dataset && (
                <Link href={`/data?dataset=${encodeURIComponent(dataset.snapshot_id)}&tab=profile`} className={cx(btn.secondary, "max-w-full")}>
                  <span className="truncate">What&apos;s in {datasetLabel(dataset)}</span>
                </Link>
              )}
              {confirmOpen ? (
                <>
                  {pins.length > 0 && (
                    <span className="text-sm text-body">
                      {pins.length === 1 ? "Its dashboard card goes too." : `Its ${pins.length} dashboard cards go too.`}
                    </span>
                  )}
                  <button type="button" onClick={() => onConfirmDelete(s)} className={dangerConfirmBtnCls}>
                    Confirm delete
                  </button>
                  <button
                    ref={cancelDeleteRef}
                    type="button"
                    onClick={() => {
                      onCancelDelete();
                      requestAnimationFrame(() => actionsRef.current?.querySelector<HTMLButtonElement>("[aria-haspopup='menu']")?.focus());
                    }}
                    className={btn.secondary}
                  >
                    Keep it
                  </button>
                </>
              ) : (
                (canCopy || canDelete) && (
                  <AnswerMenu
                    workspaceId={workspaceId}
                    runId={canCopy ? s.runId : null}
                    question={s.question}
                    copied={copied}
                    onPinTo={canPin ? () => onPinTo(s, null) : undefined}
                    onCopy={canCopy ? () => void copyAnswer() : undefined}
                    onDelete={canDelete ? () => onRequestDelete(s) : undefined}
                  />
                )
              )}
            </div>
            {/* The sources and the technical details fold away on the right; the [n] chips in the text already open each source. */}
            <div className="ml-auto flex flex-wrap items-center gap-x-3">
              {sources.length > 0 && (
                <button
                  type="button"
                  aria-expanded={sourcesOpen}
                  aria-controls={sourcesOpen ? sourcesId : undefined}
                  onClick={() => setSourcesOpen((open) => !open)}
                  className={toggleCls}
                >
                  Sources ({sources.length})
                  <Icon name="chevron-down" className={cx("h-3.5 w-3.5 transition-transform", sourcesOpen && "rotate-180")} />
                </button>
              )}
              {hasTechDetails && (
                <button
                  type="button"
                  aria-expanded={techOpen}
                  aria-controls={techOpen ? techId : undefined}
                  onClick={() => setTechOpen((open) => !open)}
                  className={toggleCls}
                >
                  Technical details
                  <Icon name="chevron-down" className={cx("h-3.5 w-3.5 transition-transform", techOpen && "rotate-180")} />
                </button>
              )}
            </div>
          </div>
        )}

        {sourcesOpen && sources.length > 0 && (
          <ul id={sourcesId} aria-label="Sources" className="flex animate-fade-in flex-wrap gap-1.5">
            {sources.map((evt) => {
              const p = evt.payload;
              const evId = typeof p.evidence_id === "string" ? p.evidence_id : null;
              const purpose = typeof p.purpose === "string" ? dropSuffix(p.purpose.trim(), ".") : "";
              const cited = evId ? sourceNumbers.get(evId) : undefined;
              const rows = p.row_count !== undefined ? Number(p.row_count) : null;
              const label = `${cited ? `${cited}. ` : ""}${purpose || (OPERATION_LABELS[String(p.operation ?? "")] ?? "Query")}${
                rows !== null ? ` · ${rows.toLocaleString()} row${rows === 1 ? "" : "s"}` : ""
              }`;
              return (
                <li key={evt.event_id}>
                  {evId && s.runId ? (
                    <button type="button" onClick={() => onOpenEvidence(s.runId!, evId)} className={cx(btnSm.secondary, "font-normal")}>
                      <span className="h-1.5 w-1.5 rounded-full bg-ok-dot" aria-hidden="true" />
                      {label}
                    </button>
                  ) : (
                    <span className="inline-flex min-h-[28px] items-center gap-1.5 rounded-md bg-panel px-2.5 text-sm text-secondary">
                      <span className={cx("h-1.5 w-1.5 rounded-full", p.ok ? "bg-secondary" : "bg-err-dot")} aria-hidden="true" />
                      {p.ok ? label : `${label} · failed (retried)`}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {hasTechDetails && techOpen && (
          <div id={techId} className="animate-fade-in">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
              {s.runId && (
                <>
                  <dt className="text-secondary">Run</dt>
                  <dd className="break-all font-mono text-body">{s.runId}</dd>
                </>
              )}
              {models.length > 0 && (
                <>
                  <dt className="text-secondary">Models</dt>
                  <dd className="text-body">{models.join(", ")}</dd>
                </>
              )}
              {route && (
                <>
                  <dt className="text-secondary">Path</dt>
                  <dd className="text-body" title={typeof planEvent?.payload.route_reason === "string" ? planEvent.payload.route_reason : undefined}>
                    {ROUTE_LABELS[route] ?? route}
                  </dd>
                </>
              )}
              <dt className="text-secondary">Events</dt>
              <dd className="text-body">{s.events.length}</dd>
            </dl>
            {showSteps.length > 0 && (
              <div className="mt-2 max-h-64 space-y-1 overflow-y-auto">
                {showSteps.map((evt) => (
                  <div key={evt.event_id} className="flex gap-2.5 rounded-sm bg-panel px-2.5 py-[7px] font-mono text-xs leading-relaxed">
                    <span className="shrink-0 text-secondary">#{evt.sequence}</span>
                    <span className="shrink-0 text-ink">{evt.type}</span>
                    <span className="min-w-0 break-all text-secondary">
                      {typeof evt.payload.task_id === "string" ? `${taskName(evt.payload.task_id)} ` : ""}
                      {eventSummary(evt.payload)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {canFlip && (
          <section aria-label="Assumptions in this answer" className="space-y-2.5 border-t border-border pt-4">
            <p className="text-xs text-secondary">Assumed · tap another reading to answer again</p>
            <ul className="space-y-2">
              {s.assumptions.map((assumption) => (
                <li key={assumption.assumption_id} className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="rounded-md bg-ink/[0.05] px-2 py-1 text-ink">{assumption.assumed}</span>
                  {assumption.alternatives.map((alternative, choice) => (
                    <button
                      key={alternative}
                      type="button"
                      disabled={submitting}
                      onClick={() => onFlipAssumption(s, assumption, choice)}
                      aria-label={`Answer again with ${alternative} instead of ${assumption.assumed}`}
                      className={chipBtnCls}
                    >
                      {alternative}
                    </button>
                  ))}
                </li>
              ))}
            </ul>
          </section>
        )}

        {isLatestTurn && s.status === "completed" && s.runId && !datasetRemoved && s.followUps.length > 0 && (
          <section aria-label="Suggested follow-up questions" className="space-y-2 border-t border-border pt-4">
            <p className="text-xs text-secondary">Ask next</p>
            <ul className="flex flex-wrap gap-2">
              {s.followUps.map((suggestion) => (
                <li key={suggestion}>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => onAskSuggestion(suggestion, s)}
                    className={chipBtnCls}
                  >
                    {suggestion}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </section>
    </article>
  );
}
