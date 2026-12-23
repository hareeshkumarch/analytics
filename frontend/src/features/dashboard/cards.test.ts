import { describe, expect, it } from "vitest";
import type { CardFigureOut, CardKpiOut, CardResultOut, ChartOut, PinOut } from "@/lib/api/types";
import {
  answerText,
  cardKind,
  comparedPeriods,
  evidenceSource,
  figureLabel,
  formatLike,
  headlineLabel,
  isOverTime,
  onlyRestates,
  rerunResult,
  shownCharts,
  shownHeadline,
  shownSnapshotId,
  trendSummary,
} from "./cards";

const figure = (changes: Partial<CardFigureOut> = {}): CardFigureOut => ({
  label: "Net sales",
  detail: "",
  text: "₹4,800",
  value: 4800,
  percent: false,
  change: false,
  evidence_id: "ev_0123456789ab",
  ...changes,
});

const result = (changes: Partial<CardResultOut> = {}): CardResultOut => ({
  card_id: "card_1",
  result_id: "cres_1",
  trigger: "manual",
  snapshot_id: "snap_2",
  executed_at: "2026-12-22T06:00:00Z",
  duration_ms: 12,
  result_hash: "h",
  headline: figure(),
  figures: [],
  charts: [],
  tables: [],
  periods: [{ role: "current", label: "last month", text: "Nov 2026", start: "2026-11-01", end: "2026-11-30" }],
  notes: [],
  ...changes,
});

const kpi = (changes: Partial<CardKpiOut> = {}): CardKpiOut => ({
  label: "Net sales",
  text: "₹3,680",
  start: "2026-12-01",
  end: "2026-12-20",
  period: "1–20 Dec 2026",
  so_far: true,
  evidence_id: "ev_now",
  is_change: false,
  polarity: "higher_is_better",
  compare: "previous_period",
  answer_compared: false,
  previous: { text: "₹3,640", start: "2026-11-01", end: "2026-11-20", period: "1–20 Nov 2026", evidence_id: "ev_before" },
  change: { direction: "up", text: "1.1%", difference: "+₹40", tone: "good" },
  note: null,
  summary: "",
  trend: null,
  ...changes,
});

const chart = (changes: Partial<ChartOut> = {}): ChartOut => ({
  chart_id: "chart_1",
  chart_type: "bar",
  title: "Net sales last month",
  x_field: "period",
  y_fields: ["value"],
  rows: [["Previous period", 5580], ["Current period", 5460]],
  evidence_id: "ev_before",
  currency: "INR",
  truncated: false,
  ...changes,
});

const LEAD = { text: "₹2,400", evidence_id: "ev_0123456789ab", row: 0, column: "net_sales", value: "2400", power: 0, bold: true };

const pin = (cardResult: CardResultOut | null): PinOut => ({
  pin_id: "pin_1",
  title: "Net sales",
  question_text: "Net sales last month?",
  run_id: "run_1",
  version: 1,
  created_at: "2026-11-02T06:00:00Z",
  shown_run: { run_id: "run_1", workspace_id: "default", status: "completed", snapshot_id: "snap_1", answer: { summary_markdown: "Net sales were **₹2,400**.", figures: [LEAD] } },
  card: { card_id: "card_1", repeatable: true, result: cardResult },
});

describe("what a card shows", () => {
  it("keeps the answer as written until the saved queries run again", () => {
    const asWritten = pin(result({ trigger: "pin", snapshot_id: "snap_1" }));
    expect(rerunResult(asWritten)).toBeNull();
    expect(shownHeadline(asWritten)).toBe("₹2,400");
    expect(shownHeadline(pin(null))).toBe("₹2,400");
    const unchecked = pin(result({ trigger: "pin", snapshot_id: "snap_1" }));
    unchecked.shown_run!.answer = { summary_markdown: "Net sales were **₹2,400**." };
    expect(shownHeadline(unchecked)).toBe("₹4,800");
    expect(shownSnapshotId(pin(null))).toBe("snap_1");
  });

  it("then shows the re-run's figures and dataset", () => {
    const rerun = pin(result());
    expect(shownHeadline(rerun)).toBe("₹4,800");
    expect(shownSnapshotId(rerun)).toBe("snap_2");
    expect(shownHeadline(pin(result({ headline: null })))).toBeNull();
  });

  it("tells what the card mostly holds", () => {
    const table = { title: "Latest", columns: ["a"], rows: [["x"]], row_count: 1, currencies: {}, evidence_id: "ev_1" };
    expect(cardKind(pin(result()))).toBe("figure");
    expect(cardKind(pin(result({ charts: [chart()] })))).toBe("chart");
    expect(cardKind(pin(result({ tables: [table] })))).toBe("table");
    expect(cardKind(pin(result({ charts: [chart()], tables: [table] })))).toBe("set");
  });
});

