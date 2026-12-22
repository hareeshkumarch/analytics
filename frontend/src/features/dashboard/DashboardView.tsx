"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "@/lib/toast";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, errorMessage } from "@/lib/api/client";
import { EXPORT_FORMATS, downloadAnswerExport, type ExportFormat } from "@/lib/exportAnswer";
import { anyText, useUrlState } from "@/lib/url";
import { ActionMenu } from "@/components/ActionMenu";
import { AnswerCharts } from "@/components/AnswerCharts";
import { ConnectorLogo, logoIdForFamily } from "@/components/ConnectorLogo";
import { DatasetSource } from "@/components/DatasetSource";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Icon } from "@/components/Icon";
import { PageHeader } from "@/components/PageHeader";
import { RichSelect, RichOption } from "@/components/RichSelect";
import { EvidenceContext } from "@/components/SafeMarkdown";
import { Badge, EmptyState, FilterChips, Notice, SearchInput, Skeleton, Spinner, btn, cardCls, cx, dangerConfirmBtnCls, figureCls, inputCls } from "@/components/ui";
import { EvidencePanel } from "@/features/ask/EvidencePanel";
import { CardTables, FigureButton, RerunFigures, RerunNotes } from "@/features/dashboard/CardFigures";
import { CardKpi } from "@/features/dashboard/CardKpi";
import { CompareForm } from "@/features/dashboard/CompareForm";
import { evidenceSource, isOverTime, rerunResult, shownBlocks, shownCharts, shownHeadline, shownSnapshotId } from "@/features/dashboard/cards";
import { datasetLabel, relativeTime, useHealth, useServerDown, useWorkspace } from "@/lib/workspace";
import type { PinOut, PinRefreshBatchOut, PinRefreshOut, RefreshPinRequest, UpdateCardRequest, UpdatePinRequest } from "@/lib/api/types";
import { excerptMarkdown } from "@/lib/text";

type PinItem = PinOut;

const ACTIVE_RUN = new Set(["queued", "running", "awaiting_input"]);
const isUpdating = (pin: PinItem): boolean => Boolean(pin.latest_run_status && ACTIVE_RUN.has(pin.latest_run_status));

const plural = (count: number, noun: string): string => `${count} ${noun}${count === 1 ? "" : "s"}`;

/** What a batch re-run did: cards with saved queries are done already, the others are being asked again. */
function batchSummary(refreshed: PinRefreshOut[]): string {
  const asked = refreshed.filter((r) => r.refresh_run_id).length;
  const updated = refreshed.length - asked;
  if (updated === 0) return `Re-running ${plural(asked, "pinned answer")} on the newest data.`;
  return `Updated ${plural(updated, "pinned answer")} with the newest data.${asked > 0 ? ` Asking the AI again about ${asked} more.` : ""}`;
}

const DIRECTION_OPTIONS: RichOption[] = [
  { value: "above", label: "Goes above", sublabel: "Flag the card when the headline figure is higher" },
  { value: "below", label: "Goes below", sublabel: "Flag the card when the headline figure is lower" },
];

const formatNumber = (value: number): string => new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 }).format(value);

/** The sign in front of a figure ("₹", "$", "INR "), and "%" when it ends with one, so a threshold reads like its figure. */
function figureAffixes(figure: string | null): { prefix: string; suffix: string } {
  if (!figure) return { prefix: "", suffix: "" };
  return { prefix: /^[−-]?([^\d−-]*)/.exec(figure)?.[1] ?? "", suffix: figure.trim().endsWith("%") ? "%" : "" };
}

/** A threshold in its figure's currency: "₹2,000", not "2,000" beside "₹2,600". */
function formatLike(figure: string | null, value: number): string {
  const { prefix, suffix } = figureAffixes(figure);
  return `${value < 0 ? "−" : ""}${prefix}${formatNumber(Math.abs(value))}${suffix}`;
}

/** True when a sentence says little besides its figure ("Confirmed payouts total ₹2,600."): the card's title labels it then. */
function onlyRestates(sentence: string, figure: string): boolean {
  if (!sentence.includes(figure)) return false;
  const rest = sentence.replace(figure, " ").replace(/[^\p{L}\p{N}\s]/gu, " ").trim().split(/\s+/).filter(Boolean);
  return rest.length <= 3;
}

