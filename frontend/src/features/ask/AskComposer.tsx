"use client";

import React, { useEffect, useRef } from "react";
import Link from "next/link";
import { ConnectorLogo, logoIdForFamily } from "@/components/ConnectorLogo";
import { Icon } from "@/components/Icon";
import { RichSelect } from "@/components/RichSelect";
import { Badge, Spinner, btn, coarseSquareCls, coarseTallCls, cx, segmentTrackCls, selectedCls, useSlidingIndicator } from "@/components/ui";
import type { SnapshotOut } from "@/lib/api/types";
import { PRESET_SUMMARY } from "@/lib/routing";
import type { RunMode } from "@/lib/types";
import { datasetLabel, datasetTables } from "@/lib/workspace";

/** The question box's raised card, with a blue inset ring while it has focus. */
const composerCardCls =
  "bg-popover shadow-composer focus-within:shadow-[0_4px_20px_rgb(0_0_0/0.075),inset_0_0_0_2px_rgb(var(--focus))]";
const sendBtnCls = `inline-flex h-8 w-8 ${coarseSquareCls} shrink-0 items-center justify-center rounded-md bg-brand text-on-accent transition-[background-color,color,transform] duration-100 ease-out hover:bg-brand-hover enabled:active:scale-95 disabled:cursor-not-allowed disabled:bg-ink/[0.12] disabled:text-ink/45`;

interface AskComposerProps {
  variant: "new" | "followup";
  value: string;
  onChange: (value: string) => void;
  onSubmit: (e: React.FormEvent) => void;
  textareaRef?: React.RefObject<HTMLTextAreaElement | null>;
  runMode: RunMode;
  onRunModeChange: (mode: RunMode) => void;
  snapshots: SnapshotOut[];
  approvedCount: number;
  selectedSnapshot: SnapshotOut | undefined;
  onSnapshotChange: (snapshotId: string) => void;
  snapshotsLoading: boolean;
  canAsk: boolean;
  submitting: boolean;
  isWorking?: boolean;
  /** The thread's latest question failed: the box invites asking it another way. */
  afterFailure?: boolean;
  datasetRemoved?: boolean;
  presetSummary: string | null;
  routingLoading: boolean;
  maxLength?: number;
  budget?: string;
  healthError?: boolean;
  serverDown?: boolean;
  /** Setup isn't finished (no AI provider or no approved data): show only the box, not controls that can't be used yet. */
  setupPending?: boolean;
}

/** Grows a question box with its text, up to 200px, after which it scrolls. */
function useAutoGrow(ref: React.RefObject<HTMLTextAreaElement | null>, value: string) {
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value, ref]);
}

