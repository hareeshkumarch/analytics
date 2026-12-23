"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, errorMessage } from "@/lib/api/client";
import {
  DEFAULT_DASHBOARD,
  dashboardHref,
  dashboardPath,
  useDashboard,
  useDashboardChanges,
  useDashboardEdits,
  useDashboardPins,
  useDashboards,
  useReloadDashboards,
} from "@/lib/api/dashboards";
import type { DashboardSummaryOut, PinOut, PinRefreshBatchOut, PinRefreshOut, RefreshPinsRequest, UpdateDashboardRequest } from "@/lib/api/types";
import { toast } from "@/lib/toast";
import { anyText, useUrlState } from "@/lib/url";
import { datasetLabel, useServerDown, useWorkspace } from "@/lib/workspace";
import { ActionMenu } from "@/components/ActionMenu";
import { ConnectorLogo, logoIdForFamily } from "@/components/ConnectorLogo";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Icon } from "@/components/Icon";
import { PageHeader } from "@/components/PageHeader";
import { RichSelect, RichOption } from "@/components/RichSelect";
import { Badge, EmptyState, FilterChips, Notice, SearchInput, Skeleton, Spinner, btn, cardCls, cx, figureCls } from "@/components/ui";
import { EvidencePanel } from "@/features/ask/EvidencePanel";
import { DashboardEditor } from "@/features/dashboard/DashboardEditor";
import { CardGrid, DashboardSection, DashboardTabs, TabPanel, kindIn, useElementWidth, type CardLook } from "@/features/dashboard/DashboardGrid";
import { DashboardNameDialog, DeleteDashboardDialog, HistoryDialog, type NameMode } from "@/features/dashboard/DashboardDialogs";
import { PinCard } from "@/features/dashboard/PinCard";
import { isUpdating, shownSnapshotId } from "@/features/dashboard/cards";
import { beginDraft, useDraftStore } from "@/features/dashboard/draft";
import { breakpointFor, itemsOf, layoutOf, readingOrder, type Item } from "@/features/dashboard/layout";

const plural = (count: number, noun: string): string => `${count} ${noun}${count === 1 ? "" : "s"}`;

/** What a batch re-run did: cards with saved queries are done already, the others are being asked again. */
function batchSummary(refreshed: PinRefreshOut[]): string {
  const asked = refreshed.filter((r) => r.refresh_run_id).length;
  const updated = refreshed.length - asked;
  if (updated === 0) return `Re-running ${plural(asked, "pinned answer")} on the newest data.`;
  return `Updated ${plural(updated, "pinned answer")} with the newest data.${asked > 0 ? ` Asking the AI again about ${asked} more.` : ""}`;
}