/** What the page looks like before anything is pinned: what a pinned answer does, and a faint preview of one. */
function DashboardEmpty() {
  return (
    <div className={cx(cardCls, "grid gap-8 p-6 sm:p-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)] lg:items-center")}>
      <div>
        <h2 className="font-display text-2xl font-[360] leading-tight text-ink">Nothing pinned yet</h2>
        <p className="mt-2 max-w-prose text-base leading-relaxed text-body">
          Pin an answer from Ask and it stays here, ready to read at a glance.
        </p>
        <ul className="mt-5 space-y-2 text-base text-body">
          {["Re-runs itself when you import newer data", "Can run again every day or every week", "Flags the card when its figure crosses a limit you set"].map((line) => (
            <li key={line} className="flex items-start gap-2.5">
              <Icon name="check" className="mt-[3px] h-4 w-4 shrink-0 text-ok" strokeWidth={2} />
              {line}
            </li>
          ))}
        </ul>
        <Link href="/ask" className={cx(btn.primary, "mt-6")}>
          Ask a question
        </Link>
      </div>
      <div aria-hidden="true" className="rounded-xl border border-dashed border-border-strong/60 p-5">
        <p className="text-md font-semibold text-ink/70">Net sales, October</p>
        <p className={cx(figureCls, "mt-3 text-ink/70")}>₹3,000</p>
        <p className="mt-1 text-sm text-secondary">Net sales in October were ₹3,000 after refunds.</p>
        <div className="mt-3 flex flex-wrap gap-1.5">
          <Badge tone="neutral">Re-runs daily</Badge>
          <Badge tone="neutral">Alert when below ₹2,500</Badge>
        </div>
        <div className="mt-4 flex items-center justify-between border-t border-border pt-3">
          <span className="h-2 w-28 rounded-sm bg-ink/[0.08]" />
          <span className="h-6 w-16 rounded-md bg-ink/[0.06]" />
        </div>
      </div>
    </div>
  );
}

