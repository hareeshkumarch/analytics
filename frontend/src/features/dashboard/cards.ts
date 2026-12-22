import type { CardFigureOut, CardKpiOut, CardKpiTrendOut, CardResultOut, ChartOut, PinOut } from "@/lib/api/types";
import { periodUnit } from "@/lib/chart";
import { headlineFigure } from "@/lib/text";

/** The figures of a card's own re-run, or null while it still shows the answer as it was written. */
export function rerunResult(pin: PinOut): CardResultOut | null {
  const result = pin.card?.result;
  return result && result.trigger !== "pin" ? result : null;
}

export function shownHeadline(pin: PinOut): string | null {
  const rerun = rerunResult(pin);
  if (rerun) return rerun.headline?.text ?? null;
  const markdown = pin.shown_run?.answer?.summary_markdown;
  return markdown ? headlineFigure(markdown) : null;
}

/** The charts on the card, without the pair of bars that its comparison with an earlier period already tells. */
export function shownCharts(pin: PinOut): ChartOut[] {
  const charts = rerunResult(pin)?.charts ?? pin.shown_run?.answer?.charts ?? [];
  const compared = pin.card?.result?.kpi?.previous?.evidence_id;
  const told = pin.card?.result?.charts.find((chart) => chart.evidence_id === compared && chart.rows.length === 2);
  return told ? charts.filter((chart) => chart.title !== told.title) : charts;
}

export function isOverTime(chart: ChartOut): boolean {
  return chart.chart_type === "line" || periodUnit(chart.rows.map((row) => String(row[0] ?? ""))) !== null;
}

/** Charts and tables on the card, which decide how much of the page's width it needs. */
export function shownBlocks(pin: PinOut): number {
  return shownCharts(pin).length + (pin.card?.result?.tables.length ?? 0);
}

export function shownSnapshotId(pin: PinOut): string | null {
  return pin.card?.result?.snapshot_id ?? pin.shown_run?.snapshot_id ?? null;
}

/** Where the queries and rows behind a card's figures are kept. */
export function evidenceSource(result: CardResultOut): string | null {
  return result.result_id ? `/cards/${encodeURIComponent(result.card_id)}/results/${encodeURIComponent(result.result_id)}` : null;
}

/** The dates a card's figures cover: "Nov 2026", or "the 12 months up to today" when they have no end. */
export function currentPeriod(result: CardResultOut): string {
  const period = result.periods.find((p) => p.role === "current");
  return period?.text || period?.label || "";
}

export function comparedPeriods(kpi: CardKpiOut): string {
  const now = kpi.so_far ? `${kpi.period} so far` : kpi.period;
  return kpi.previous ? `${now}${kpi.so_far ? "," : ""} compared with ${kpi.previous.period}` : now;
}

export function trendSpan(trend: CardKpiTrendOut): string {
  return `${trend.points[0].label} – ${trend.points[trend.points.length - 1].label}`;
}

export function trendSummary(kpi: CardKpiOut, trend: CardKpiTrendOut): string {
  const known = trend.points.filter((point) => point.value !== null).sort((a, b) => a.value! - b.value!);
  const [lowest, highest] = [known[0], known[known.length - 1]].map((point) => `${point.text} in ${point.label}`);
  return `${kpi.label} by ${trend.grain}, ${trendSpan(trend)}. Lowest: ${lowest}. Highest: ${highest}.`;
}

const joined = (parts: string[], separator: string): string => parts.filter(Boolean).join(separator);

/** What a figure measures: "Net sales, north · Nov 2026". */
export function headlineLabel(headline: CardFigureOut, result: CardResultOut): string {
  return joined([figureLabel(headline), currentPeriod(result)], " · ");
}

export function figureLabel(figure: CardFigureOut): string {
  return joined([figure.label, figure.detail], figure.change ? " " : ", ");
}
