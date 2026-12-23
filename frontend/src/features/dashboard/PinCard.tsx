"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, errorMessage } from "@/lib/api/client";
import { DEFAULT_DASHBOARD, cardPath, useDashboardEdits, useDashboards } from "@/lib/api/dashboards";
import type { PinListOut, PinOut, PinRefreshOut, RefreshPinRequest, UpdateCardRequest, UpdatePinRequest } from "@/lib/api/types";
import { EXPORT_FORMATS, downloadAnswerExport, type ExportFormat } from "@/lib/exportAnswer";
import { toast } from "@/lib/toast";
import { relativeTime, useHealth, useWorkspace } from "@/lib/workspace";
import { ActionMenu } from "@/components/ActionMenu";
import { AnswerCharts } from "@/components/AnswerCharts";
import type { ChartLook } from "@/components/ChartPlot";
import { DatasetSource } from "@/components/DatasetSource";
import { EvidenceContext } from "@/components/SafeMarkdown";
import { Icon } from "@/components/Icon";
import { Badge, Notice, Skeleton, Spinner, btn, btnSm, cardCls, cx, dangerConfirmBtnCls, figureCls, iconBtnLgCls, inputCls } from "@/components/ui";
import { AlertForm } from "@/features/dashboard/AlertForm";
import { CardTables, FigureButton, RerunFigures, RerunNotes } from "@/features/dashboard/CardFigures";
import { CardKpi } from "@/features/dashboard/CardKpi";
import { CompareForm } from "@/features/dashboard/CompareForm";
import { MovePinDialog } from "@/features/dashboard/DashboardDialogs";
import {
  answerText,
  evidenceSource,
  formatLike,
  isOverTime,
  isUpdating,
  onlyRestates,
  rerunResult,
  shownCharts,
  shownHeadline,
} from "@/features/dashboard/cards";

type OpenForm = "rename" | "look" | "compare" | "alert" | "move" | "unpin";

const LOOKS: { look: ChartLook; label: string }[] = [
  { look: "auto", label: "Automatic" },
  { look: "bar", label: "Bars" },
  { look: "line", label: "Line" },
  { look: "area", label: "Area" },
];