export function AskComposer({
  variant,
  value,
  onChange,
  onSubmit,
  textareaRef,
  runMode,
  onRunModeChange,
  snapshots,
  approvedCount,
  selectedSnapshot,
  onSnapshotChange,
  snapshotsLoading,
  canAsk,
  submitting,
  isWorking = false,
  afterFailure = false,
  datasetRemoved = false,
  presetSummary,
  routingLoading,
  maxLength,
  budget,
  healthError = false,
  serverDown = false,
  setupPending = false,
}: AskComposerProps) {
  const localRef = useRef<HTMLTextAreaElement>(null);
  const resolvedRef = textareaRef ?? localRef;
  const modeSlide = useSlidingIndicator<HTMLDivElement>(runMode);

  useAutoGrow(resolvedRef, value);

  const isFollowUp = variant === "followup";
  const showSelector = !isFollowUp || (datasetRemoved && approvedCount > 0);
  const canSend = isFollowUp
    ? Boolean(value.trim()) && !submitting && !isWorking && Boolean(selectedSnapshot)
    : Boolean(value.trim()) && !submitting && canAsk;

  const placeholder = serverDown
    ? "Waiting for the Stitch server…"
    : isFollowUp
    ? isWorking
      ? "Waiting for the current answer to finish…"
      : datasetRemoved && approvedCount === 0
        ? "Dataset removed — approve a dataset on Data to continue"
        : datasetRemoved
          ? "Pick a dataset below to ask a follow-up…"
          : afterFailure
            ? "Ask differently…"
            : "Ask a follow-up…"
    : canAsk
      ? "Ask a question about your data…"
      : "Finish the steps above to start asking";

  const submitLabel = isFollowUp
    ? submitting
      ? "Sending follow-up"
      : "Ask follow-up"
    : submitting
      ? "Starting"
      : runMode === "quick"
        ? "Ask (quick)"
        : "Ask (deep)";

  return (
    <div className="space-y-1.5">
      <form
        onSubmit={onSubmit}
        className={cx(
          "flex flex-col gap-2 rounded-xl p-2 transition-shadow",
          canAsk
            ? composerCardCls
            : "bg-ink/[0.03] shadow-[inset_0_0_0_1px_rgb(var(--ink)/0.08)] focus-within:ring-2 focus-within:ring-focus",
        )}
      >
        <textarea
          ref={resolvedRef}
          aria-label={isFollowUp ? "Ask a follow-up" : "Your question"}
          rows={isFollowUp ? 1 : 2}
          maxLength={maxLength}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            // One rule for every question box: Enter sends, Shift+Enter starts a new line. Ctrl/⌘+Enter still sends.
            if (e.nativeEvent.isComposing || e.key !== "Enter" || e.shiftKey || e.altKey) return;
            e.preventDefault();
            e.currentTarget.form?.requestSubmit();
          }}
          placeholder={placeholder}
          className={cx(
            "w-full resize-none bg-transparent px-2 pt-1.5 text-[16px] sm:text-md leading-[21px] placeholder:text-placeholder focus:outline-none",
            isFollowUp ? "min-h-[36px]" : "min-h-[50px]",
            coarseTallCls,
            canAsk ? "text-ink" : "text-secondary",
          )}
        />

        <div className="flex items-end justify-between gap-2.5">
          <div className={cx("flex min-w-0 flex-1 flex-wrap items-center gap-2", setupPending && "hidden")}>
            <div
              ref={modeSlide.ref}
              role="group"
              aria-label="Run mode"
              className={cx("relative inline-flex min-h-[32px] items-center", segmentTrackCls)}
            >
              {modeSlide.indicator(cx("rounded", selectedCls))}
              {(["quick", "deep"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  aria-pressed={runMode === mode}
                  onClick={() => onRunModeChange(mode)}
                  title={mode === "quick" ? "One focused analysis step" : "Plans several steps and reviews the evidence"}
                  className={cx(
                    "relative min-h-[28px] rounded px-2.5 text-sm font-medium capitalize transition-colors",
                    coarseTallCls,
                    runMode === mode
                      ? cx("text-ink", !modeSlide.ready && selectedCls)
                      : "text-secondary hover:text-ink",
                  )}
                >
                  {mode}
                </button>
              ))}
            </div>

            {showSelector ? (
              <div className="min-w-[140px] flex-1 basis-[140px] sm:flex-none sm:basis-auto">
                <RichSelect
                  dense
                  // 32px like the mode switch and the send button on the same row.
                  triggerClassName="!h-8 w-full sm:w-auto sm:min-w-[168px] sm:max-w-[320px]"
                  ariaLabel="Dataset"
                  value={selectedSnapshot?.snapshot_id ?? ""}
                  placeholder={snapshotsLoading ? "Loading datasets…" : datasetRemoved ? "Choose replacement dataset" : "No approved dataset"}
                  options={snapshots.map((s) => ({
                    value: s.snapshot_id,
                    label: `${datasetLabel(s)} · v${s.version}`,
                    sublabel: s.approved
                      ? `${s.display_name ? `${datasetTables(s)} · ` : ""}${s.total_rows.toLocaleString()} rows`
                      : "Needs approval on the Data page",
                    badge: s.approved ? undefined : "Draft",
                    disabled: !s.approved,
                    icon: <ConnectorLogo id={logoIdForFamily(s.source_family) ?? "file"} />,
                  }))}
                  searchable={snapshots.length > 8}
                  disabled={approvedCount === 0}
                  onChange={onSnapshotChange}
                />
              </div>
            ) : selectedSnapshot ? (
              // Shown only, not chosen here; on phones the thread's own heading line names the dataset, so the box keeps
              // to one row of controls.
              <span className="inline-flex min-h-[32px] items-center gap-1.5 rounded-md border border-border bg-panel/60 px-2.5 text-sm text-secondary max-sm:hidden">
                <ConnectorLogo id={logoIdForFamily(selectedSnapshot.source_family) ?? "file"} size="sm" />
                <span className="max-w-[180px] truncate text-body">
                  {datasetLabel(selectedSnapshot)} · v{selectedSnapshot.version}
                </span>
              </span>
            ) : datasetRemoved ? (
              <Badge tone="neutral">Removed dataset</Badge>
            ) : null}

            <Link
              href="/settings#answers"
              className={cx(btn.ghost, "whitespace-nowrap !px-2 text-sm")}
              title="How Stitch picks the AI model for every question. Change it in Settings."
            >
              <span className="text-secondary">Prefer</span>
              {presetSummary ?? (routingLoading ? "…" : PRESET_SUMMARY.balanced)}
            </Link>
          </div>

          <div className="ml-auto flex shrink-0 items-center gap-2.5">
            {!setupPending && (
              <span className="hidden text-xs text-secondary sm:inline [@media(pointer:coarse)]:hidden" title="Shift + Enter starts a new line">
                Enter to send
              </span>
            )}
            <button
              type="submit"
              aria-label={submitLabel}
              disabled={!canSend}
              className={sendBtnCls}
            >
              {submitting ? <Spinner className="h-4 w-4" /> : <Icon name="arrow-up" className="h-[17px] w-[17px]" />}
            </button>
          </div>
        </div>
      </form>
      {/* Quick and Deep explained where they're chosen, with the time limit of the one picked. */}
      {budget && !setupPending && (
        <p className="px-0.5 text-xs text-secondary">
          {runMode === "quick" ? "Quick: one focused answer" : "Deep: several steps, with the evidence checked"} · {budget}
        </p>
      )}
      {healthError && !serverDown && (
        <p className="px-0.5 text-xs text-secondary">Run limits are unavailable right now; the API health check failed.</p>
      )}
    </div>
  );
}

