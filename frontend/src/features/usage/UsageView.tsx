"use client";

import { isSpace, trimEnd } from "@/lib/scan";
import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { anyText, useUrlState } from "@/lib/url";
import { apiFetch, errorMessage } from "@/lib/api/client";
import { RichSelect, RichOption } from "@/components/RichSelect";
import { PageHeader } from "@/components/PageHeader";
import { DataTable, SortDir } from "@/features/data/DataTable";
import { Details, EmptyState, FilterChips, Notice, SearchInput, Skeleton, SkeletonRows, btn, btnSm, cardCls, cx, figureCls, sectionTitleCls } from "@/components/ui";
import { providerLabel, relativeTime, useServerDown, useWorkspace } from "@/lib/workspace";
import { useWorkspaceSettings, zoneName, zoneOffsetMinutes } from "@/lib/workspaceSettings";
import type { ModelUsageOut, RunUsageOut, ToolUsageOut, UsageOut } from "@/lib/api/types";

type RunUsageItem = RunUsageOut;
type ModelUsageItem = ModelUsageOut;
type UsageResponse = UsageOut;

type WindowKey = "24h" | "7d" | "30d" | "90d" | "all";
type Metric = "tokens" | "cost" | "runs";
type RunSortKey = "when" | "calls" | "tokens" | "cost";


const UsageBarChart = dynamic(() => import("@/features/usage/UsageBarChart").then((m) => m.UsageBarChart), {
  ssr: false,
  loading: () => <Skeleton className="h-full w-full" />,
});
const REFRESH_MS = 15000;

const WINDOW_OPTIONS: { value: WindowKey; label: string }[] = [
  { value: "24h", label: "24 hours" },
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "90d", label: "90 days" },
  { value: "all", label: "All time" },
];

const HOUR_MS = 3600 * 1000;
const DAY_MS = 24 * HOUR_MS;
const RUN_TABLE_ROWS = 100;
// The API returns at most this many questions per request.
const RUN_TABLE_MAX = 500;
const WINDOW_HOURS: Record<WindowKey, number | null> = { "24h": 24, "7d": 168, "30d": 720, "90d": 2160, all: null };

const statusDot = (tone: string) => <span aria-hidden="true" className={`h-2 w-2 shrink-0 rounded-full ${tone}`} />;

const STATUS_OPTIONS: RichOption[] = [
  { value: "all", label: "All statuses", sublabel: "Every question in the time window" },
  { value: "completed", label: "Completed", sublabel: "Finished with an answer", icon: statusDot("bg-ok-dot") },
  { value: "running", label: "Running", sublabel: "Being answered now", icon: statusDot("bg-warn-dot") },
  { value: "awaiting_input", label: "Needs input", sublabel: "Waiting for your clarification", icon: statusDot("bg-warn-dot") },
  { value: "queued", label: "Queued", sublabel: "Waiting for a free slot", icon: statusDot("bg-warn-dot") },
  { value: "failed", label: "Failed", sublabel: "Stopped with an error", icon: statusDot("bg-err-dot") },
  { value: "cancelled", label: "Cancelled", sublabel: "Stopped by someone", icon: statusDot("bg-secondary") },
  { value: "deleted", label: "Deleted", sublabel: "Removed, but its cost still counts", icon: statusDot("bg-secondary") },
];

const MODE_OPTIONS: RichOption[] = [
  { value: "all", label: "All modes", sublabel: "Quick and Deep questions" },
  { value: "quick", label: "Quick", sublabel: "One analyst" },
  { value: "deep", label: "Deep", sublabel: "Several steps with an evidence review" },
];

const isWindowKey = (value: string): value is WindowKey => WINDOW_OPTIONS.some((o) => o.value === value);
const isStatusFilter = (value: string): value is string => STATUS_OPTIONS.some((o) => o.value === value);
const isModeFilter = (value: string): value is string => MODE_OPTIONS.some((o) => o.value === value);
const isMetric = (value: string): value is Metric => value === "tokens" || value === "cost" || value === "runs";

const STATUS_DOT: Record<string, string> = {
  completed: "bg-ok-dot",
  failed: "bg-err-dot",
  running: "bg-warn-dot",
  awaiting_input: "bg-warn-dot",
  queued: "bg-warn-dot",
  cancelled: "bg-secondary",
};

// Three significant digits so axis ticks such as 2,250 read "2.25K" rather than a rounded "2.3K".
const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumSignificantDigits: 3 });

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 });

const usdCompact = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumSignificantDigits: 3 });

