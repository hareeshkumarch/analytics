import { describe, expect, it } from "vitest";
import { describeColumns, type EvidenceRecord } from "./EvidencePanel";

function evidence(rows: unknown[][], currencies?: Record<string, string>, additive = ["revenue"]): EvidenceRecord {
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
    additive_columns: additive,
  };
}

describe("describeColumns", () => {
  it("formats decimal amounts in the metric's currency and totals them", () => {
    const [, revenue] = describeColumns(evidence([["North", 1234567.5], ["South", 10.25]], { revenue: "INR" }));
    const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
    expect(revenue.numeric).toBe(true);
    expect(revenue.summable).toBe(true);
    expect(revenue.format(1234567.5)).toBe(inr.format(1234567.5));
  });

  it("shows fractions as percentages where the query says so", () => {
    const shares = { ...evidence([["North", 0.4251], ["South", null]]), percent_columns: ["revenue"] };
    const [, share] = describeColumns(shares);
    expect(share.format(0.4251)).toBe(new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 }).format(0.4251));
    expect(share.format(null)).toBe("—");
  });

  it("totals only the columns the query says add up", () => {
    const [, average] = describeColumns(evidence([["North", 120], ["South", 80]], { revenue: "INR" }, []));
    expect(average.summable).toBe(false);
    expect(describeColumns({ ...evidence([["North", 1]], { revenue: "INR" }), additive_columns: undefined })[1].summable).toBe(false);
  });

  it("reads amounts saved as text by older runs as numbers", () => {
    const [region, revenue] = describeColumns(evidence([["North", "1234567.50"], ["South", "10.25"]], { revenue: "INR" }));
    expect(region.numeric).toBe(false);
    expect(revenue.numeric).toBe(true);
    expect(revenue.format("1234567.50")).toBe("₹12,34,567.50");
  });

  it("shows ids beyond JavaScript's safe integers exactly", () => {
    const [account, total] = describeColumns({ ...evidence([["9007199254740993", 3], ["12", 7]]), columns: ["account_id", "total"] });
    expect(account.format("9007199254740993")).toBe("9007199254740993");
    expect(total.numeric).toBe(true);
  });

  it("leaves text that only starts with digits alone", () => {
    const [, revenue] = describeColumns(evidence([["North", "12 units"], ["South", "7"]]));
    expect(revenue.numeric).toBe(false);
    expect(revenue.format("12 units")).toBe("12 units");
  });
});