describe("one chart of an answer", () => {
  const regions = chart({ title: "By region", x_field: "region", rows: [["North", 1], ["South", 2], ["East", 3]], evidence_id: "ev_regions" });
  const months = chart({ title: "By month", evidence_id: "ev_months" });
  const part = (cardResult: CardResultOut | null): PinOut => {
    const card = { ...pin(cardResult), part: "ev_regions", shown_part: "ev_regions" };
    card.shown_run!.answer = { summary_markdown: "Net sales were **₹2,400**.", figures: [LEAD], charts: [months, regions] };
    return card;
  };

  it("shows that chart alone, without the answer's text or headline", () => {
    const written = part(null);
    expect(shownCharts(written).map((c) => c.title)).toEqual(["By region"]);
    expect(shownHeadline(written)).toBeNull();
    expect(answerText(written)).toBe("");
    expect(answerText(pin(null))).toBe("Net sales were ₹2,400.");
  });

  it("shows its own query's result from the start", () => {
    const own = part(result({ trigger: "pin", headline: null, charts: [regions] }));
    expect(rerunResult(own)?.charts).toEqual([regions]);
    expect(cardKind(own)).toBe("chart");
  });

  it("shows the whole answer when a newer one no longer has that chart", () => {
    const whole = { ...part(null), shown_part: null };
    expect(shownCharts(whole)).toHaveLength(2);
    expect(shownHeadline(whole)).toBe("₹2,400");
  });
});

describe("figures in words", () => {
  it("writes a threshold like the figure it is compared with", () => {
    expect(formatLike("₹2,600", 2000)).toBe("₹2,000");
    expect(formatLike("−$40", -12.5)).toBe("−$12.5");
    expect(formatLike("12%", 10)).toBe("10%");
    expect(formatLike(null, 1500)).toBe("1,500");
  });

  it("spots a sentence that only repeats the figure", () => {
    expect(onlyRestates("Payouts total ₹2,600.", "₹2,600")).toBe(true);
    expect(onlyRestates("Payouts total ₹2,600, a third more than in October.", "₹2,600")).toBe(false);
    expect(onlyRestates("Nothing to see.", "₹2,600")).toBe(false);
  });
});

describe("a comparison with an earlier period", () => {
  it("names both ranges", () => {
    expect(comparedPeriods(kpi())).toBe("1–20 Dec 2026 so far, compared with 1–20 Nov 2026");
    expect(comparedPeriods(kpi({ period: "Nov 2026", so_far: false }))).toBe("Nov 2026 compared with 1–20 Nov 2026");
    expect(comparedPeriods(kpi({ previous: null }))).toBe("1–20 Dec 2026 so far");
  });

  it("takes the place of the bars that show the same two figures", () => {
    const regions = chart({ title: "By region", x_field: "region", rows: [["North", 1], ["South", 2]], evidence_id: "ev_regions" });
    const compared = result({ kpi: kpi(), charts: [chart(), regions] });
    expect(shownCharts(pin(compared)).map((c) => c.title)).toEqual(["By region"]);
    expect(shownCharts(pin(result({ charts: [chart(), regions] })))).toHaveLength(2);
    const written = pin({ ...compared, trigger: "pin" });
    written.shown_run!.answer = { charts: [chart({ evidence_id: "ev_of_the_run" })] };
    expect(shownCharts(written)).toEqual([]);
    expect(cardKind(written)).toBe("figure");
  });

  it("knows a chart over time from one over groups", () => {
    expect(isOverTime(chart({ rows: [["2026-10-01", 1], ["2026-11-01", 2]] }))).toBe(true);
    expect(isOverTime(chart({ chart_type: "line", rows: [["Q1", 1]] }))).toBe(true);
    expect(isOverTime(chart())).toBe(false);
  });

  it("puts the trend in words", () => {
    const point = (label: string, value: number | null) => ({ start: "", label, value, text: value === null ? null : `₹${value}`, current: false, partial: false });
    const points = [point("Sep 2026", 40), point("Oct 2026", null), point("Nov 2026", 90), point("Dec 2026", 10)];
    expect(trendSummary(kpi(), { grain: "month", points, evidence_id: "ev_trend" })).toBe(
      "Net sales by month, Sep 2026 – Dec 2026. Lowest: ₹10 in Dec 2026. Highest: ₹90 in Nov 2026.",
    );
  });
});

describe("figure labels", () => {
  it("says what is measured and over which dates", () => {
    expect(headlineLabel(figure(), result())).toBe("Net sales · Nov 2026");
    expect(headlineLabel(figure({ detail: "North" }), result())).toBe("Net sales, North · Nov 2026");
    expect(headlineLabel(figure(), result({ periods: [] }))).toBe("Net sales");
    const upToToday = { role: "current" as const, label: "the last 12 months", text: "", start: null, end: null };
    expect(headlineLabel(figure(), result({ periods: [upToToday] }))).toBe("Net sales · the last 12 months");
  });

  it("reads a change as a phrase", () => {
    expect(figureLabel(figure({ label: "Change", detail: "vs the month before", change: true }))).toBe("Change vs the month before");
  });
});

describe("evidenceSource", () => {
  it("points at the stored result, and at nothing for a look that isn't kept", () => {
    expect(evidenceSource(result())).toBe("/cards/card_1/results/cres_1");
    expect(evidenceSource(result({ result_id: null }))).toBeNull();
  });
});
