"use client";

import React, { useContext, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import type { ChartOut } from "@/lib/api/types";
import { HScroll } from "@/components/HScroll";
import { EvidenceContext } from "@/components/SafeMarkdown";
import { Skeleton, cx, tableHeadCls, textBtnCls } from "@/components/ui";
import { columnTitle, dateFormats, fillMissingDays, periodUnit } from "@/lib/chart";
import { useThemeColor } from "@/lib/theme";
import { moneyLocale } from "@/lib/money";
import type { ChartLook } from "@/components/ChartPlot";

export type AnswerChart = ChartOut;

const ChartPlot = dynamic(() => import("@/components/ChartPlot").then((m) => m.ChartPlot), {
  ssr: false,
  loading: () => <Skeleton className="h-full w-full" />,
});

const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumSignificantDigits: 3 });
const full = new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 });

export interface NumberFormats {
  axis: Intl.NumberFormat;
  value: Intl.NumberFormat;
}

export type DateLabels = ReturnType<typeof dateFormats>;

const percentFormats: NumberFormats = {
  axis: new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 0 }),
  value: new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 }),
};

function numberFormats(currency: string | null | undefined, whole: boolean, percent: boolean): NumberFormats {
  if (percent) return percentFormats;
  if (!currency) return { axis: compact, value: full };
  try {
    return {
      axis: new Intl.NumberFormat(moneyLocale(currency), { style: "currency", currency, notation: "compact", maximumSignificantDigits: 3 }),
      value: new Intl.NumberFormat(moneyLocale(currency), { style: "currency", currency, ...(whole ? { maximumFractionDigits: 0 } : {}) }),
    };
  } catch {
    return { axis: compact, value: full };
  }
}

function ChartCard({
  chart,
  small,
  showTitle,
  renderPin,
  look,
}: {
  chart: AnswerChart;
  small: boolean;
  showTitle: boolean;
  renderPin?: (chart: AnswerChart) => React.ReactNode;
  look?: ChartLook;
}) {
  const openEvidence = useContext(EvidenceContext);
  const [showData, setShowData] = useState(false);
  const whole = chart.rows.every((row) => row.slice(1).every((v) => typeof v !== "number" || Number.isInteger(v)));
  const formats = useMemo(() => numberFormats(chart.currency, whole, chart.percent ?? false), [chart.currency, whole, chart.percent]);
  const palette = [useThemeColor("data-1", "#257DE0"), useThemeColor("data-2", "#C2652A"), useThemeColor("data-3", "#B0407A")];
  const colorFor = (idx: number) => palette[Math.min(idx, palette.length - 1)];
  const keys = chart.y_fields.map((_, i) => `s${i}`);
  const labels = chart.rows.map((row) => String(row[0] ?? ""));
  const unit = periodUnit(labels);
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
    <figure className={small ? "flex min-w-0 flex-1 flex-col" : "rounded-xl border border-border bg-surface p-3.5"}>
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
      <div className={small ? "relative min-h-36 flex-1" : "h-52"} role="img" aria-label={label}>
        <div className={small ? "absolute inset-0" : "h-full"}>
          <ChartPlot chart={chart} data={data} keys={keys} names={names} colors={palette} formats={formats} dates={dates} points={points.length} look={look} />
        </div>
      </div>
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
          {renderPin?.(chart)}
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

export function AnswerCharts({
  charts,
  small = false,
  contextTitle,
  renderPin,
  look,
}: {
  charts?: AnswerChart[] | null;
  small?: boolean;
  contextTitle?: string;
  renderPin?: (chart: AnswerChart) => React.ReactNode;
  look?: ChartLook;
}) {
  if (!charts?.length) return null;
  const several = charts.length > 1;
  const layout = small
    ? cx("flex-1", several ? "grid auto-rows-fr grid-cols-[repeat(auto-fit,minmax(min(100%,18rem),1fr))] gap-x-6 gap-y-5" : "flex flex-col")
    : cx("mt-4", several && "grid gap-3 lg:grid-cols-2");
  return (
    <div className={layout}>
      {charts.map((chart) => (
        <ChartCard key={chart.chart_id} chart={chart} small={small} showTitle={!contextTitle || !sameTitle(chart.title, contextTitle)} renderPin={renderPin} look={look} />
      ))}
    </div>
  );
}