/** "in 5 h" for a time that has not come yet; "soon" once it is due. */
function timeUntil(iso: string): string {
  const minutes = Math.round((Date.parse(iso) - Date.now()) / 60000);
  if (!Number.isFinite(minutes) || minutes < 1) return "soon";
  if (minutes < 60) return `in ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `in ${hours} h`;
  return `in ${Math.round(hours / 24)} d`;
}

export function PinCard({
  pin,
  compact,
  fill,
  heading: Heading,
  onOpenEvidence,
  onError,
}: {
  pin: PinOut;
  compact: boolean;
  fill: boolean;
  heading: "h2" | "h3";
  onOpenEvidence: (source: string, evidenceId: string, quote: string | null) => void;
  onError: (message: string | null) => void;
}) {
  const ws = useWorkspace();
  const qc = useQueryClient();
  const router = useRouter();
  const maxPinTitleChars = useHealth().data?.input_limits?.max_pin_title_chars;
  const elsewhere = useDashboards().filter((dashboard) => dashboard.dashboard_id !== pin.dashboard_id);
  const edits = useDashboardEdits(pin.dashboard_id ?? DEFAULT_DASHBOARD);
  const [form, setForm] = useState<OpenForm | null>(null);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const renameInput = useRef<HTMLInputElement>(null);
  const cancelUnpin = useRef<HTMLButtonElement>(null);
  const pinPath = ws.path(`/pins/${encodeURIComponent(pin.pin_id)}`);

  useEffect(() => {
    if (form === "unpin") cancelUnpin.current?.focus();
    if (form !== "rename") return;
    const id = window.requestAnimationFrame(() => renameInput.current?.focus());
    return () => window.cancelAnimationFrame(id);
  }, [form]);

  const reload = () => qc.invalidateQueries({ queryKey: ["pins", ws.id] });
  const editPins = (edit: (pins: PinOut[]) => PinOut[]) =>
    qc.setQueriesData<PinListOut>({ queryKey: ["pins", ws.id] }, (old) => (old ? { ...old, pins: edit(old.pins) } : old));

  async function save(path: string, body: UpdatePinRequest | UpdateCardRequest, message: string, failure: string): Promise<boolean> {
    onError(null);
    setSaving(true);
    try {
      await apiFetch(path, { method: "PATCH", body: JSON.stringify(body) });
      toast(message);
      return true;
    } catch (err) {
      onError(errorMessage(err, failure));
      return false;
    } finally {
      await reload();
      setSaving(false);
    }
  }
  const updatePin = (body: UpdatePinRequest, message: string) => save(pinPath, body, message, "Couldn't change this pin.");
  const updateCard = (cardId: string, body: UpdateCardRequest, message: string) =>
    save(ws.path(`/cards/${encodeURIComponent(cardId)}`), body, message, "Couldn't change this card.");
  const closeAfter = (saved: Promise<boolean>) => void saved.then((ok) => ok && setForm(null));

  async function change(field: "title" | "chart", value: string, summary: string): Promise<boolean> {
    onError(null);
    setSaving(true);
    try {
      await edits.edit([{ op: "replace", path: cardPath(pin.pin_id, field), value }], summary);
      toast(`${summary}. Undo is at the top of the dashboard.`);
      return true;
    } catch (err) {
      onError(errorMessage(err, "Couldn't change this card."));
      return false;
    } finally {
      setSaving(false);
    }
  }

  /** Runs a card's saved queries again. A card without them, or `askAgain`, puts the question to the AI instead. */
  async function rerun(askAgain = false) {
    setBusy(true);
    onError(null);
    try {
      const res = await apiFetch<PinRefreshOut>(`${pinPath}/refresh`, {
        method: "POST",
        body: JSON.stringify({ ask_again: askAgain } satisfies RefreshPinRequest),
      });
      if (res.refresh_run_id) {
        editPins((pins) =>
          pins.map((p) => (p.pin_id === pin.pin_id ? { ...p, latest_run_id: res.refresh_run_id, latest_run_status: res.status || "queued" } : p)),
        );
        toast(`Re-running "${pin.title}" against the latest imported snapshot.`);
        await qc.invalidateQueries({ queryKey: ["runs", ws.id] });
      } else {
        toast(`"${pin.title}" now shows the latest imported data.`);
      }
    } catch (err) {
      // The reason saved queries can't run any more stays on the card itself, beside "Ask again".
      if (!(err instanceof ApiError && err.code === "card_refused")) onError(errorMessage(err, "Couldn't re-run this question."));
    } finally {
      await reload();
      setBusy(false);
    }
  }

  async function exportAs(runId: string, format: ExportFormat) {
    setExporting(true);
    onError(null);
    try {
      await downloadAnswerExport({ workspaceId: ws.id, runId, cardId: pin.card?.card_id, format, title: pin.title });
    } catch (err) {
      onError(errorMessage(err, "Couldn't export this pinned answer."));
    } finally {
      setExporting(false);
    }
  }

  async function unpin() {
    setBusy(true);
    onError(null);
    try {
      await apiFetch(pinPath, { method: "DELETE" });
      editPins((pins) => pins.filter((p) => p.pin_id !== pin.pin_id));
      void qc.invalidateQueries({ queryKey: ["dashboards", ws.id] });
      toast("Answer unpinned.");
    } catch (err) {
      onError(errorMessage(err, "Couldn't unpin this answer."));
      setBusy(false);
      setForm(null);
    }
  }

  function keepPinned() {
    setForm(null);
    window.requestAnimationFrame(() => root.current?.querySelector<HTMLButtonElement>("[aria-haspopup='menu']")?.focus());
  }

  const run = pin.shown_run ?? undefined;
  const updating = isUpdating(pin) || pin.card_building;
  const latestFailed = pin.latest_run_status === "failed";
  const snap = pin.snapshot ?? undefined;
  const newer = pin.newer_version ?? null;
  const text = answerText(pin);
  const headline = shownHeadline(pin);
  const card = pin.card;
  const result = card?.result;
  const rerunFigures = rerunResult(pin);
  const kpi = result?.kpi;
  const charts = shownCharts(pin);
  const figureSource = result ? evidenceSource(result) : null;
  const chartSource = rerunFigures ? figureSource : run ? `/runs/${encodeURIComponent(run.run_id)}` : null;
  const openFrom = (source: string | null) => (evidenceId: string, quote: string | null) => source && onOpenEvidence(source, evidenceId, quote);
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
  const ownRerun = result && result.trigger !== "pin" ? result.executed_at : null;
  const updatedAt = ownRerun ?? (run && run.run_id !== pin.run_id ? run.created_at : null);
  const canRefresh = Boolean(snap);
  const rerunTitle = !canRefresh
    ? "Dataset was deleted"
    : card?.repeatable
      ? "Run this card's saved queries on your newest import"
      : newer
        ? "Ask again with the newest import"
        : "Ask the same question again";
  const status = updating
    ? ({ tone: "info", label: "Updating" } as const)
    : latestFailed
      ? ({ tone: "err", label: "Re-run failed" } as const)
      : !snap && run
        ? ({ tone: "warn", label: "Dataset removed" } as const)
        : newer
          ? ({ tone: "warn", label: "Newer data available" } as const)
          : null;
  const schedule = pin.schedule === "daily" || pin.schedule === "weekly" ? pin.schedule : null;
  const exportRunId = run?.status === "completed" ? run.run_id : null;
  const openForm = (next: OpenForm) => () => {
    if (next === "rename") setTitle(pin.title);
    setForm(next);
  };
  const menuActions = [
    ...(card
      ? [
          {
            label: "Ask about this card",
            hint: "The analyst sees the card's query and figures",
            onSelect: () => router.push(`/ask?about_card=${encodeURIComponent(card.card_id)}&about_title=${encodeURIComponent(pin.title)}`),
          },
        ]
      : []),
    { label: "Rename title…", onSelect: openForm("rename") },
    ...(charts.length > 0 ? [{ label: "Chart type…", onSelect: openForm("look") }] : []),
    ...(elsewhere.length > 0 ? [{ label: "Move to another dashboard…", onSelect: openForm("move") }] : []),
    ...(canRefresh && card?.repeatable
      ? [{ label: "Ask again", hint: "Writes a new answer with the AI, which counts towards your daily limits", onSelect: () => void rerun(true) }]
      : []),
    // Kept while the dataset is gone only so an existing setting can still be switched off.
    ...(canRefresh || pin.auto_refresh
      ? [
          {
            label: "Auto re-run on new data",
            hint: "Uses your newest imported snapshot, not live sources",
            checked: Boolean(pin.auto_refresh),
            separatorAbove: true,
            onSelect: () =>
              void updatePin(
                { auto_refresh: !pin.auto_refresh },
                pin.auto_refresh ? "Automatic re-runs turned off." : "This answer will re-run when newer data is approved.",
              ),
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
                ? updateCard(card.card_id, { dates: "fixed" }, "The card now keeps the dates it shows.")
                : updateCard(card.card_id, { dates: "rolling" }, "The card's dates now follow the calendar.")),
          },
        ]
      : []),
    ...(canRefresh && kpi && !kpi.is_change ? [{ label: "Compare with…", onSelect: openForm("compare") }] : []),
    ...(canRefresh && schedule !== "daily"
      ? [{ label: "Re-run every day", onSelect: () => void updatePin({ schedule: "daily" }, "Scheduled daily against latest imported data.") }]
      : []),
    ...(canRefresh && schedule !== "weekly"
      ? [{ label: "Re-run every week", onSelect: () => void updatePin({ schedule: "weekly" }, "Scheduled weekly against latest imported data.") }]
      : []),
    ...(schedule ? [{ label: "Stop scheduled re-runs", onSelect: () => void updatePin({ schedule: "off" }, "Scheduled re-runs turned off.") }] : []),
    ...(!pin.shown_part || pin.headline_value != null || pin.alert
      ? [{ label: pin.alert ? "Change alert…" : "Set alert…", separatorAbove: true, onSelect: openForm("alert") }]
      : []),
    ...(pin.alert ? [{ label: "Remove alert", onSelect: () => void updatePin({ clear_alert: true }, "Alert removed.") }] : []),
    ...(exportRunId
      ? EXPORT_FORMATS.map((fmt, idx) => ({
          label: fmt.label,
          separatorAbove: idx === 0,
          onSelect: () => void exportAs(exportRunId, fmt),
        }))
      : []),
    { label: "Unpin", danger: true, separatorAbove: true, onSelect: openForm("unpin") },
  ];

  return (
    <div ref={root} className={cx(cardCls, "flex h-full w-full min-w-0 flex-col gap-3 p-4 transition-colors hover:border-border-strong/60 sm:p-5")}>
      <div className="flex items-start justify-between gap-2 group-data-[editing]/card:pr-14">
        {form === "rename" ? (
          <form
            className="flex min-w-0 flex-1 flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (title.trim()) closeAfter(change("title", title.trim(), `Renamed “${pin.title}” to “${title.trim()}”`));
            }}
          >
            <input
              ref={renameInput}
              aria-label={`Rename ${pin.title}`}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={maxPinTitleChars}
              className={cx(inputCls, "min-w-[160px] flex-1")}
            />
            {/* Same 32px height as the field they sit beside. */}
            <button type="submit" disabled={!title.trim() || saving} className={btn.primary}>
              {saving && <Spinner />}
              Save
            </button>
            <button type="button" onClick={() => setForm(null)} disabled={saving} className={btn.secondary}>
              Cancel
            </button>
          </form>
        ) : (
          // The title opens the answer, so the card needs no separate Open button.
          <Heading className="min-w-0 flex-1 text-md font-semibold leading-snug text-ink">
            <Link
              href={`/ask?run=${encodeURIComponent(run?.run_id ?? pin.run_id)}`}
              className="relative rounded-sm decoration-border-strong underline-offset-4 before:absolute before:-inset-x-1 before:-inset-y-[13px] before:content-[''] hover:underline"
            >
              {pin.title}
            </Link>
          </Heading>
        )}
        {status && (
          <span className="group-data-[editing]/card:hidden">
            <Badge tone={status.tone} dot pulse={updating}>
              {status.label}
            </Badge>
          </span>
        )}
        {form !== "rename" && (
          <span className="-mr-1.5 -mt-1 flex shrink-0 items-center gap-0.5 group-data-[editing]/card:hidden [@media(pointer:coarse)]:-mr-3 [@media(pointer:coarse)]:-mt-2.5">
            <button
              type="button"
              className={newer ? cx(btnSm.secondary, "mr-1") : iconBtnLgCls}
              onClick={() => void rerun()}
              disabled={busy || updating || !canRefresh}
              aria-label={`${newer ? "Re-run on new data" : "Re-run"} ${pin.title}`}
              title={rerunTitle}
            >
              {busy || updating ? <Spinner /> : <Icon name="refresh" className="h-4 w-4" />}
              {newer && "Re-run on new data"}
            </button>
            <ActionMenu
              menuLabel={`More actions for ${pin.title}`}
              triggerText={exporting ? <Spinner /> : <Icon name="dots" className="h-4 w-4" strokeWidth={2.5} />}
              triggerLabel={`More actions for ${pin.title}`}
              triggerClassName={iconBtnLgCls}
              chevron={false}
              disabled={busy || saving || exporting}
              actions={menuActions}
            />
          </span>
        )}
      </div>
      {pin.question_text.trim() !== pin.title.trim() && (
        <p className={cx("text-sm leading-relaxed text-secondary", compact && "line-clamp-2")}>{pin.question_text}</p>
      )}
      {/* The figure is never shown on its own: the answer's first sentence sits under it as its label, unless it
          only restates the figure, when the card's title does that job. */}
      {rerunFigures ? (
        <RerunFigures result={rerunFigures} alert={alertLine} comparison={comparison} onOpen={openFrom(figureSource)} />
      ) : (
        !(pin.shown_part && run) && (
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
        )
      )}
      {pin.card_building && !rerunFigures && charts.length === 0 && (
        <div role="status" className="space-y-2">
          <span className="sr-only">Working out this card&rsquo;s figures…</span>
          <Skeleton className="h-9 w-32" />
          <Skeleton className="h-4 w-3/4" />
        </div>
      )}
      <EvidenceContext.Provider value={chartSource ? (evidenceId) => openFrom(chartSource)(evidenceId, null) : null}>
        <AnswerCharts charts={charts} small contextTitle={pin.title} look={pin.chart} />
      </EvidenceContext.Provider>
      <EvidenceContext.Provider value={figureSource ? (evidenceId) => openFrom(figureSource)(evidenceId, null) : null}>
        <CardTables tables={result?.tables ?? []} contextTitle={pin.title} fill={fill} />
      </EvidenceContext.Provider>
      {rerunFigures && <RerunNotes notes={rerunFigures.notes} writtenAt={run?.created_at ?? null} writtenText={text} />}
      {card?.error && (
        <Notice
          tone="warn"
          title={card.error}
          action={
            <button type="button" className={btn.secondary} disabled={busy || updating || !canRefresh} onClick={() => void rerun(true)}>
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
          title={schedule || pin.auto_refresh ? "Re-runs query your latest imported snapshot; they don't pull from external sources." : undefined}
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
      <div className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-t border-border pt-3">
        <p className="flex min-w-0 flex-1 items-center gap-x-1 overflow-hidden whitespace-nowrap text-xs text-secondary [&>*:first-child]:min-w-0">
          {snap ? <DatasetSource snapshot={snap} /> : run ? <span>Removed dataset</span> : null}
          {(snap || run) && <span aria-hidden="true">·</span>}
          <span>
            {updatedAt ? `updated ${relativeTime(updatedAt)} · ` : ""}
            pinned {relativeTime(pin.created_at)}
          </span>
        </p>
        {form === "unpin" && (
          <span className="ml-auto flex flex-wrap items-center gap-2">
            <span className="text-sm text-body">Unpin this answer?</span>
            <button type="button" className={dangerConfirmBtnCls} onClick={() => void unpin()} disabled={busy} aria-label={`Confirm unpin ${pin.title}`}>
              {busy && <Spinner />}
              Unpin
            </button>
            <button ref={cancelUnpin} type="button" className={btn.secondary} onClick={keepPinned} disabled={busy}>
              Cancel
            </button>
          </span>
        )}
      </div>
      {form === "look" && (
        <div role="group" aria-label={`Chart type for ${pin.title}`} className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
          <span className="text-sm text-body">Draw charts as</span>
          {LOOKS.map(({ look, label }) => (
            <button
              key={look}
              type="button"
              aria-pressed={pin.chart === look}
              disabled={saving}
              className={pin.chart === look ? btn.primary : btn.secondary}
              onClick={() => closeAfter(change("chart", look, `Drew “${pin.title}” as ${label.toLowerCase()}`))}
            >
              {label}
            </button>
          ))}
          <button type="button" className={btn.ghost} onClick={() => setForm(null)} disabled={saving}>
            Cancel
          </button>
        </div>
      )}
      {form === "compare" && card && kpi && (
        <CompareForm
          title={pin.title}
          kpi={kpi}
          saving={saving}
          onSave={(compare) => closeAfter(updateCard(card.card_id, { compare }, "Comparison changed."))}
          onCancel={() => setForm(null)}
        />
      )}
      {form === "alert" && (
        <AlertForm
          pin={pin}
          saving={saving}
          onSave={(alert) => closeAfter(updatePin({ alert }, "Alert saved. The card is flagged whenever the figure crosses it."))}
          onCancel={() => setForm(null)}
        />
      )}
      <MovePinDialog open={form === "move"} pin={pin} dashboards={elsewhere} onClose={() => setForm(null)} />
    </div>
  );
}