/** What the page looks like before anything is pinned: what a pinned answer does, and a faint preview of one. */
function DashboardEmpty({ named }: { named: string | null }) {
  return (
    <div className={cx(cardCls, "grid gap-8 p-6 sm:p-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)] lg:items-center")}>
      <div>
        <h2 className="text-2xl font-[650] leading-tight tracking-[-0.02em] text-ink">Nothing pinned yet</h2>
        <p className="mt-2 max-w-prose text-base leading-relaxed text-body">
          {named
            ? `Under an answer in Ask, choose “Pin to…” and pick “${named}”. The card stays here, ready to read at a glance.`
            : "Pin an answer from Ask and it stays here, ready to read at a glance."}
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

const DESCRIPTION = "Answers you've pinned to come back to. Each one tells you when newer data has arrived.";

type WindowFilter = "any" | "7d" | "30d";
const FILTER_FROM = 6;
const isWindowFilter = (value: string): value is WindowFilter => value === "any" || value === "7d" || value === "30d";

type Sort = "auto" | "arranged" | "newest" | "oldest" | "title";

const ARRANGED: RichOption = { value: "arranged", label: "As arranged", sublabel: "Where each card was put" };
const SORT_OPTIONS: RichOption[] = [
  { value: "newest", label: "Newest first", sublabel: "Most recently pinned at the top" },
  { value: "oldest", label: "Oldest first", sublabel: "Longest-standing pins at the top" },
  { value: "title", label: "Title A–Z", sublabel: "Alphabetical by pin title" },
];
const isSort = (value: string): value is Sort => [ARRANGED, ...SORT_OPTIONS].some((o) => o.value === value);

const NO_PINS: PinOut[] = [];
const asItem = (pin: PinOut): Item => ({ item_id: pin.pin_id, kind: "card", pin_id: pin.pin_id, layouts: {} });

export function DashboardView({ dashboardId = DEFAULT_DASHBOARD }: { dashboardId?: string }) {
  const ws = useWorkspace();
  const qc = useQueryClient();
  const router = useRouter();
  const serverDown = useServerDown();
  const reloadDashboards = useReloadDashboards();
  const dashboards = useDashboards();
  const dashboardQuery = useDashboard(dashboardId);
  const dashboard = dashboardQuery.data?.dashboard_id ? dashboardQuery.data : null;
  const draft = useDraftStore((s) => (dashboard ? s.drafts[dashboard.dashboard_id] : undefined));
  const setDraft = useDraftStore((s) => s.setDraft);
  const [tabParam, setTab] = useUrlState("tab", "", anyText);
  const savedTabs = dashboard?.layout?.tabs ?? [];
  const savedTab = savedTabs.find((tab) => tab.tab_id === tabParam) ?? savedTabs[0];

  const live = useDashboardChanges(dashboardId);
  const edits = useDashboardEdits(dashboardId);
  const [stepping, setStepping] = useState(false);
  const pinsQuery = useDashboardPins(dashboardId, savedTabs.length > 1 && !draft ? savedTab.tab_id : null, {
    enabled: !dashboardQuery.isPending,
    // Changes are pushed while the stream is open; without it, poll only while a card is being worked out.
    refetchInterval: (data) => (!live && (data?.pins ?? []).some((pin) => pin.card_building || isUpdating(pin)) ? 5000 : false),
  });

  const [sortParam, setSort] = useUrlState<Sort>("sort", "auto", isSort);
  const [query, setQuery] = useUrlState("q", "", anyText);
  const [windowFilter, setWindowFilter] = useUrlState<WindowFilter>("window", "any", isWindowFilter);
  const [dataset, setDataset] = useUrlState("dataset", "all", anyText);
  const [actionError, setActionError] = useState<string | null>(null);
  const [rerunningAll, setRerunningAll] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [dialog, setDialog] = useState<NameMode | "delete" | "history" | null>(null);
  const [openEvidence, setOpenEvidence] = useState<{ source: string; evidenceId: string; quote: string | null } | null>(null);
  const { ref: canvas, width } = useElementWidth<HTMLDivElement>();
  const editButton = useRef<HTMLButtonElement>(null);
  const editing = Boolean(draft);
  const wasEditing = useRef(editing);

  useEffect(() => {
    if (editing === wasEditing.current) return;
    wasEditing.current = editing;
    const next = editing ? document.querySelector<HTMLElement>("[data-grip]") : editButton.current;
    next?.focus({ preventScroll: true });
  }, [editing]);

  const pins = pinsQuery.data?.pins ?? NO_PINS;
  const pinMap = useMemo(() => new Map(pins.map((pin) => [pin.pin_id, pin])), [pins]);
  const arranged = Boolean(dashboard?.layout);
  const defaultSort: Sort = arranged ? "arranged" : "newest";
  const sort = sortParam === "auto" || (sortParam === "arranged" && !arranged) ? defaultSort : sortParam;
  const layout = useMemo(() => layoutOf(dashboard?.layout ?? null, pins.map((pin) => pin.pin_id)), [dashboard?.layout, pins]);
  const openTab = layout.tabs.find((tab) => tab.tab_id === tabParam) ?? layout.tabs[0];
  const sections = openTab.sections.map((section) => ({
    ...section,
    items: section.items.filter((item) => item.kind === "text" || pinMap.has(item.pin_id ?? "")),
  }));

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
  const filtersActive = Boolean(q) || windowFilter !== "any" || dataset !== "all";
  const asArranged = sort === "arranged";
  const position = new Map(asArranged ? readingOrder(sections, breakpointFor(width), kindIn(pinMap)).map((id, i) => [id, i]) : []);
  const visible = pins
    .filter((p) => !q || `${p.title} ${p.question_text}`.toLowerCase().includes(q))
    .filter((p) => cutoff === null || Date.parse(p.created_at) >= cutoff)
    .filter((p) => dataset === "all" || shownSnapshotId(p) === dataset)
    .sort((a, b) =>
      asArranged
        ? (position.get(a.pin_id) ?? 0) - (position.get(b.pin_id) ?? 0)
        : sort === "title"
          ? a.title.localeCompare(b.title)
          : sort === "oldest"
            ? a.created_at.localeCompare(b.created_at)
            : b.created_at.localeCompare(a.created_at)
    );
  /** A pin is stale when its dataset has a newer approved version and no re-run is already in flight. */
  const isStale = (pin: PinOut): boolean => pin.newer_version != null && !isUpdating(pin);
  const stalePins = pins.filter(isStale);
  // Answers that need attention lead, unless someone has decided where each card goes; the chosen sort still applies within each group.
  if (!asArranged) visible.sort((a, b) => Number(isStale(b)) - Number(isStale(a)));

  async function rerunStale() {
    setRerunningAll(true);
    setActionError(null);
    try {
      const { refreshed, failed = [] } = await apiFetch<PinRefreshBatchOut>(ws.path("/pins/refresh"), {
        method: "POST",
        body: JSON.stringify({ pin_ids: stalePins.map((pin) => pin.pin_id) } satisfies RefreshPinsRequest),
      });
      if (failed.length > 0) setActionError(`Couldn't re-run ${failed.length} of ${refreshed.length + failed.length} pinned answers: ${failed[0].detail}`);
      else toast(batchSummary(refreshed));
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't re-run the pinned answers."));
    }
    await qc.invalidateQueries({ queryKey: ["pins", ws.id] });
    setRerunningAll(false);
  }

  async function makeDefault() {
    if (!dashboard) return;
    setActionError(null);
    try {
      await apiFetch(ws.path(dashboardPath(dashboard.dashboard_id)), {
        method: "PATCH",
        body: JSON.stringify({ is_default: true } satisfies UpdateDashboardRequest),
      });
      toast(`“${dashboard.name}” now opens first.`);
      await reloadDashboards();
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't make this the default dashboard."));
    }
  }

  async function step(way: "undo" | "redo") {
    const told = edits.state?.[way];
    if (!told || stepping) return;
    setStepping(true);
    setActionError(null);
    try {
      await (way === "undo" ? edits.undo() : edits.redo());
      toast(`${way === "undo" ? "Undid" : "Redid"}: ${told.summary}.`);
    } catch (err) {
      setActionError(errorMessage(err, `Couldn't ${way} the last change.`));
    } finally {
      setStepping(false);
    }
  }

  const stepRef = useRef(step);
  stepRef.current = step;
  useEffect(() => {
    if (draft) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (!(event.ctrlKey || event.metaKey) || event.altKey || target?.closest("input, textarea, select, [contenteditable='true']")) return;
      const key = event.key.toLowerCase();
      const way = key === "z" ? (event.shiftKey ? "redo" : "undo") : key === "y" ? "redo" : null;
      if (!way) return;
      event.preventDefault();
      void stepRef.current(way);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [draft]);

  function startEditing() {
    if (!dashboard) return;
    setActionError(null);
    setDraft(dashboard.dashboard_id, beginDraft(dashboard.layout_version, arranged ? layout : layoutOf(null, visible.map((pin) => pin.pin_id))));
  }

  const nowMs = Date.now();
  const windowCounts = {
    any: pins.length,
    d7: pins.filter((p) => Date.parse(p.created_at) >= nowMs - 7 * 864e5).length,
    d30: pins.filter((p) => Date.parse(p.created_at) >= nowMs - 30 * 864e5).length,
  };
  const countsDiffer = windowCounts.d7 !== windowCounts.any || windowCounts.d30 !== windowCounts.any;
  const activeFilterCount = Number(windowFilter !== "any") + Number(dataset !== "all") + Number(sort !== defaultSort);

  const listed = dashboards.find((d) => (dashboardId === DEFAULT_DASHBOARD ? d.is_default : d.dashboard_id === dashboardId));
  const title = dashboard?.name ?? listed?.name ?? "Dashboard";
  const header = (action?: React.ReactNode) => <PageHeader title={title} description={dashboard?.description || DESCRIPTION} action={action} />;

  if (serverDown) return header();

  const missing = dashboardId !== DEFAULT_DASHBOARD && dashboardQuery.error instanceof ApiError && dashboardQuery.error.status === 404;
  if (missing) {
    return (
      <div className="space-y-6">
        <PageHeader title="Dashboard not found" description="It was deleted, or the link has a mistake in it." />
        <Link href="/dashboard" className={btn.primary}>
          Open your default dashboard
        </Link>
      </div>
    );
  }

  const hasCards = pins.length > 0 || itemsOf(layout).some((item) => item.kind === "text");
  const loadError = pinsQuery.error;
  const goTo = (saved: Pick<DashboardSummaryOut, "dashboard_id" | "is_default">) => router.push(dashboardHref(saved));

  return (
    <div className="space-y-6">
      {header(
        !draft && (
          <div className="flex flex-wrap items-center gap-2">
            {dashboards.length > 1 && (
              <ActionMenu
                menuLabel="Dashboards"
                triggerText="Dashboards"
                actions={dashboards.map((d) => ({ label: d.name, checked: d.dashboard_id === dashboard?.dashboard_id, onSelect: () => goTo(d) }))}
              />
            )}
            {edits.state && (edits.state.undo || edits.state.redo) && (
              <span className="flex items-center gap-1">
                <button
                  type="button"
                  className={btn.secondary}
                  disabled={!edits.state.undo || stepping}
                  aria-label={edits.state.undo ? `Undo: ${edits.state.undo.summary}` : "Nothing to undo"}
                  title={edits.state.undo ? `Undo: ${edits.state.undo.summary}` : undefined}
                  onClick={() => void step("undo")}
                >
                  Undo
                </button>
                <button
                  type="button"
                  className={btn.secondary}
                  disabled={!edits.state.redo || stepping}
                  aria-label={edits.state.redo ? `Redo: ${edits.state.redo.summary}` : "Nothing to redo"}
                  title={edits.state.redo ? `Redo: ${edits.state.redo.summary}` : undefined}
                  onClick={() => void step("redo")}
                >
                  Redo
                </button>
              </span>
            )}
            {dashboard && hasCards && (
              <button ref={editButton} type="button" className={btn.secondary} disabled={!pinsQuery.isSuccess || width === 0} onClick={startEditing}>
                Edit layout
              </button>
            )}
            {dashboard && (
              <ActionMenu
                menuLabel="Dashboard options"
                triggerText="Options"
                triggerLabel="Dashboard options"
                actions={[
                  { label: "New dashboard…", onSelect: () => setDialog("new") },
                  { label: "Rename…", separatorAbove: true, onSelect: () => setDialog("rename") },
                  { label: "Duplicate…", onSelect: () => setDialog("duplicate") },
                  ...(arranged ? [{ label: "Earlier versions…", onSelect: () => setDialog("history") }] : []),
                  ...(dashboard.is_default
                    ? []
                    : [
                        { label: "Open this one first", hint: "Makes it the default dashboard", onSelect: () => void makeDefault() },
                        { label: "Delete dashboard…", danger: true, onSelect: () => setDialog("delete") },
                      ]),
                ]}
              />
            )}
            {pins.length > 0 && (
              // Phones reach Ask from the tab bar, so the button would only push the pins further down.
              <Link href="/ask" className={cx(stalePins.length > 1 ? btn.secondary : btn.primary, "max-sm:hidden")}>
                Ask a question
              </Link>
            )}
          </div>
        ),
      )}

      {/* A handful of pins fit on one screen, so search and filters appear only once there are more than that. */}
      {!draft && (pins.length > FILTER_FROM || filtersActive || sort !== defaultSort) && (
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
              <RichSelect
                dense
                ariaLabel="Sort pins"
                value={sort}
                options={arranged ? [ARRANGED, ...SORT_OPTIONS] : SORT_OPTIONS}
                onChange={(next) => setSort(next === defaultSort ? "auto" : (next as Sort))}
              />
            </div>
          </div>
          </div>
        </div>
      )}

      {actionError && <Notice tone="err" title={actionError} />}

      {!draft && stalePins.length > 1 && (
        <Notice
          tone="warn"
          title={`${stalePins.length} pinned answers have newer data`}
          action={
            <button type="button" className={btn.primary} disabled={rerunningAll} onClick={() => void rerunStale()}>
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
            <button type="button" className={btn.secondary} onClick={() => void pinsQuery.refetch()}>
              Try again
            </button>
          }
        >
          {errorMessage(loadError)}
        </Notice>
      )}

      {!draft && layout.tabs.length > 1 && <DashboardTabs tabs={layout.tabs} open={openTab.tab_id} onOpen={setTab} />}

      <div ref={canvas}>
        {draft && dashboard ? (
          <DashboardEditor dashboard={dashboard} draft={draft} pins={pinMap} width={width} tabId={tabParam} onTab={setTab} />
        ) : (
          <TabPanel tabs={layout.tabs} open={openTab.tab_id}>
            {pinsQuery.isPending && (
              <div className="space-y-3" aria-live="polite">
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className="h-28" />
                ))}
              </div>
            )}

            {pinsQuery.isSuccess && !hasCards && <DashboardEmpty named={dashboard && !dashboard.is_default ? dashboard.name : null} />}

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

            {hasCards &&
              width > 0 &&
              (asArranged && !filtersActive
                ? sections.map((section) => (
                    <DashboardSection key={section.section_id} section={section} pins={pinMap} width={width} renderPin={renderPin} />
                  ))
                : visible.length > 0 && (
                    <CardGrid items={visible.map(asItem)} pins={pinMap} width={width} label="Pinned answers" heading="h2" renderPin={renderPin} />
                  ))}
          </TabPanel>
        )}
      </div>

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

      <DashboardNameDialog
        mode={dialog === "new" || dialog === "rename" || dialog === "duplicate" ? dialog : null}
        dashboard={dashboard}
        onClose={() => setDialog(null)}
        onSaved={(saved) => dialog !== "rename" && goTo(saved)}
      />
      {dashboard && (
        <>
          <DeleteDashboardDialog open={dialog === "delete"} dashboard={dashboard} onClose={() => setDialog(null)} onDeleted={() => router.push("/dashboard")} />
          <HistoryDialog open={dialog === "history"} dashboard={dashboard} onClose={() => setDialog(null)} />
        </>
      )}
    </div>
  );

  function renderPin(pin: PinOut, look: CardLook) {
    return (
      <PinCard
        pin={pin}
        {...look}
        onOpenEvidence={(source, evidenceId, quote) => setOpenEvidence({ source, evidenceId, quote })}
        onError={setActionError}
      />
    );
  }
}