/**
 * The box docked under a thread whose latest answer is waiting for a detail. It replaces the question box there, so
 * whatever is typed at the bottom answers the question shown above instead of starting a new conversation.
 */
export function ClarificationReply({
  value,
  onChange,
  onSubmit,
  submitting,
  maxLength,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (e: React.FormEvent) => void;
  submitting: boolean;
  maxLength?: number;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useAutoGrow(ref, value);
  // Ready to type as soon as the question arrives, but not on touch screens, where focus would open the keyboard.
  useEffect(() => {
    if (window.matchMedia("(pointer: fine)").matches) ref.current?.focus({ preventScroll: true });
  }, []);
  return (
    <form onSubmit={onSubmit} className={cx("flex items-end gap-2 rounded-xl p-2 transition-shadow", composerCardCls)}>
      <textarea
        ref={ref}
        aria-label="Clarification answer"
        rows={1}
        maxLength={maxLength}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing || e.key !== "Enter" || e.shiftKey || e.altKey) return;
          e.preventDefault();
          e.currentTarget.form?.requestSubmit();
        }}
        placeholder="Answer the question above…"
        className={cx("min-h-[36px] w-full resize-none bg-transparent px-2 pt-1.5 text-[16px] leading-[21px] text-ink placeholder:text-placeholder focus:outline-none sm:text-md", coarseTallCls)}
      />
      <div className="flex shrink-0 items-center gap-2.5">
        <span className="hidden text-xs text-secondary sm:inline [@media(pointer:coarse)]:hidden" title="Shift + Enter starts a new line">
          Enter to send
        </span>
        <button type="submit" aria-label={submitting ? "Sending" : "Continue"} disabled={!value.trim() || submitting} className={sendBtnCls}>
          {submitting ? <Spinner className="h-4 w-4" /> : <Icon name="arrow-up" className="h-[17px] w-[17px]" />}
        </button>
      </div>
    </form>
  );
}