/** "in 5 h" for a time that has not come yet; "soon" once it is due. */
function timeUntil(iso: string): string {
  const minutes = Math.round((Date.parse(iso) - Date.now()) / 60000);
  if (!Number.isFinite(minutes) || minutes < 1) return "soon";
  if (minutes < 60) return `in ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `in ${hours} h`;
  return `in ${Math.round(hours / 24)} d`;
}

type WindowFilter = "any" | "7d" | "30d";
const FILTER_FROM = 6;
const isWindowFilter = (value: string): value is WindowFilter => value === "any" || value === "7d" || value === "30d";

const isSort = (value: string): value is string => SORT_OPTIONS.some((o) => o.value === value);

const SORT_OPTIONS: RichOption[] = [
  { value: "newest", label: "Newest first", sublabel: "Most recently pinned at the top" },
  { value: "oldest", label: "Oldest first", sublabel: "Longest-standing pins at the top" },
  { value: "title", label: "Title A–Z", sublabel: "Alphabetical by pin title" },
];

export function DashboardView() {
  const ws = useWorkspace();
  const qc = useQueryClient();
  const health = useHealth();
  const maxPinTitleChars = health.data?.input_limits?.max_pin_title_chars;
  const pinsQuery = useQuery({
    queryKey: ["pins", ws.id],
    queryFn: () => apiFetch<{ pins: PinItem[] }>(ws.path("/pins")),
    // Poll only while a re-run is in flight, so its answer appears when it finishes.
    refetchInterval: (query) => ((query.state.data?.pins ?? []).some(isUpdating) ? 5000 : false),
  });
  const serverDown = useServerDown();

  const [sort, setSort] = useUrlState("sort", "newest", isSort);
  const [query, setQuery] = useUrlState("q", "", anyText);
  const [windowFilter, setWindowFilter] = useUrlState<WindowFilter>("window", "any", isWindowFilter);
  const [dataset, setDataset] = useUrlState("dataset", "all", anyText);
  const [busyPin, setBusyPin] = useState<string | null>(null);
  const [autoRefreshPin, setAutoRefreshPin] = useState<string | null>(null);
  const [exportingPin, setExportingPin] = useState<string | null>(null);
  const [renamingPin, setRenamingPin] = useState<string | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [confirmUnpin, setConfirmUnpin] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [rerunningAll, setRerunningAll] = useState(false);
  const [comparePin, setComparePin] = useState<string | null>(null);
  const [alertPin, setAlertPin] = useState<string | null>(null);
  const [alertDirection, setAlertDirection] = useState<"above" | "below">("above");
  const [alertValue, setAlertValue] = useState("");
  const [alertError, setAlertError] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [openEvidence, setOpenEvidence] = useState<{ source: string; evidenceId: string; quote: string | null } | null>(null);
  const cancelUnpinRef = useRef<HTMLButtonElement>(null);
  const alertValueRef = useRef<HTMLInputElement>(null);
  const renameInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (renamingPin) {
      const id = window.requestAnimationFrame(() => renameInputRef.current?.focus());
      return () => window.cancelAnimationFrame(id);
    }
  }, [renamingPin]);

  useEffect(() => {
    if (confirmUnpin) cancelUnpinRef.current?.focus();
  }, [confirmUnpin]);

  const pins = useMemo(() => pinsQuery.data?.pins ?? [], [pinsQuery.data]);
  async function setAutoRefresh(pin: PinItem, enabled: boolean) {
    setActionError(null);
    setAutoRefreshPin(pin.pin_id);
    try {
      await apiFetch(ws.path(`/pins/${encodeURIComponent(pin.pin_id)}`), { method: "PATCH", body: JSON.stringify({ auto_refresh: enabled } satisfies UpdatePinRequest) });
      await qc.invalidateQueries({ queryKey: ["pins", ws.id] });
      toast(enabled ? "This answer will re-run when newer data is approved." : "Automatic re-runs turned off.");
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't change this pin."));
    } finally {
      setAutoRefreshPin(null);
    }
  }
  async function updatePin(pin: PinItem, body: UpdatePinRequest, message: string): Promise<boolean> {
    setActionError(null);
    setAutoRefreshPin(pin.pin_id);
    try {
      await apiFetch(ws.path(`/pins/${encodeURIComponent(pin.pin_id)}`), { method: "PATCH", body: JSON.stringify(body) });
      await qc.invalidateQueries({ queryKey: ["pins", ws.id] });
      toast(message);
      return true;
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't change this pin."));
      return false;
    } finally {
      setAutoRefreshPin(null);
    }
  }
  async function updateCard(pin: PinItem, cardId: string, body: UpdateCardRequest, message: string): Promise<boolean> {
    setActionError(null);
    setAutoRefreshPin(pin.pin_id);
    try {
      await apiFetch(ws.path(`/cards/${encodeURIComponent(cardId)}`), { method: "PATCH", body: JSON.stringify(body) });
      toast(message);
      return true;
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't change this card."));
      return false;
    } finally {
      await qc.invalidateQueries({ queryKey: ["pins", ws.id] });
      setAutoRefreshPin(null);
    }
  }
  function openAlertForm(pin: PinItem) {
    setAlertDirection(pin.alert?.direction === "below" ? "below" : "above");
    setAlertValue(pin.alert ? String(pin.alert.value) : "");
    setAlertError(null);
    setAlertPin(pin.pin_id);
    window.requestAnimationFrame(() => alertValueRef.current?.focus());
  }
  async function saveAlert(pin: PinItem) {
    const value = Number(alertValue);
    if (alertValue.trim() === "" || !Number.isFinite(value)) {
      setAlertError("Enter a numeric threshold value.");
      alertValueRef.current?.focus();
      return;
    }
    setAlertError(null);
    const saved = await updatePin(pin, { alert: { direction: alertDirection, value } }, "Alert saved. The card is flagged whenever the figure crosses it.");
    if (saved) setAlertPin(null);
  }
  const datasetOptions: RichOption[] = useMemo(() => {
    const seen = new Map<string, RichOption>();
    for (const p of pins) {
      const id = shownSnapshotId(p);
      if (!id || seen.has(id)) continue;
      const snap = p.snapshot;
      seen.set(
        id,
        snap
          ? {
              value: id,
              label: `${datasetLabel(snap)} · v${snap.version}`,
              sublabel: `${snap.total_rows.toLocaleString()} rows · ${snap.tables.length} table${snap.tables.length === 1 ? "" : "s"}`,
              icon: <ConnectorLogo id={logoIdForFamily(snap.source_family) ?? "uploaded_file"} />,
              badge: p.newer_version != null ? "Older" : undefined,
            }
          : { value: id, label: "Removed dataset", sublabel: "The dataset this answer used was deleted" }
      );
    }
    return [{ value: "all", label: "All datasets", sublabel: "Pins from every dataset" }, ...seen.values()];
  }, [pins]);

  const q = query.trim().toLowerCase();
  const cutoff = windowFilter === "7d" ? Date.now() - 7 * 864e5 : windowFilter === "30d" ? Date.now() - 30 * 864e5 : null;
  const visible = pins
    .filter((p) => !q || `${p.title} ${p.question_text}`.toLowerCase().includes(q))
    .filter((p) => cutoff === null || Date.parse(p.created_at) >= cutoff)
    .filter((p) => dataset === "all" || shownSnapshotId(p) === dataset)
    .sort((a, b) =>
      sort === "title"
        ? a.title.localeCompare(b.title)
        : sort === "oldest"
          ? a.created_at.localeCompare(b.created_at)
          : b.created_at.localeCompare(a.created_at)
    );
  /** A pin is stale when its dataset has a newer approved version and no re-run is already in flight. */
  const isStale = (pin: PinItem): boolean => pin.newer_version != null && !isUpdating(pin);
  const stalePins = pins.filter(isStale);
  const staleIds = new Set(stalePins.map((p) => p.pin_id));
  // Answers that need attention lead; the chosen sort still applies within each group.
  visible.sort((a, b) => Number(staleIds.has(b.pin_id)) - Number(staleIds.has(a.pin_id)));

  async function rerunAll() {
    setRerunningAll(true);
    setActionError(null);
    try {
      const { refreshed, failed = [] } = await apiFetch<PinRefreshBatchOut>(ws.path("/pins/refresh"), { method: "POST", body: JSON.stringify({}) });
      if (failed.length > 0) setActionError(`Couldn't re-run ${failed.length} of ${refreshed.length + failed.length} pinned answers: ${failed[0].detail}`);
      else toast(batchSummary(refreshed));
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't re-run the pinned answers."));
    }
    await qc.invalidateQueries({ queryKey: ["pins", ws.id] });
    setRerunningAll(false);
  }

  const tiles = visible.filter((pin) => shownBlocks(pin) === 0);
  const charted = visible.filter((pin) => shownBlocks(pin) === 1);
  const chartSets = visible.filter((pin) => shownBlocks(pin) > 1);

  const filtersActive = Boolean(q) || windowFilter !== "any" || dataset !== "all";
  const activeFilterCount = Number(windowFilter !== "any") + Number(dataset !== "all") + Number(sort !== "newest");

  /** Runs a card's saved queries again. A card without them, or `askAgain`, puts the question to the AI instead. */
  async function rerun(pin: PinItem, askAgain = false) {
    setBusyPin(pin.pin_id);
    setActionError(null);
    try {
      const res = await apiFetch<PinRefreshOut>(ws.path(`/pins/${encodeURIComponent(pin.pin_id)}/refresh`), {
        method: "POST",
        body: JSON.stringify({ ask_again: askAgain } satisfies RefreshPinRequest),
      });
      if (res.refresh_run_id) {
        qc.setQueryData<{ pins: PinItem[] }>(["pins", ws.id], (old) =>
          old
            ? {
                pins: old.pins.map((p) =>
                  p.pin_id === pin.pin_id ? { ...p, latest_run_id: res.refresh_run_id, latest_run_status: res.status || "queued" } : p,
                ),
              }
            : old,
        );
        toast(`Re-running "${pin.title}" against the latest imported snapshot.`);
        await qc.invalidateQueries({ queryKey: ["runs", ws.id] });
      } else {
        toast(`"${pin.title}" now shows the latest imported data.`);
      }
    } catch (err) {
      // The reason saved queries can't run any more stays on the card itself, beside "Ask again".
      if (!(err instanceof ApiError && err.code === "card_refused")) setActionError(errorMessage(err, "Couldn't re-run this question."));
    } finally {
      await qc.invalidateQueries({ queryKey: ["pins", ws.id] });
      setBusyPin(null);
    }
  }

  function openRename(pin: PinItem) {
    setRenamingPin(pin.pin_id);
    setRenameTitle(pin.title);
  }

  async function saveRename(pin: PinItem) {
    const clean = renameTitle.trim();
    if (!clean) {
      setActionError("Enter a title for this pin.");
      return;
    }
    const ok = await updatePin(pin, { title: clean }, "Pin renamed.");
    if (ok) setRenamingPin(null);
  }

  async function exportPin(pin: PinItem, runId: string, format: ExportFormat) {
    setExportingPin(pin.pin_id);
    setActionError(null);
    try {
      await downloadAnswerExport({ workspaceId: ws.id, runId, cardId: pin.card?.card_id, format, title: pin.title });
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't export this pinned answer."));
    } finally {
      setExportingPin(null);
    }
  }

  async function unpin(pin: PinItem) {
    if (confirmUnpin !== pin.pin_id) {
      setConfirmUnpin(pin.pin_id);
      return;
    }
    setBusyPin(pin.pin_id);
    setActionError(null);
    try {
      await apiFetch(ws.path(`/pins/${encodeURIComponent(pin.pin_id)}`), { method: "DELETE" });
      qc.setQueryData<{ pins: PinItem[] }>(["pins", ws.id], (old) => (old ? { pins: old.pins.filter((p) => p.pin_id !== pin.pin_id) } : old));
      toast("Answer unpinned.");
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't unpin this answer."));
    } finally {
      setBusyPin(null);
      setConfirmUnpin(null);
    }
  }

  const nowMs = Date.now();
  const windowCounts = {
    any: pins.length,
    d7: pins.filter((p) => Date.parse(p.created_at) >= nowMs - 7 * 864e5).length,
    d30: pins.filter((p) => Date.parse(p.created_at) >= nowMs - 30 * 864e5).length,
  };
  const countsDiffer = windowCounts.d7 !== windowCounts.any || windowCounts.d30 !== windowCounts.any;

  const loadError = pinsQuery.error;

  if (serverDown) {
    return <PageHeader title="Dashboard" description="Answers you've pinned to come back to. Each one tells you when newer data has arrived." />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Dashboard"
        description="Answers you've pinned to come back to. Each one tells you when newer data has arrived."
        action={
          pins.length > 0 ? (
            // Phones reach Ask from the tab bar, so the button would only push the pins further down.
            <Link href="/ask" className={cx(stalePins.length > 1 ? btn.secondary : btn.primary, "max-sm:hidden")}>
              Ask a question
            </Link>
          ) : undefined
        }
      />

      {/* A handful of pins fit on one screen, so search and filters appear only once there are more than that. */}
      {(pins.length > FILTER_FROM || filtersActive || sort !== "newest") && (
        <div className="flex flex-col gap-3 lg:flex-row lg:flex-wrap lg:items-center">
          <div className="flex gap-2 lg:contents">
            <SearchInput dense className="flex-1 lg:w-[240px] lg:flex-none" label="Search pinned answers" placeholder="Search pinned answers" value={query} onChange={setQuery} />
            {/* Below desktop width the filters fold behind one button so the pins start near the top. */}
            <button
              type="button"
              className={cx(btn.secondary, "lg:hidden")}
              aria-expanded={filtersOpen}
              aria-controls="pin-filters"
              onClick={() => setFiltersOpen((open) => !open)}
            >
              Filters
              {activeFilterCount > 0 && <span className="tabular-nums text-secondary">· {activeFilterCount}</span>}
              <Icon name="chevron-down" className={cx("h-3.5 w-3.5 transition-transform", filtersOpen && "rotate-180")} />
            </button>
          </div>
          <div id="pin-filters" className={cx(filtersOpen ? "flex animate-fade-in" : "hidden", "flex-col gap-3 lg:contents")}>
          <FilterChips
            label="Pinned within"
            value={windowFilter}
            onChange={setWindowFilter}
            options={[
              { value: "any", label: "Any time", count: countsDiffer ? windowCounts.any : undefined },
              { value: "7d", label: "Last 7 days", count: countsDiffer ? windowCounts.d7 : undefined },
              { value: "30d", label: "Last 30 days", count: countsDiffer ? windowCounts.d30 : undefined },
            ]}
          />
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:flex">
            <div className="min-w-0 lg:w-[200px]">
              <RichSelect dense ariaLabel="Dataset" value={dataset} options={datasetOptions} onChange={setDataset} />
            </div>
            <div className="min-w-0 lg:w-[150px]">
              <RichSelect dense ariaLabel="Sort pins" value={sort} options={SORT_OPTIONS} onChange={setSort} />
            </div>
          </div>
          </div>
        </div>
      )}

      {actionError && <Notice tone="err" title={actionError} />}

      {stalePins.length > 1 && (
        <Notice
          tone="warn"
          title={`${stalePins.length} pinned answers have newer data`}
          action={
            <button type="button" className={btn.primary} disabled={rerunningAll} onClick={() => void rerunAll()}>
              {rerunningAll && <Spinner />}
              Re-run these {stalePins.length}
            </button>
          }
        >
          They still show figures from an earlier import.
        </Notice>
      )}

      {loadError && (
        <Notice
          tone="err"
          title="Couldn't load the dashboard"
          action={
            <button
              type="button"
              className={btn.secondary}
              onClick={() => void pinsQuery.refetch()}
            >
              Try again
            </button>
          }
        >
          {errorMessage(loadError)}
        </Notice>
      )}

      {pinsQuery.isLoading && (
        <div className="space-y-3" aria-live="polite">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-28" />
          ))}
        </div>
      )}

      {!pinsQuery.isLoading && !pinsQuery.error && pins.length === 0 && <DashboardEmpty />}

      {pins.length > 0 && visible.length === 0 && (
        <EmptyState
          title="No pinned answers match"
          body="No pinned answers match the current search or filter settings."
          action={
            filtersActive ? (
              <button
                type="button"
                className={btn.secondary}
                onClick={() => {
                  setQuery("");
                  setWindowFilter("any");
                  setDataset("all");
                }}
              >
                Clear filters
              </button>
            ) : undefined
          }
        />
      )}

      {/* Figures are compact tiles, as many to a row as fit at 17rem; answers with a chart get wider cards, two to a row,
          and answers with several charts take a whole row. Cards in a row share its height, so no card leaves a band of
          empty canvas under it. */}
      {tiles.length > 0 && (
        <ul aria-label="Pinned figures" className="grid grid-cols-[repeat(auto-fit,minmax(17rem,1fr))] items-stretch gap-3">
          {tiles.map((pin, index) => renderPin(pin, index, true))}
        </ul>
      )}
      {charted.length > 0 && (
        <ul aria-label="Pinned charts" className="grid items-stretch gap-3 xl:grid-cols-2">
          {charted.map((pin, index) => renderPin(pin, tiles.length + index, false))}
        </ul>
      )}
      {chartSets.length > 0 && (
        <ul aria-label="Pinned chart sets" className="grid gap-3">
          {chartSets.map((pin, index) => renderPin(pin, tiles.length + charted.length + index, false))}
        </ul>
      )}

      {openEvidence && (
        <ErrorBoundary key={openEvidence.source} title="This evidence couldn't be shown">
          <EvidencePanel
            workspaceId={ws.id}
            source={openEvidence.source}
            evidenceId={openEvidence.evidenceId}
            quote={openEvidence.quote}
            onOpen={(evidenceId) => setOpenEvidence({ source: openEvidence.source, evidenceId, quote: null })}
            onClose={() => setOpenEvidence(null)}
          />
        </ErrorBoundary>
      )}
    </div>
  );

  function renderPin(pin: PinItem, index: number, compact: boolean) {
    const run = pin.shown_run ?? undefined;
    const updating = isUpdating(pin);
    const latestFailed = pin.latest_run_status === "failed";
    const snap = pin.snapshot ?? undefined;
    const newer = pin.newer_version ?? null;
    const text = excerptMarkdown(run?.answer?.summary_markdown ?? undefined);
    const headline = shownHeadline(pin);
    const card = pin.card;
    const result = card?.result;
    const rerunFigures = rerunResult(pin);
    const kpi = result?.kpi;
    const charts = shownCharts(pin);
    const figureSource = result ? evidenceSource(result) : null;
    const chartSource = rerunFigures ? figureSource : run ? `/runs/${encodeURIComponent(run.run_id)}` : null;
    const openFrom = (source: string | null) => (evidenceId: string, quote: string | null) =>
      source && setOpenEvidence({ source, evidenceId, quote });
    const busy = busyPin === pin.pin_id;
    const alertHit = Boolean(pin.alert && pin.alert_triggered);
    const alertLine = alertHit && (
      <p className="flex items-center gap-1.5 text-sm font-medium text-err">
        <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-err-dot" />
        {pin.alert!.direction === "above" ? "Above" : "Below"} your {formatLike(headline, pin.alert!.value)} alert
      </p>
    );
    const comparison = kpi && <CardKpi kpi={kpi} withTrend={!charts.some(isOverTime)} onOpen={openFrom(figureSource)} />;
    const datesFixed = card?.dates?.mode === "fixed";
    const asksAgain = Boolean(card && !card.repeatable);
    const updatedAt = rerunFigures?.executed_at ?? (run && run.run_id !== pin.run_id ? run.created_at : null);
    const canRefresh = Boolean(snap);
    const rerunTitle = !canRefresh
      ? "Dataset was deleted"
      : card?.repeatable
        ? "Run this card's saved queries on your newest import"
        : newer
          ? "Ask again with the newest import"
          : "Ask the same question again";
    const schedule = pin.schedule === "daily" || pin.schedule === "weekly" ? pin.schedule : null;
    const saving = autoRefreshPin === pin.pin_id;
    const exporting = exportingPin === pin.pin_id;
    const exportRunId = run?.status === "completed" ? run.run_id : null;
    const menuActions = [
      { label: "Rename title…", onSelect: () => openRename(pin) },
      ...(canRefresh && card?.repeatable
        ? [{ label: "Ask again", hint: "Writes a new answer with the AI, which counts towards your daily limits", onSelect: () => void rerun(pin, true) }]
        : []),
      // Kept while the dataset is gone only so an existing setting can still be switched off.
      ...(canRefresh || pin.auto_refresh
        ? [
            {
              label: "Auto re-run on new data",
              hint: "Uses your newest imported snapshot, not live sources",
              checked: Boolean(pin.auto_refresh),
              separatorAbove: true,
              onSelect: () => void setAutoRefresh(pin, !pin.auto_refresh),
            },
          ]
        : []),
      ...(canRefresh && card?.dates?.can_roll
        ? [
            {
              label: "Dates follow the calendar",
              hint: "Off keeps the dates the card shows now",
              checked: card.dates.mode === "rolling",
              onSelect: () =>
                void (card.dates?.mode === "rolling"
                  ? updateCard(pin, card.card_id, { dates: "fixed" }, "The card now keeps the dates it shows.")
                  : updateCard(pin, card.card_id, { dates: "rolling" }, "The card's dates now follow the calendar.")),
            },
          ]
        : []),
      ...(canRefresh && kpi && !kpi.is_change ? [{ label: "Compare with…", onSelect: () => setComparePin(pin.pin_id) }] : []),
      ...(canRefresh && schedule !== "daily"
        ? [{ label: "Re-run every day", onSelect: () => void updatePin(pin, { schedule: "daily" }, "Scheduled daily against latest imported data.") }]
        : []),
      ...(canRefresh && schedule !== "weekly"
        ? [{ label: "Re-run every week", onSelect: () => void updatePin(pin, { schedule: "weekly" }, "Scheduled weekly against latest imported data.") }]
        : []),
      ...(schedule ? [{ label: "Stop scheduled re-runs", onSelect: () => void updatePin(pin, { schedule: "off" }, "Scheduled re-runs turned off.") }] : []),
      { label: pin.alert ? "Change alert…" : "Set alert…", separatorAbove: true, onSelect: () => openAlertForm(pin) },
      ...(pin.alert ? [{ label: "Remove alert", onSelect: () => void updatePin(pin, { clear_alert: true }, "Alert removed.") }] : []),
      ...(exportRunId
        ? EXPORT_FORMATS.map((fmt, idx) => ({
            label: fmt.label,
            separatorAbove: idx === 0,
            onSelect: () => void exportPin(pin, exportRunId, fmt),
          }))
        : []),
      { label: "Unpin", danger: true, separatorAbove: true, onSelect: () => setConfirmUnpin(pin.pin_id) },
    ];
    return (
      <li
        key={pin.pin_id}
        // Cards arrive a beat apart, capped so a long list never keeps the last ones waiting.
        style={{ animationDelay: `${Math.min(index, 5) * 45}ms` }}
        className={cx(cardCls, "flex animate-fade-up flex-col gap-3 p-5")}
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          {renamingPin === pin.pin_id ? (
            <form
              className="flex min-w-0 flex-1 flex-wrap items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                void saveRename(pin);
              }}
            >
              <input
                ref={renameInputRef}
                aria-label={`Rename ${pin.title}`}
                value={renameTitle}
                onChange={(e) => setRenameTitle(e.target.value)}
                maxLength={maxPinTitleChars}
                className={cx(inputCls, "min-w-[160px] flex-1")}
              />
              {/* Same 32px height as the field they sit beside. */}
              <button type="submit" disabled={!renameTitle.trim() || saving} className={btn.primary}>
                {saving && <Spinner />}
                Save
              </button>
              <button type="button" onClick={() => setRenamingPin(null)} disabled={saving} className={btn.secondary}>
                Cancel
              </button>
            </form>
          ) : (
            // The title opens the answer, so the card needs no separate Open button.
            <h2 className="min-w-0 flex-1 text-md font-semibold leading-snug text-ink">
              <Link
                href={`/ask?run=${encodeURIComponent(run?.run_id ?? pin.run_id)}`}
                className="relative rounded-sm decoration-border-strong underline-offset-4 before:absolute before:-inset-x-1 before:-inset-y-[13px] before:content-[''] hover:underline"
              >
                {pin.title}
              </Link>
            </h2>
          )}
          {updating ? (
            <Badge tone="info" dot pulse>
              Updating
            </Badge>
          ) : latestFailed ? (
            <Badge tone="err" dot>
              Re-run failed
            </Badge>
          ) : !snap && run ? (
            <Badge tone="warn" dot>
              Dataset removed
            </Badge>
          ) : newer ? (
            <Badge tone="warn" dot>
              Newer data available
            </Badge>
          ) : null}
        </div>
        {pin.question_text.trim() !== pin.title.trim() && (
          <p className={cx("text-sm leading-relaxed text-secondary", compact && "line-clamp-2")}>{pin.question_text}</p>
        )}
        {/* The figure is never shown on its own: the answer's first sentence sits under it as its label, unless it
            only restates the figure, when the card's title does that job. */}
        {rerunFigures ? (
          <RerunFigures result={rerunFigures} alert={alertLine} comparison={comparison} onOpen={openFrom(figureSource)} />
        ) : (
          <div className="space-y-1">
            {headline && (
              <p>
                <FigureButton
                  figure={{ text: headline, evidence_id: result?.headline?.evidence_id ?? null }}
                  label={pin.title}
                  className={figureCls}
                  onOpen={openFrom(figureSource)}
                />
              </p>
            )}
            {alertLine}
            {comparison}
            {!(text && headline && onlyRestates(text, headline)) && (
              <p className={cx("text-base leading-relaxed", text ? "text-body" : "text-secondary", compact && "line-clamp-3")}>
                {text || "The saved answer isn't available."}
              </p>
            )}
          </div>
        )}
        <EvidenceContext.Provider value={chartSource ? (evidenceId) => openFrom(chartSource)(evidenceId, null) : null}>
          <AnswerCharts charts={charts} small contextTitle={pin.title} />
        </EvidenceContext.Provider>
        <EvidenceContext.Provider value={figureSource ? (evidenceId) => openFrom(figureSource)(evidenceId, null) : null}>
          <CardTables tables={result?.tables ?? []} contextTitle={pin.title} />
        </EvidenceContext.Provider>
        {rerunFigures && <RerunNotes notes={rerunFigures.notes} writtenAt={run?.created_at ?? null} writtenText={text} />}
        {card?.error && (
          <Notice
            tone="warn"
            title={card.error}
            action={
              <button type="button" className={btn.secondary} disabled={busy || updating || !canRefresh} onClick={() => void rerun(pin, true)}>
                Ask again
              </button>
            }
          >
            The figures here are from the last time it worked. Asking again writes a new answer with the AI.
          </Notice>
        )}
        {latestFailed && (
          <p className="text-xs text-secondary">
            Showing the earlier answer.{" "}
            {pin.latest_run_id && (
              <Link href={`/ask?run=${encodeURIComponent(pin.latest_run_id)}`} className="font-medium text-ink underline decoration-border-strong underline-offset-4 hover:decoration-ink">
                See why the re-run failed
              </Link>
            )}
          </p>
        )}
        {(schedule || pin.auto_refresh || (pin.alert && !alertHit) || datesFixed || asksAgain) && (
          <div
            className="flex flex-wrap items-center gap-1.5"
            title={
              schedule || pin.auto_refresh
                ? "Re-runs query your latest imported snapshot; they don't pull from external sources."
                : undefined
            }
          >
            {schedule && (
              <Badge tone="neutral">
                Re-runs {schedule}
                {pin.next_run_at ? ` · next ${timeUntil(pin.next_run_at)}` : ""}
              </Badge>
            )}
            {pin.auto_refresh && <Badge tone="neutral">Re-runs on new data</Badge>}
            {pin.alert && !alertHit && (
              <Badge tone="neutral">
                Alert when {pin.alert.direction} {formatLike(headline, pin.alert.value)}
                {pin.alert_triggered == null ? " · no figure to compare" : ""}
              </Badge>
            )}
            {datesFixed && <Badge tone="neutral">Fixed dates</Badge>}
            {asksAgain && <Badge tone="neutral">Re-runs by asking the AI</Badge>}
          </div>
        )}
        {/* One footer row: where the figures came from on the left, the two actions on the right. */}
        <div className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-t border-border pt-3">
          {/* In a tile, and on phones, the source line takes its own row, so every card wraps the same way. */}
          <p className={cx("flex min-w-0 flex-wrap items-center gap-x-1 gap-y-1 text-xs text-secondary", compact ? "basis-full" : "max-sm:basis-full")}>
            {snap ? <DatasetSource snapshot={snap} /> : run ? <span>Removed dataset</span> : null}
            {(snap || run) && <span>·</span>}
            <span>
              {updatedAt ? `updated ${relativeTime(updatedAt)} · ` : ""}
              pinned {relativeTime(pin.created_at)}
            </span>
          </p>
          {confirmUnpin === pin.pin_id ? (
            <span className="ml-auto flex flex-wrap items-center gap-2">
              <span className="text-sm text-body">Unpin this answer?</span>
              <button
                type="button"
                className={dangerConfirmBtnCls}
                onClick={() => void unpin(pin)}
                disabled={busy}
                aria-label={`Confirm unpin ${pin.title}`}
              >
                {busy && <Spinner />}
                Unpin
              </button>
              <button
                ref={cancelUnpinRef}
                type="button"
                className={btn.secondary}
                onClick={() => {
                  setConfirmUnpin(null);
                  window.requestAnimationFrame(() =>
                    document.getElementById(`pin-actions-${pin.pin_id}`)?.querySelector<HTMLButtonElement>("[aria-haspopup='menu']")?.focus()
                  );
                }}
                disabled={busy}
              >
                Cancel
              </button>
            </span>
          ) : (
            <span id={`pin-actions-${pin.pin_id}`} className="ml-auto flex flex-wrap items-center gap-2">
              <button
                type="button"
                className={btn.secondary}
                onClick={() => void rerun(pin)}
                disabled={busy || updating || !canRefresh}
                aria-label={`${newer ? "Re-run on new data" : "Re-run"} ${pin.title}`}
                title={rerunTitle}
              >
                {(busy || updating) && <Spinner />}
                {/* The card's "Updating" badge names the state; the button only shows it is busy. */}
                {newer ? "Re-run on new data" : "Re-run"}
              </button>
              <ActionMenu
                menuLabel={`More actions for ${pin.title}`}
                triggerText={exporting ? "Exporting…" : "More"}
                triggerLabel={`More actions for ${pin.title}`}
                disabled={busy || saving || exporting}
                actions={menuActions}
              />
            </span>
          )}
        </div>
        {comparePin === pin.pin_id && card && kpi && (
          <CompareForm
            title={pin.title}
            kpi={kpi}
            saving={saving}
            onSave={(compare) =>
              void updateCard(pin, card.card_id, { compare }, "Comparison changed.").then((saved) => saved && setComparePin(null))
            }
            onCancel={() => setComparePin(null)}
          />
        )}
        {alertPin === pin.pin_id && (
          <form
            noValidate
            className="flex flex-wrap items-end gap-2 border-t border-border pt-3"
            aria-label={`Alert for ${pin.title}`}
            onSubmit={(e) => {
              e.preventDefault();
              void saveAlert(pin);
            }}
          >
            <div className="w-44">
              <RichSelect
                label="Flag this card when it"
                value={alertDirection}
                options={DIRECTION_OPTIONS}
                onChange={(v) => setAlertDirection(v === "below" ? "below" : "above")}
              />
            </div>
            <label className="flex min-w-[8rem] flex-1 flex-col gap-1 text-sm text-body">
              Value
              <span className="relative block">
                {figureAffixes(headline).prefix && (
                  <span aria-hidden="true" className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-base text-secondary">
                    {figureAffixes(headline).prefix.trim()}
                  </span>
                )}
                <input
                  ref={alertValueRef}
                  type="number"
                  step="any"
                  inputMode="decimal"
                  required
                  aria-invalid={Boolean(alertError)}
                  value={alertValue}
                  onChange={(e) => {
                    setAlertValue(e.target.value);
                    if (alertError) setAlertError(null);
                  }}
                  placeholder={pin.headline_value != null ? `Now ${formatNumber(pin.headline_value)}` : "e.g. 5000"}
                  className={cx(inputCls, "w-full min-w-0", figureAffixes(headline).prefix && "pl-7", alertError && "border-err")}
                />
              </span>
            </label>
            <button type="submit" className={btn.primary} disabled={saving || alertValue.trim() === ""}>
              {saving && <Spinner />}
              Save alert
            </button>
            <button type="button" className={btn.secondary} onClick={() => setAlertPin(null)}>
              Cancel
            </button>
            {alertError && (
              <p role="alert" className="basis-full text-xs text-err">
                {alertError}
              </p>
            )}
            <p className="basis-full text-xs text-secondary">
              {pin.headline_value != null
                ? "Compared with the headline figure each time this answer re-runs."
                : "This answer has no headline figure yet, so the alert can't be checked until a re-run produces one."}
            </p>
          </form>
        )}
      </li>
    );
  }
}
