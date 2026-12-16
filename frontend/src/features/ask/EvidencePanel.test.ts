import { describe, expect, it } from "vitest";
import { describeColumns, type EvidenceRecord } from "./EvidencePanel";

function evidence(rows: unknown[][], currencies?: Record<string, string>): EvidenceRecord {
  return {
    evidence_id: "ev_1",
    operation: "aggregate",
    purpose: "Revenue by region",
    sql: "",
    row_count: rows.length,
    truncated: false,
    snapshot_id: "snap_1",
    query_ir_hash: "q",
    result_hash: "r",
    columns: ["region", "revenue"],
    rows,
    currencies,
  };
}

describe("describeColumns", () => {
  it("formats decimal amounts in the metric's currency and totals them", () => {
    const [, revenue] = describeColumns(evidence([["North", 1234567.5], ["South", 10.25]], { revenue: "INR" }));
    const inr = new Intl.NumberFormat(undefined, { style: "currency", currency: "INR" });
    expect(revenue.numeric).toBe(true);
    expect(revenue.summable).toBe(true);
    expect(revenue.format(1234567.5)).toBe(inr.format(1234567.5));
  });

  it("reads amounts saved as text by older runs as numbers", () => {
    const [region, revenue] = describeColumns(evidence([["North", "1234567.50"], ["South", "10.25"]], { revenue: "INR" }));
    expect(region.numeric).toBe(false);
    expect(revenue.numeric).toBe(true);
    expect(revenue.format("1234567.50")).toBe(new Intl.NumberFormat(undefined, { style: "currency", currency: "INR" }).format(1234567.5));
  });

  it("leaves text that only starts with digits alone", () => {
    const [, revenue] = describeColumns(evidence([["North", "12 units"], ["South", "7"]]));
    expect(revenue.numeric).toBe(false);
    expect(revenue.format("12 units")).toBe("12 units");
  });
});