/** Dollars with grouping and two decimals, so a column of costs lines up; a cost under a cent reads "< $0.01". */
function formatCost(value: number): string {
  return value > 0 && value < 0.01 ? "< $0.01" : usd.format(value);
}

/** The Cost tile's figure: $1,000 and over shortened to "$12.9K", like the Tokens tile, so it fits a fifth of the row. */
function formatTileCost(value: number): string {
  return value >= 1000 ? usdCompact.format(value) : formatCost(value);
}

/** A cost some model calls had no price for is at least the amount shown: a "+" hangs after it, so figures still line up. */
function AtLeast({ children }: { children: React.ReactNode }) {
  return (
    <span className="relative" title="Some model calls had no listed price, so the cost is at least this">
      <span className="sr-only">At least </span>
      {children}
      <span aria-hidden="true" className="absolute left-full pl-px text-secondary">
        +
      </span>
    </span>
  );
}

/** A lower bound under a cent says nothing, so it reads "Unknown", the word used for a cost with no price at all. */
function partialCost(value: number, format = formatCost): React.ReactNode {
  return value < 0.01 ? <span className="text-secondary">Unknown</span> : <AtLeast>{format(value)}</AtLeast>;
}

function formatSeconds(ms: number): string {
  if (ms < 100) return "Under 0.1 s";
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

function formatAxisCost(value: number): string {
  if (value === 0) return "$0";
  if (value < 0.01) return `$${value.toFixed(4)}`;
  if (value < 1) return `$${value.toFixed(2)}`;
  return `$${compact.format(value)}`;
}

function Stat({
  label,
  value,
  hint,
  loading,
  title,
  className,
}: {
  label: string;
  value: React.ReactNode;
  hint: string;
  loading: boolean;
  title?: string;
  className?: string;
}) {
  return (
    <div className={cx("min-w-0 border-border px-5 py-4", className)}>
      <dt className="text-xs font-medium text-secondary">{label}</dt>
      <dd title={title} className={cx("mt-1.5 truncate", figureCls)}>{loading ? <Skeleton className="h-8 w-16" /> : value}</dd>
      <dd className="mt-1 text-xs text-secondary">{hint}</dd>
    </div>
  );
}

function ModelUsage({
  models,
  provider,
  onProvider,
  windowLabel,
  loading,
}: {
  models: ModelUsageItem[];
  provider: string;
  onProvider: (value: string) => void;
  windowLabel: string;
  loading: boolean;
}) {
  const [barMetric, setBarMetric] = useState<Metric>("tokens");
  const providers = Array.from(new Set(models.map((m) => m.provider_id))).sort();
  const active = providers.includes(provider) ? provider : "all";
  const shown = active === "all" ? models : models.filter((m) => m.provider_id === active);
  const value = (m: ModelUsageItem) => (barMetric === "cost" ? Number(m.total_cost_usd) || 0 : barMetric === "runs" ? m.calls : m.total_tokens);
  const rawMax = Math.max(...shown.map(value), 0);
  const max = rawMax > 0 ? rawMax : 1;
  const barLabel = barMetric === "cost" ? "cost" : barMetric === "runs" ? "model calls" : "tokens";
  return (
    <section aria-labelledby="usage-models" className={cx(cardCls, "space-y-4 p-5 sm:p-6")}>
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <h2 id="usage-models" className={sectionTitleCls}>
            By model
          </h2>
          <p className="mt-0.5 text-xs text-secondary">All model calls {windowLabel === "All time" ? "of all time" : `in the last ${windowLabel.toLowerCase()}`} across all modes and statuses. Bars show {barLabel}.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <FilterChips
            label="Model metric"
            value={barMetric}
            onChange={setBarMetric}
            options={[
              { value: "tokens", label: "Tokens" },
              { value: "cost", label: "Cost" },
              { value: "runs", label: "Calls" },
            ]}
          />
          {/* A dropdown, so the provider filter doesn't run into the metric chips as one long row of toggles. */}
          {providers.length > 1 && (
            <div className="w-[170px]">
              <RichSelect
                dense
                ariaLabel="Provider"
                value={active}
                onChange={onProvider}
                options={[{ value: "all", label: "All providers" }, ...providers.map((p) => ({ value: p, label: providerLabel(p) }))]}
              />
            </div>
          )}
        </div>
      </div>
      {loading ? (
        <SkeletonRows rows={3} />
      ) : shown.length === 0 ? (
        <EmptyState title="No model calls in this window" />
      ) : (
        <DataTable label="Usage by model" minWidth="sm:min-w-[540px] xl:min-w-[720px]" stack head={[
            "Model",
            { label: `Share of ${barLabel}`, srOnly: true, className: "hidden w-[28%] xl:table-cell" },
            { label: "Calls", align: "right" },
            { label: "Tokens", align: "right" },
            { label: "Cost", align: "right" },
            { label: "Avg latency", align: "right" },
          ]}>
              {shown.map((m) => (
                <tr key={`${m.provider_id}:${m.model_id}`} className="border-t border-border">
                  <td data-stack-lead="" className="px-3.5 py-3">
                    <span className="block font-mono text-sm font-medium text-ink">{m.model_id}</span>
                    <span className="block text-xs text-secondary">{providerLabel(m.provider_id)}</span>
                  </td>
                  <td data-stack-hide="" className="hidden px-3.5 py-3 xl:table-cell">
                    <div className="h-2 overflow-hidden rounded-sm bg-panel" aria-hidden="true">
                      <div className="h-full rounded-sm bg-data-1" style={{ width: `${(value(m) / max) * 100}%` }} />
                    </div>
                  </td>
                  <td data-label="Calls" className="px-3.5 py-3 text-right tabular-nums">
                    {m.calls.toLocaleString()}
                    {m.unsettled_calls > 0 && (
                      <span className="block whitespace-nowrap text-xs text-secondary" title="Calls that failed or are still running">
                        {m.unsettled_calls} unfinished
                      </span>
                    )}
                  </td>
                  <td data-label="Tokens" className="px-3.5 py-3 text-right tabular-nums">{m.total_tokens.toLocaleString()}</td>
                  <td data-label="Cost" className="px-3.5 py-3 text-right tabular-nums">
                    {m.cost_unknown ? (
                      <span className="text-secondary" title="This model has no listed price">
                        Unknown
                      </span>
                    ) : (
                      formatCost(Number(m.total_cost_usd) || 0)
                    )}
                  </td>
                  <td data-label="Avg latency" className="px-3.5 py-3 text-right tabular-nums text-body">
                    {m.avg_latency_ms === null ? "—" : formatSeconds(m.avg_latency_ms)}
                  </td>
                </tr>
              ))}
            </DataTable>
      )}
    </section>
  );
}

const TOOL_LABELS: Record<string, string> = {
  inspect_schema: "Inspect schema",
  run_query_ir: "Run query",
  calculate: "Calculate",
};

const QUESTION_CHARS = 160;

/**
 * A long question shortened at a word, by length rather than by a line clamp: extra text spacing (WCAG 1.4.12) then
 * never hides more of it. The full question is in the link's title and opens with the link.
 */
function shortQuestion(question: string | null | undefined): string {
  const text = question?.trim() || "Untitled question";
  if (text.length <= QUESTION_CHARS) return text;
  const cut = text.slice(0, QUESTION_CHARS - 1);
  return `${trimEnd(cut.slice(0, cut.lastIndexOf(" ") > 100 ? cut.lastIndexOf(" ") : cut.length), (ch) => isSpace(ch) || ",;:.".includes(ch))}…`;
}

function sentenceCase(id: string): string {
  const words = id.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function ToolUsage({ tools, loading }: { tools: ToolUsageOut[]; loading: boolean }) {
  return (
    <section aria-label="Tool calls" className={cx(cardCls, "px-5 py-3 sm:px-6")}>
      <Details summary="Technical details: tool calls">
        <p className="mb-3 text-xs text-secondary">Every data tool the agents called, with how often a call was invalid, repeated, timed out or answered from the query cache.</p>
      {loading ? (
        <SkeletonRows rows={3} />
      ) : tools.length === 0 ? (
        <EmptyState title="No tool calls in this window" />
      ) : (
        <DataTable label="Tool calls" minWidth="min-w-[720px]" head={[
            "Tool",
            ...["Calls", "Per step", "Failed", "Invalid", "Repeated", "Timed out", "Cached", "Avg time"].map((label) => ({ label, align: "right" as const })),
          ]}>
              {tools.map((t) => (
                <tr key={t.tool} className="border-t border-border">
                  <td className="px-3.5 py-3 font-medium text-ink">{TOOL_LABELS[t.tool] ?? sentenceCase(t.tool)}</td>
                  <td className="px-3.5 py-3 text-right tabular-nums">{t.calls.toLocaleString()}</td>
                  <td className="px-3.5 py-3 text-right tabular-nums">{t.calls_per_task}</td>
                  <td className="px-3.5 py-3 text-right tabular-nums">{t.failed_calls}</td>
                  <td className="px-3.5 py-3 text-right tabular-nums">{t.invalid_calls}</td>
                  <td className="px-3.5 py-3 text-right tabular-nums">{t.duplicate_calls}</td>
                  <td className="px-3.5 py-3 text-right tabular-nums">{t.timeouts}</td>
                  <td className="px-3.5 py-3 text-right tabular-nums">{t.cache_hits ?? 0}</td>
                  <td className="px-3.5 py-3 text-right tabular-nums text-body">{formatSeconds(t.avg_duration_ms)}</td>
                </tr>
              ))}
            </DataTable>
      )}
      </Details>
    </section>
  );
}

/**
 * Buckets follow the business time zone from Settings, on its offset today, as the server does with the same offset:
 * a day starts at that zone's midnight. Times are shown on that clock, not the browser's.
 */
function floorBucket(date: Date, hourly: boolean, offset: number): Date {
  const shift = offset * 60_000;
  const unit = hourly ? HOUR_MS : DAY_MS;
  return new Date(Math.floor((date.getTime() + shift) / unit) * unit - shift);
}

/** The start of the window's first whole bucket: 24 hours or N days, the current one included. */
export function windowStart(windowKey: WindowKey, now: Date, offset: number): Date | null {
  const hours = WINDOW_HOURS[windowKey];
  if (hours === null) return null;
  const hourly = windowKey === "24h";
  const unit = hourly ? HOUR_MS : DAY_MS;
  return new Date(floorBucket(now, hourly, offset).getTime() - ((hours * HOUR_MS) / unit - 1) * unit);
}

/** An hour's axis tick is its hour ("2 PM"), except midnight, which names the new day; a day's is "Dec 3". */
function formatBucketLabel(start: Date, hourly: boolean, offset: number): string {
  const wall = new Date(start.getTime() + offset * 60_000);
  if (hourly && wall.getUTCHours() !== 0) return wall.toLocaleTimeString(undefined, { hour: "numeric", timeZone: "UTC" });
  return wall.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
}

/** The bucket's full time for the tooltip: "Wed, Dec 3, 2 PM" or "Wed, Dec 3". */
function formatBucketTitle(start: Date, hourly: boolean, offset: number): string {
  const wall = new Date(start.getTime() + offset * 60_000);
  return wall.toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", timeZone: "UTC", ...(hourly ? { hour: "numeric" } : {}) });
}

type BucketPoint = { startMs: number; key: string; label: string; title: string; tokens: number; cost: number; runs: number };

function bucketPoint(start: Date, hourly: boolean, offset: number, key = start.toISOString()): BucketPoint {
  return { startMs: start.getTime(), key, label: formatBucketLabel(start, hourly, offset), title: formatBucketTitle(start, hourly, offset), tokens: 0, cost: 0, runs: 0 };
}

/** Fill empty hours/days inside bounded windows so sparse activity renders on a continuous timeline. */
function fillBucketGaps(points: BucketPoint[], windowKey: WindowKey, offset: number): BucketPoint[] {
  if (!points.length) return [];
  const hourly = windowKey === "24h";
  const byStart = new Map<number, BucketPoint>();
  for (const pt of points) {
    const prev = byStart.get(pt.startMs);
    if (prev) {
      prev.tokens += pt.tokens;
      prev.cost += pt.cost;
      prev.runs += pt.runs;
    } else {
      byStart.set(pt.startMs, { ...pt });
    }
  }
  const now = new Date();
  const start = windowStart(windowKey, now, offset);
  if (start === null) return Array.from(byStart.values()).sort((a, b) => a.startMs - b.startMs);
  const unit = hourly ? HOUR_MS : DAY_MS;
  const end = floorBucket(now, hourly, offset).getTime();
  const first = start.getTime();
  const maxStart = Math.max(end, ...byStart.keys());
  const out: BucketPoint[] = [];
  for (let ms = Math.min(first, ...byStart.keys()), guard = 0; guard < 400 && ms <= maxStart; ms += unit, guard++) {
    out.push(byStart.get(ms) ?? bucketPoint(new Date(ms), hourly, offset));
  }
  return out;
}

/** Bucket runs by hour (24 h view) or by day (longer views) so the chart stays readable at any volume. */
function bucketRuns(runs: RunUsageItem[], windowKey: WindowKey, offset: number) {
  const hourly = windowKey === "24h";
  const points: BucketPoint[] = [];
  for (const r of runs) {
    const t = r.created_at ? new Date(r.created_at) : null;
    if (!t || Number.isNaN(t.getTime())) continue;
    points.push({ ...bucketPoint(floorBucket(t, hourly, offset), hourly, offset), tokens: r.total_tokens, cost: Number(r.total_cost_usd) || 0, runs: 1 });
  }
  return fillBucketGaps(points, windowKey, offset);
}

export function UsageView() {
  const ws = useWorkspace();
  const serverDown = useServerDown();
  const settings = useWorkspaceSettings(ws.id);
  const businessZone = settings.data?.business_timezone;
  const zoneOffset = businessZone ? zoneOffsetMinutes(businessZone) : null;
  const offset = zoneOffset ?? -new Date().getTimezoneOffset();
  const [windowFilter, setWindowFilter] = useUrlState<WindowKey>("window", "7d", isWindowKey);
  const [statusFilter, setStatusFilter] = useUrlState("status", "all", isStatusFilter);
  const [modeFilter, setModeFilter] = useUrlState("mode", "all", isModeFilter);
  const [search, setSearch] = useUrlState("q", "", anyText);
  const [metric, setMetric] = useUrlState<Metric>("metric", "tokens", isMetric);
  const [providerFilter, setProviderFilter] = useUrlState("provider", "all", anyText);


  const [sort, setSort] = useState<{ key: RunSortKey; dir: SortDir }>({ key: "when", dir: "desc" });
  const [rowLimit, setRowLimit] = useState(RUN_TABLE_ROWS);
  // Wait for a pause in typing before asking the server to search.
  const [searchTerm, setSearchTerm] = useState(search);
  useEffect(() => {
    const id = window.setTimeout(() => setSearchTerm(search.trim()), 300);
    return () => window.clearTimeout(id);
  }, [search]);

  const since = windowStart(windowFilter, new Date(), offset)?.toISOString() ?? null;
  // The server filters, sorts and pages over every question in the window, and totals the chart.
  const params = new URLSearchParams({
    sort: sort.key,
    order: sort.dir,
    limit: String(rowLimit),
    bucket: windowFilter === "24h" ? "hour" : "day",
    tz_offset_minutes: String(offset),
  });
  if (since) params.set("since", since);
  if (statusFilter !== "all") params.set("status", statusFilter);
  if (modeFilter !== "all") params.set("mode", modeFilter);
  if (searchTerm) params.set("q", searchTerm);
  const queryString = params.toString();
  const { data, isLoading, error, dataUpdatedAt, refetch } = useQuery({
    queryKey: ["usage", ws.id, queryString],
    queryFn: () => apiFetch<UsageResponse>(ws.path(`/usage?${queryString}`)),
    refetchInterval: REFRESH_MS,
    // Wait for the business time zone so the chart isn't fetched twice, once on the browser's clock.
    enabled: !settings.isLoading,
    // Keep the current rows on screen while a new sort or filter loads.
    placeholderData: keepPreviousData,
  });

  const runs = useMemo(() => data?.runs ?? [], [data]);
  const matchedCount = data?.matched_count ?? runs.length;
  const sortable = (label: string, key: RunSortKey) => ({
    label,
    align: key === "when" ? undefined : ("right" as const),
    sort: {
      dir: sort.key === key ? sort.dir : null,
      // A new column starts with its largest values; clicking again flips it.
      onToggle: () => setSort((s) => ({ key, dir: s.key === key && s.dir === "desc" ? "asc" : "desc" })),
    },
  });

  const filtersActive = modeFilter !== "all" || statusFilter !== "all" || search.trim() !== "";
  const totals = useMemo(() => {
    const summary = data?.summary;
    if (summary) {
      return {
        runs: summary.runs,
        attempts: summary.attempts,
        tokens: summary.tokens,
        cost: Number(summary.cost_usd) || 0,
        incomplete: summary.incomplete,
        successRate: summary.finished ? Math.round((summary.completed / summary.finished) * 100) : null,
        byMode: summary.by_mode.map((m) => ({ mode: m.mode, runs: m.runs })),
      };
    }
    // Older API responses carry no summary: fall back to the rows we were given.
    const finished = runs.filter((r) => ["completed", "failed", "cancelled"].includes(r.status ?? ""));
    const completed = runs.filter((r) => r.status === "completed").length;
    return {
      runs: runs.length,
      attempts: runs.reduce((sum, r) => sum + r.used_attempts, 0),
      tokens: runs.reduce((sum, r) => sum + r.total_tokens, 0),
      cost: runs.reduce((sum, r) => sum + (Number(r.total_cost_usd) || 0), 0),
      incomplete: runs.filter((r) => r.incomplete).length,
      successRate: finished.length ? Math.round((completed / finished.length) * 100) : null,
      byMode: ["quick", "deep"].map((mode) => ({ mode, runs: runs.filter((r) => (r.mode ?? "quick") === mode).length })),
    };
  }, [runs, data]);

  const chartData = useMemo(() => {
    const buckets = data?.buckets;
    if (!buckets?.length) return bucketRuns(runs, windowFilter, offset);
    const hourly = windowFilter === "24h";
    const points = buckets
      .map((b) => {
        const parsed = new Date(b.start);
        if (Number.isNaN(parsed.getTime())) return null;
        return { ...bucketPoint(floorBucket(parsed, hourly, offset), hourly, offset, b.start), tokens: b.tokens, cost: Number(b.cost_usd) || 0, runs: b.runs };
      })
      .filter((pt): pt is NonNullable<typeof pt> => pt !== null);
    return fillBucketGaps(points, windowFilter, offset);
  }, [data, runs, windowFilter, offset]);
  const metricLabel = metric === "tokens" ? "Tokens" : metric === "cost" ? "Cost (USD)" : "Questions";
  const hasAnyRuns = (data?.run_count ?? 0) > 0;
  const windowLabel = WINDOW_OPTIONS.find((o) => o.value === windowFilter)?.label ?? "";
  const widerWindow = WINDOW_OPTIONS[WINDOW_OPTIONS.findIndex((o) => o.value === windowFilter) + 1];

  function clearFilters() {
    setStatusFilter("all");
    setModeFilter("all");
    setSearch("");
  }

  if (serverDown) {
    return <PageHeader title="Usage" description="How many questions were asked and what the AI provider charged for them. A cost with a + is at least that much: some model calls had no listed price." />;
  }

  const failed = Boolean(error) && !data;

  const runFilters = (
    <div className="flex flex-wrap items-center gap-2.5" role="group" aria-label="Filter questions">
      <SearchInput dense className="w-full sm:w-[240px]" label="Search questions" placeholder="Search questions" value={search} onChange={setSearch} />
      <RichSelect dense triggerClassName="min-w-[148px] whitespace-nowrap" ariaLabel="Run status" value={statusFilter} options={STATUS_OPTIONS} onChange={setStatusFilter} />
      <RichSelect dense triggerClassName="min-w-[132px] whitespace-nowrap" ariaLabel="Run mode" value={modeFilter} options={MODE_OPTIONS} onChange={setModeFilter} />
      {filtersActive && (
        <button
          type="button"
          onClick={clearFilters}
          className={btnSm.ghost}
        >
          Reset filters
        </button>
      )}
    </div>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Usage"
        description="How many questions were asked and what the AI provider charged for them. A cost with a + is at least that much: some model calls had no listed price."
        action={
          <span className="inline-flex items-center gap-2 text-xs text-secondary" aria-live={error ? "polite" : undefined}>
            <span aria-hidden="true" className={cx("h-1.5 w-1.5 rounded-full", error ? "bg-err-dot" : "bg-ok-dot")} />
            {error ? "Not updating" : dataUpdatedAt ? `Updated ${new Date(dataUpdatedAt).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}` : "Live"}
          </span>
        }
      />

      <div>
        <div className="hidden sm:block">
          <FilterChips label="Time window" options={WINDOW_OPTIONS} value={windowFilter} onChange={setWindowFilter} />
        </div>
        <div className="w-full sm:hidden">
          <RichSelect dense ariaLabel="Time window" value={windowFilter} options={WINDOW_OPTIONS} onChange={(v) => setWindowFilter(v as WindowKey)} />
        </div>
      </div>

      {error && (
        <Notice
          tone="err"
          title="Couldn't load usage"
          action={
            <button type="button" className={btn.secondary} onClick={() => void refetch()}>
              Try again
            </button>
          }
        >
          {errorMessage(error)}
        </Notice>
      )}

      {!failed && (
      <dl className={cx(cardCls, "grid grid-cols-2 divide-border overflow-hidden lg:grid-cols-5 lg:divide-x")}>
        <Stat className="max-lg:border-b max-lg:border-r" label="Questions" value={totals.runs.toLocaleString()} hint={totals.byMode.map((m) => `${m.runs} ${m.mode}`).join(" · ")} loading={isLoading} />
        <Stat className="max-lg:border-b" label="Success rate" value={totals.successRate === null ? "—" : `${totals.successRate}%`} hint="Of finished questions" loading={isLoading} />
        <Stat className="max-lg:border-r" label="Model calls" value={totals.attempts.toLocaleString()} hint="Including retries" loading={isLoading} />
        <Stat
          label="Tokens"
          value={compact.format(totals.tokens)}
          title={totals.tokens.toLocaleString()}
          hint={totals.runs > 0 ? `${compact.format(Math.round(totals.tokens / totals.runs))} per question` : "Read and written"}
          loading={isLoading}
        />
        <Stat
          className="max-lg:order-first max-lg:col-span-2 max-lg:border-b"
          label="Cost"
          value={totals.runs === 0 ? "—" : totals.incomplete > 0 ? partialCost(totals.cost, formatTileCost) : formatTileCost(totals.cost)}
          title={totals.runs === 0 ? undefined : formatCost(totals.cost)}
          hint={
            totals.incomplete > 0
              ? `${totals.incomplete} question${totals.incomplete === 1 ? "" : "s"} not fully priced`
              : totals.cost >= 1000
                ? `${formatCost(totals.cost)} in total`
                : "At the models' listed prices"
          }
          loading={isLoading}
        />
      </dl>
      )}

      {failed ? null : !isLoading && !error && data && !hasAnyRuns ? (
        // One message for an empty window, in place of the chart, model and question cards: a wider window if there is
        // one, or a first question if even "All time" is empty.
        <div className={cx(cardCls, "overflow-hidden")}>
          {widerWindow ? (
            <EmptyState
              className="bg-transparent"
              title={`No questions in the last ${windowLabel}`}
              body="Usage shows up here for every question asked in the time window you pick."
              action={
                <button type="button" className={btn.secondary} onClick={() => setWindowFilter(widerWindow.value)}>
                  Show {widerWindow.value === "all" ? "all time" : `the last ${widerWindow.label}`}
                </button>
              }
            />
          ) : (
            <EmptyState
              className="bg-transparent"
              title="No usage recorded yet"
              body="Ask your first question and what it cost shows up here."
              action={
                <Link href="/ask" className={btn.primary}>
                  Go to Ask
                </Link>
              }
            />
          )}
        </div>
      ) : (
        <>
            <section aria-labelledby="usage-chart" className={cx(cardCls, "space-y-4 p-5 sm:p-6")}>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 id="usage-chart" className={sectionTitleCls}>
                    {metricLabel} per {windowFilter === "24h" ? "hour" : "day"}
                  </h2>
                  {businessZone && zoneOffset !== null && (
                    <p className="mt-0.5 text-xs text-secondary">{windowFilter === "24h" ? "Hours" : "Days"} in {zoneName(businessZone).label}, the time zone in Settings</p>
                  )}
                </div>
                <FilterChips
                  label="Chart metric"
                  value={metric}
                  onChange={setMetric}
                  options={[
                    { value: "tokens", label: "Tokens" },
                    { value: "cost", label: "Cost" },
                    { value: "runs", label: "Questions" },
                  ]}
                />
              </div>
              {isLoading ? (
                <Skeleton className="h-56" />
              ) : chartData.length === 0 ? (
                <div className="flex h-56 items-center justify-center rounded-lg bg-panel text-base text-secondary">No questions in this time window.</div>
              ) : (
                <div className="h-56 w-full" role="img" aria-label={`${metricLabel} per ${windowFilter === "24h" ? "hour" : "day"}; the table below lists every run.`}>
                  <UsageBarChart
                    data={chartData}
                    dataKey={metric}
                    seriesLabel={metricLabel}
                    formatAxis={(v) => (metric === "cost" ? formatAxisCost(v) : compact.format(v))}
                    formatValue={(v) => (metric === "cost" ? formatCost(v) : v.toLocaleString())}
                  />
                </div>
              )}
            </section>

          <ModelUsage
            models={data?.models ?? []}
            provider={providerFilter}
            onProvider={setProviderFilter}
            windowLabel={windowLabel}
            loading={isLoading}
          />

          <ToolUsage tools={data?.tools ?? []} loading={isLoading} />

          <section aria-labelledby="usage-runs" className={cx(cardCls, "space-y-4 p-5 sm:p-6")}>
            <div className="flex items-baseline justify-between gap-3">
              <h2 id="usage-runs" className={sectionTitleCls}>
                Questions
              </h2>
              <span className="text-xs text-secondary">
                {matchedCount.toLocaleString()} question{matchedCount === 1 ? "" : "s"}
              </span>
            </div>
            {runFilters}
            {isLoading ? (
              <SkeletonRows rows={5} />
            ) : runs.length === 0 ? (
              <EmptyState
                title={filtersActive ? "No questions match these filters" : "No questions in this time window"}
                action={
                  filtersActive ? (
                    <button type="button" className={btn.secondary} onClick={clearFilters}>
                      Reset filters
                    </button>
                  ) : undefined
                }
              />
            ) : (
              <DataTable label="Questions asked" minWidth="sm:min-w-[560px] xl:min-w-[720px]" stack head={[
                  sortable("When", "when"),
                  "Question",
                  { label: "Mode", className: "hidden xl:table-cell" },
                  "Status",
                  { ...sortable("Model calls", "calls"), className: "hidden xl:table-cell" },
                  sortable("Tokens", "tokens"),
                  sortable("Cost", "cost"),
                ]}>
                    {runs.map((r) => {
                      const status = r.status ?? "queued";
                      const cost = Number(r.total_cost_usd) || 0;
                      const unfinished = status === "running" || status === "queued" || status === "awaiting_input";
                      const costShown =
                        unfinished && cost === 0 ? (
                          <span className="text-secondary" title="Still running">
                            —
                          </span>
                        ) : unfinished || r.incomplete ? (
                          partialCost(cost)
                        ) : (
                          formatCost(cost)
                        );
                      const statusLabel = status === "awaiting_input" ? "Needs input" : sentenceCase(status);
                      const dot = <span aria-hidden="true" className={`h-1.5 w-1.5 shrink-0 rounded-full ${STATUS_DOT[status] ?? "bg-secondary"}`} />;
                      return (
                        <tr key={r.run_id} className="border-t border-border align-top">
                          <td data-stack-hide="" className="whitespace-nowrap px-3.5 py-3 text-secondary" title={r.created_at ? new Date(r.created_at).toLocaleString() : undefined}>
                            {relativeTime(r.created_at)}
                          </td>
                          <td data-stack-lead="" className="max-w-[320px] px-3.5 py-3">
                            <div className="flex items-start justify-between gap-4">
                              {/* The touch area is an invisible edge, so the row keeps the text's own height. */}
                              {status === "deleted" ? (
                                <span className="min-w-0 text-secondary">Deleted question</span>
                              ) : (
                                <Link href={`/ask?run=${encodeURIComponent(r.run_id)}`} className="group relative block min-w-0 before:absolute before:inset-x-0 before:-inset-y-[13px] before:content-['']" title={r.question ?? undefined}>
                                  <span className="text-ink underline decoration-border underline-offset-4 group-hover:decoration-ink">{shortQuestion(r.question)}</span>
                                </Link>
                              )}
                              <span className="table-stack-only shrink-0 pr-2 tabular-nums text-ink">{costShown}</span>
                            </div>
                            {r.error && <span className="mt-0.5 line-clamp-1 block text-xs text-err">Failed: see the run for details</span>}
                            <span className="table-stack-only mt-1.5 text-xs text-secondary">
                              {relativeTime(r.created_at)} · {r.mode === "deep" ? "Deep" : "Quick"} ·{" "}
                              <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                                {dot}
                                {statusLabel}
                              </span>{" "}
                              · {r.total_tokens.toLocaleString()} tokens
                            </span>
                          </td>
                          <td data-stack-hide="" className="hidden px-3.5 py-3 text-body xl:table-cell">{r.mode === "deep" ? "Deep" : "Quick"}</td>
                          <td data-stack-hide="" className="whitespace-nowrap px-3.5 py-3">
                            <span className="flex items-center gap-1.5 text-body">
                              {dot}
                              {statusLabel}
                            </span>
                          </td>
                          <td data-stack-hide="" className="hidden px-3.5 py-3 text-right tabular-nums xl:table-cell">{r.used_attempts}</td>
                          <td data-stack-hide="" className="px-3.5 py-3 text-right tabular-nums">{r.total_tokens.toLocaleString()}</td>
                          <td data-stack-hide="" className="px-3.5 py-3 text-right tabular-nums">{costShown}</td>
                        </tr>
                      );
                    })}
                  </DataTable>
            )}
            {matchedCount > runs.length && (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-xs text-secondary">
                  Showing {runs.length.toLocaleString()} of {matchedCount.toLocaleString()} questions
                  {rowLimit >= RUN_TABLE_MAX ? ". Narrow the filters or time window to see the rest." : "."}
                </p>
                {rowLimit < RUN_TABLE_MAX && (
                  <button
                    type="button"
                    className={btn.secondary}
                    onClick={() => setRowLimit((n) => Math.min(n + RUN_TABLE_ROWS, RUN_TABLE_MAX))}
                  >
                    Show {Math.min(RUN_TABLE_ROWS, matchedCount - runs.length)} more
                  </button>
                )}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
