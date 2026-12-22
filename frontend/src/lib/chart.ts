/** Round axis steps (1, 2 or 5 × 10ⁿ) covering zero and every value, about `count` steps from bottom to top. */
export function niceTicks(values: number[], count = 4): number[] {
  const finite = values.filter((v) => Number.isFinite(v));
  const lo = Math.min(0, ...finite);
  const hi = Math.max(0, ...finite);
  if (hi === lo) return [0, 1];
  const raw = (hi - lo) / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 5, 10].find((m) => m * magnitude >= raw) ?? 10) * magnitude;
  const first = Math.floor(lo / step);
  const last = Math.ceil(hi / step);
  return Array.from({ length: last - first + 1 }, (_, i) => Number(((first + i) * step).toPrecision(12)));
}

/** The y-axis range for `niceTicks`: the ticks' own span, with a little room above the tallest mark. */
export function tickDomain(ticks: number[], values: number[]): [number, number] {
  const hi = Math.max(0, ...values.filter((v) => Number.isFinite(v)));
  return [ticks[0], Math.max(ticks[ticks.length - 1], hi * 1.06)];
}

/** The range a trend line without an axis is drawn in: a move of a few percent stays a small move, never a cliff. */
export function sparklineDomain(values: number[]): [number, number] {
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const spread = Math.max(hi - lo, 0.25 * Math.max(Math.abs(lo), Math.abs(hi))) || 1;
  const spare = (spread - (hi - lo)) / 2;
  return [lo - spare, hi + spare];
}

const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;
const ISO_MONTH = /^(\d{4})-(\d{2})$/;

export type DateUnit = "day" | "month";

/** "day" when every label is an ISO date such as 2026-10-01, "month" for 2026-10, otherwise null. */
export function dateUnit(labels: string[]): DateUnit | null {
  if (labels.length === 0) return null;
  if (labels.every((l) => ISO_DAY.test(l))) return "day";
  if (labels.every((l) => ISO_MONTH.test(l))) return "month";
  return null;
}

/** An ISO day or month as a local date, so "2026-10-01" never shifts to 30 September west of UTC. */
export function parseIsoDate(label: string): Date {
  const day = ISO_DAY.exec(label);
  if (day) return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]));
  const month = ISO_MONTH.exec(label);
  return month ? new Date(Number(month[1]), Number(month[2]) - 1, 1) : new Date(NaN);
}

const sameYear = (labels: string[]) => new Set(labels.map((l) => l.slice(0, 4))).size === 1;

/**
 * Labels for ISO dates: short axis ticks ("1 Oct", "Oct" or "Oct 2026"), table cells ("1 Oct 2026") and tooltips
 * ("Wed, 1 Oct 2026").
 */
export function dateFormats(unit: DateUnit, labels: string[]) {
  const tick = new Intl.DateTimeFormat(undefined, unit === "day" ? { day: "numeric", month: "short" } : sameYear(labels) ? { month: "short" } : { month: "short", year: "numeric" });
  const medium = new Intl.DateTimeFormat(undefined, unit === "day" ? { day: "numeric", month: "short", year: "numeric" } : { month: "short", year: "numeric" });
  const full = new Intl.DateTimeFormat(undefined, unit === "day" ? { weekday: "short", day: "numeric", month: "short", year: "numeric" } : { month: "long", year: "numeric" });
  return {
    tick: (label: string) => tick.format(parseIsoDate(label)),
    medium: (label: string) => medium.format(parseIsoDate(label)),
    full: (label: string) => full.format(parseIsoDate(label)),
  };
}

const MAX_FILLED_DAYS = 120;
const DAY_MS = 86_400_000;

function dayGaps(labels: string[]): number[] {
  const times = [...new Set(labels)].sort().map((label) => parseIsoDate(label).getTime());
  return times.slice(1).map((time, i) => Math.round((time - times[i]) / DAY_MS));
}

export function periodUnit(labels: string[]): DateUnit | null {
  const unit = dateUnit(labels);
  if (unit !== "day" || labels.length < 2 || !labels.every((label) => label.endsWith("-01"))) return unit;
  return dayGaps(labels).every((gap) => gap >= 28) ? "month" : unit;
}

/**
 * Daily points with every missing day in between added as an empty point, so a gap shows as a gap instead of the
 * neighbours closing up. Left as they are when the span is long, the labels aren't days, or no two points are a day
 * apart (weekly, monthly or quarterly periods, which arrive labelled by their first day).
 */
export function fillMissingDays<T extends { label: string }>(points: T[], empty: (label: string) => T): T[] {
  if (points.length < 2 || dateUnit(points.map((p) => p.label)) !== "day") return points;
  if (!dayGaps(points.map((p) => p.label)).includes(1)) return points;
  const byLabel = new Map(points.map((p) => [p.label, p]));
  const sorted = [...byLabel.keys()].sort();
  const start = parseIsoDate(sorted[0]);
  const end = parseIsoDate(sorted[sorted.length - 1]);
  const days = Math.round((end.getTime() - start.getTime()) / 86_400_000) + 1;
  if (days > MAX_FILLED_DAYS || days <= points.length) return points;
  const pad = (n: number) => String(n).padStart(2, "0");
  return Array.from({ length: days }, (_, i) => {
    const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
    const label = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    return byLabel.get(label) ?? empty(label);
  });
}

const CURRENCIES = new Set(["inr", "usd", "eur", "gbp", "jpy", "cny", "aud", "cad", "sgd", "aed", "chf", "hkd", "nzd", "sek", "zar", "brl", "mxn"]);

/** The currency a column is named in, such as INR for "amount_inr", or null. */
export function columnCurrency(field: string): string | null {
  const last = field.split(/[_\s]+/).pop()?.toLowerCase() ?? "";
  return CURRENCIES.has(last) ? last.toUpperCase() : null;
}

/**
 * A column name as a heading: "fee_date" → "Fee date", "customer_id" → "Customer ID". A trailing currency code is
 * dropped ("amount_inr" → "Amount"), since the values carry their currency sign.
 */
export function columnTitle(field: string, currency: string | null = columnCurrency(field)): string {
  const words = field.split(/[_\s]+/).filter(Boolean);
  if (words.length > 1 && currency && words[words.length - 1].toLowerCase() === currency.toLowerCase()) words.pop();
  return words
    .map((word, i) => (word.toLowerCase() === "id" ? "ID" : i === 0 ? word.charAt(0).toUpperCase() + word.slice(1) : word))
    .join(" ");
}
