"use client";

import React, { useContext, useMemo, useState } from "react";
import type { ChartOut } from "@/lib/api/types";
import { HScroll } from "@/components/HScroll";
import { EvidenceContext } from "@/components/SafeMarkdown";
import { Skeleton, tableHeadCls, textBtnCls } from "@/components/ui";
import { columnTitle, dateFormats, dateUnit, fillMissingDays } from "@/lib/chart";
import { lazyModule } from "@/lib/lazyModule";
import { useThemeColor } from "@/lib/theme";

export type AnswerChart = ChartOut;

const chartPlot = lazyModule(() => import("@/components/ChartPlot"));

/** Starts downloading the chart code now, for a page whose charts would otherwise wait for its data first. */
export function preloadCharts() {
  void chartPlot.preload();
}

const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumSignificantDigits: 3 });
const full = new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 });

export interface NumberFormats {
  axis: Intl.NumberFormat;
  value: Intl.NumberFormat;
}

export type DateLabels = ReturnType<typeof dateFormats>;

/** Amounts in the answer's currency; when every value is whole, without decimals ("₹40", not "₹40.00"). */
function numberFormats(currency: string | null | undefined, whole: boolean): NumberFormats {
  if (!currency) return { axis: compact, value: full };
  try {
    return {
      axis: new Intl.NumberFormat(undefined, { style: "currency", currency, notation: "compact", maximumSignificantDigits: 3 }),
      value: new Intl.NumberFormat(undefined, { style: "currency", currency, ...(whole ? { maximumFractionDigits: 0 } : {}) }),
    };
  } catch {
    return { axis: compact, value: full };
  }
}

function ChartCard({ chart, small, showTitle }: { chart: AnswerChart; small: boolean; showTitle: boolean }) {
  const ChartPlot = chartPlot.useModule()?.ChartPlot;
  const openEvidence = useContext(EvidenceContext);
  const [showData, setShowData] = useState(false);
  const whole = chart.rows.every((row) => row.slice(1).every((v) => typeof v !== "number" || Number.isInteger(v)));
  const formats = useMemo(() => numberFormats(chart.currency, whole), [chart.currency, whole]);
  const palette = [useThemeColor("data-1", "#257DE0"), useThemeColor("data-2", "#C2652A"), useThemeColor("data-3", "#B0407A")];
  const colorFor = (idx: number) => palette[Math.min(idx, palette.length - 1)];
  const keys = chart.y_fields.map((_, i) => `s${i}`);
  const labels = chart.rows.map((row) => String(row[0] ?? ""));
  const unit = dateUnit(labels);
  const dates = unit ? dateFormats(unit, labels) : null;
  const points = chart.rows.map((row) => {
    const point: Record<string, string | number | null> & { label: string } = { label: String(row[0] ?? "") };
    keys.forEach((key, i) => {
      point[key] = typeof row[i + 1] === "number" ? (row[i + 1] as number) : null;
    });
    return point;
  });
  const data = fillMissingDays(points, (day) => ({ label: day, ...Object.fromEntries(keys.map((key) => [key, null])) }));
  const names = Object.fromEntries(keys.map((key, i) => [key, columnTitle(chart.y_fields[i], chart.currency)]));
  const xTitle = columnTitle(chart.x_field, chart.currency);
  const label = `${chart.title}: ${Object.values(names).join(", ").toLowerCase()} by ${xTitle.toLowerCase()}, ${chart.rows.length} points.`;
  const tableId = `${chart.chart_id}-data`;

  return (
    // On the Dashboard the card is the frame, so the chart doesn't draw a second one.
    <figure className={small ? undefined : "rounded-xl border border-border bg-surface p-3.5"}>
      {(showTitle || keys.length > 1) && (
        <figcaption className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          {showTitle && <span className="text-sm font-medium text-ink">{chart.title}</span>}
          {keys.length > 1 && (
            <span className="flex flex-wrap gap-3 text-xs text-secondary">
              {keys.map((key, i) => (
                <span key={key} className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full" style={{ background: colorFor(i) }} />
                  {names[key]}
                </span>
              ))}
            </span>
          )}
        </figcaption>
      )}
      <div className={small ? "h-36 w-full" : "h-52 w-full"} role="img" aria-label={label}>
        {ChartPlot ? (
          <ChartPlot chart={chart} data={data} keys={keys} names={names} colors={palette} formats={formats} dates={dates} points={points.length} />
        ) : (
          <Skeleton className="h-full w-full" />
        )}
      </div>
      {/* One footer row: the data behind the chart, and the query it came from. */}
      {(!small || openEvidence || chart.truncated) && (
        <p className="mt-2 flex flex-wrap items-center gap-x-3 text-xs text-secondary">
          {!small && (
            <button type="button" aria-expanded={showData} aria-controls={tableId} onClick={() => setShowData((v) => !v)} className={textBtnCls}>
              {showData ? "Hide data" : "Show data"}
            </button>
          )}
          {openEvidence && (
            <button type="button" onClick={() => openEvidence(chart.evidence_id)} className={textBtnCls}>
              View source query
            </button>
          )}
          {chart.truncated && <span>Partial data: only the first rows are shown</span>}
        </p>
      )}
      {!small && showData && (
        <div id={tableId} className="mt-1.5 max-h-56 overflow-auto rounded-lg border border-border text-xs">
          <HScroll bar label={`${chart.title} data`}>
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className={tableHeadCls}>
                  {[xTitle, ...Object.values(names)].map((h, i) => (
                    <th key={h} scope="col" className={`whitespace-nowrap px-3 py-2 font-medium ${i > 0 ? "text-right" : ""}`}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {chart.rows.map((row, r) => (
                  <tr key={r} className="border-t border-border">
                    {row.map((cell, c) => (
                      <td key={c} className={`whitespace-nowrap px-3 py-1.5 tabular-nums text-body ${c > 0 ? "text-right" : ""}`}>
                        {c === 0 && dates
                          ? dates.medium(String(cell))
                          : typeof cell === "number"
                            ? (c > 0 ? formats.value : full).format(cell)
                            : cell ?? "—"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </HScroll>
        </div>
      )}
    </figure>
  );
}

const sameTitle = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

export function AnswerCharts({ charts, small = false, contextTitle }: { charts?: AnswerChart[] | null; small?: boolean; contextTitle?: string }) {
  if (!charts?.length) return null;
  const shown = small ? charts.slice(0, 1) : charts;
  return (
    <div className={small ? undefined : shown.length > 1 ? "mt-4 grid gap-3 lg:grid-cols-2" : "mt-4"}>
      {shown.map((chart) => (
        <ChartCard key={chart.chart_id} chart={chart} small={small} showTitle={!contextTitle || !sameTitle(chart.title, contextTitle)} />
      ))}
    </div>
  );
}
