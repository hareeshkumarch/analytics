import { describe, expect, it } from "vitest";
import type { CardFigureOut, CardResultOut, PinOut } from "@/lib/api/types";
import { evidenceSource, figureLabel, headlineLabel, rerunResult, shownBlocks, shownHeadline, shownSnapshotId } from "./cards";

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

const pin = (cardResult: CardResultOut | null): PinOut => ({
  pin_id: "pin_1",
  title: "Net sales",
  question_text: "Net sales last month?",
  run_id: "run_1",
  version: 1,
  created_at: "2026-11-02T06:00:00Z",
  shown_run: { run_id: "run_1", workspace_id: "default", status: "completed", snapshot_id: "snap_1", answer: { summary_markdown: "Net sales were **₹2,400**." } },
  card: { card_id: "card_1", repeatable: true, result: cardResult },
});

describe("what a card shows", () => {
  it("keeps the answer as written until the saved queries run again", () => {
    const asWritten = pin(result({ trigger: "pin", snapshot_id: "snap_1" }));
    expect(rerunResult(asWritten)).toBeNull();
    expect(shownHeadline(asWritten)).toBe("₹2,400");
    expect(shownHeadline(pin(null))).toBe("₹2,400");
    expect(shownSnapshotId(pin(null))).toBe("snap_1");
  });

  it("then shows the re-run's figures and dataset", () => {
    const rerun = pin(result());
    expect(shownHeadline(rerun)).toBe("₹4,800");
    expect(shownSnapshotId(rerun)).toBe("snap_2");
    expect(shownHeadline(pin(result({ headline: null })))).toBeNull();
  });

  it("counts charts and tables", () => {
    const table = { title: "Latest", columns: ["a"], rows: [["x"]], row_count: 1, currencies: {}, evidence_id: "ev_1" };
    expect(shownBlocks(pin(result()))).toBe(0);
    expect(shownBlocks(pin(result({ tables: [table, table] })))).toBe(2);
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
