import type { CardFigureOut, CardKpiOut, CardKpiTrendOut, CardResultOut, ChartOut, PinOut } from "@/lib/api/types";
import { periodUnit } from "@/lib/chart";
import { isDigit, isLetter, words } from "@/lib/scan";
import { excerptMarkdown } from "@/lib/text";

export function rerunResult(pin: PinOut): CardResultOut | null {
  const result = pin.card?.result;
  return result && (pin.shown_part || result.trigger !== "pin") ? result : null;
}

export function shownHeadline(pin: PinOut): string | null {
  const rerun = rerunResult(pin);
  if (rerun) return rerun.headline?.text ?? null;
  if (pin.shown_part) return null;
  return pin.shown_run?.answer?.figures?.find((figure) => figure.bold)?.text ?? pin.card?.result?.headline?.text ?? null;
}

export function answerText(pin: PinOut): string {
  return pin.shown_part ? "" : excerptMarkdown(pin.shown_run?.answer?.summary_markdown ?? undefined);
}

export function shownCharts(pin: PinOut): ChartOut[] {
  const answered = (pin.shown_run?.answer?.charts ?? []).filter((chart) => !pin.shown_part || chart.evidence_id === pin.shown_part);
  const charts = rerunResult(pin)?.charts ?? answered;
  const compared = pin.card?.result?.kpi?.previous?.evidence_id;
  const told = pin.card?.result?.charts.find((chart) => chart.evidence_id === compared && chart.rows.length === 2);
  return told ? charts.filter((chart) => chart.title !== told.title) : charts;
}

export function isOverTime(chart: ChartOut): boolean {
  return chart.chart_type === "line" || periodUnit(chart.rows.map((row) => String(row[0] ?? ""))) !== null;
}

export function cardKind(pin: PinOut): "figure" | "chart" | "table" | "set" {
  const charts = shownCharts(pin).length;
  const tables = pin.card?.result?.tables.length ?? 0;
  if (charts + tables === 0) return "figure";
  if (charts + tables > 1) return "set";
  return tables ? "table" : "chart";
}

const ACTIVE_RUN = new Set(["queued", "running", "awaiting_input"]);
const LIVE_LOOK_MS = 60_000;

export const isUpdating = (pin: PinOut): boolean => Boolean(pin.latest_run_status && ACTIVE_RUN.has(pin.latest_run_status));

export function nextLook(pins: PinOut[], followed: boolean): number | false {
  if (!followed && pins.some((pin) => pin.card_building || isUpdating(pin))) return 5_000;
  return pins.some((pin) => pin.snapshot?.live) ? LIVE_LOOK_MS : false;
}

export function shownSnapshotId(pin: PinOut): string | null {
  return pin.card?.result?.snapshot_id ?? pin.shown_run?.snapshot_id ?? null;
}

export function evidenceSource(result: CardResultOut): string | null {
  return result.result_id ? `/cards/${encodeURIComponent(result.card_id)}/results/${encodeURIComponent(result.result_id)}` : null;
}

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

export const formatNumber = (value: number): string => new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 }).format(value);

export function figureAffixes(figure: string | null): { prefix: string; suffix: string } {
  if (!figure) return { prefix: "", suffix: "" };
  const start = "−-".includes(figure[0] ?? "x") ? 1 : 0;
  let end = start;
  while (end < figure.length && !isDigit(figure[end]) && !"−-".includes(figure[end])) end += 1;
  return { prefix: figure.slice(start, end), suffix: figure.trim().endsWith("%") ? "%" : "" };
}

export function formatLike(figure: string | null, value: number): string {
  const { prefix, suffix } = figureAffixes(figure);
  return `${value < 0 ? "−" : ""}${prefix}${formatNumber(Math.abs(value))}${suffix}`;
}

export function onlyRestates(sentence: string, figure: string): boolean {
  if (!sentence.includes(figure)) return false;
  const kept = [...sentence.replace(figure, " ")].map((ch) => (isLetter(ch) || isDigit(ch) ? ch : " ")).join("");
  return words(kept).length <= 3;
}

const joined = (parts: string[], separator: string): string => parts.filter(Boolean).join(separator);

export function headlineLabel(headline: CardFigureOut, result: CardResultOut): string {
  return joined([figureLabel(headline), currentPeriod(result)], " · ");
}

export function figureLabel(figure: CardFigureOut): string {
  return joined([figure.label, figure.detail], figure.change ? " " : ", ");
}
