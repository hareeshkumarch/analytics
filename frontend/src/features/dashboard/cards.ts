import type { CardFigureOut, CardResultOut, ChartOut, PinOut } from "@/lib/api/types";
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

export function shownCharts(pin: PinOut): ChartOut[] {
  return rerunResult(pin)?.charts ?? pin.shown_run?.answer?.charts ?? [];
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

const joined = (parts: string[], separator: string): string => parts.filter(Boolean).join(separator);

/** What a figure measures: "Net sales, north · Nov 2026". */
export function headlineLabel(headline: CardFigureOut, result: CardResultOut): string {
  return joined([figureLabel(headline), currentPeriod(result)], " · ");
}

export function figureLabel(figure: CardFigureOut): string {
  return joined([figure.label, figure.detail], figure.change ? " " : ", ");
}
