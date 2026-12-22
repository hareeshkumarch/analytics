import { describe, expect, it } from "vitest";
import { columnCurrency, columnTitle, dateUnit, fillMissingDays, niceTicks, parseIsoDate, periodUnit, sparklineDomain, tickDomain } from "./chart";

describe("niceTicks", () => {
  it("steps in round numbers from zero", () => {
    expect(niceTicks([1000, 2000, 3000, 500, 2500])).toEqual([0, 1000, 2000, 3000]);
    expect(niceTicks([25, 35, 40, 0])).toEqual([0, 10, 20, 30, 40]);
    expect(niceTicks([191_700, 48_200])).toEqual([0, 50_000, 100_000, 150_000, 200_000]);
    expect(niceTicks([0.094, 0.412])).toEqual([0, 0.2, 0.4, 0.6]);
  });

  it("covers negative values and an all-zero series", () => {
    expect(niceTicks([6500, -3500])).toEqual([-5000, 0, 5000, 10000]);
    expect(niceTicks([0, 0])).toEqual([0, 1]);
  });

  it("leaves room above the tallest mark", () => {
    expect(tickDomain([0, 1000, 2000, 3000], [3000])).toEqual([0, 3180]);
    expect(tickDomain([0, 10, 20, 30, 40], [33])).toEqual([0, 40]);
  });
});

describe("sparklineDomain", () => {
  it("fills the height with a real move and keeps a small one small", () => {
    expect(sparklineDomain([50, 100])).toEqual([50, 100]);
    expect(sparklineDomain([98, 100])).toEqual([86.5, 111.5]);
    expect(sparklineDomain([-100, -98])).toEqual([-111.5, -86.5]);
  });

  it("still has a height when nothing moves", () => {
    expect(sparklineDomain([80, 80])).toEqual([70, 90]);
    expect(sparklineDomain([0, 0])).toEqual([-0.5, 0.5]);
  });
});

describe("dates on a chart axis", () => {
  it("recognises days and months", () => {
    expect(dateUnit(["2026-10-01", "2026-10-02"])).toBe("day");
    expect(dateUnit(["2026-09", "2026-10"])).toBe("month");
    expect(dateUnit(["C001", "2026-10-02"])).toBeNull();
  });

  it("reads an ISO day as a local date", () => {
    const d = parseIsoDate("2026-10-01");
    expect([d.getFullYear(), d.getMonth(), d.getDate()]).toEqual([2026, 9, 1]);
  });

  it("adds the missing days as empty points", () => {
    const points = ["2026-10-01", "2026-10-02", "2026-10-04"].map((label) => ({ label, v: 1 as number | null }));
    expect(fillMissingDays(points, (label) => ({ label, v: null })).map((p) => `${p.label}:${p.v}`)).toEqual([
      "2026-10-01:1",
      "2026-10-02:1",
      "2026-10-03:null",
      "2026-10-04:1",
    ]);
  });

  it("leaves weekly, monthly and quarterly periods as they are", () => {
    const pad = (n: number) => String(n).padStart(2, "0");
    const weeks = Array.from({ length: 12 }, (_, i) => {
      const d = new Date(2026, 0, 5 + 7 * i);
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    });
    const months = ["2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01"];
    const quarters = ["2025-10-01", "2026-01-01", "2026-04-01"];
    for (const labels of [weeks, months, quarters]) {
      const points = labels.map((label) => ({ label, v: 1 as number | null }));
      expect(fillMissingDays(points, (label) => ({ label, v: null }))).toEqual(points);
    }
    expect(periodUnit(months)).toBe("month");
    expect(periodUnit(quarters)).toBe("month");
    expect(periodUnit(weeks)).toBe("day");
    expect(periodUnit(["2026-10-01", "2026-10-02"])).toBe("day");
    expect(dateUnit(months)).toBe("day");
  });
});

describe("columnTitle", () => {
  it("turns a column name into a heading", () => {
    expect(columnTitle("fee_date")).toBe("Fee date");
    expect(columnTitle("amount_inr")).toBe("Amount");
    expect(columnTitle("amount", "INR")).toBe("Amount");
    expect(columnTitle("customer_id")).toBe("Customer ID");
    expect(columnCurrency("amount_inr")).toBe("INR");
    expect(columnCurrency("order_id")).toBeNull();
  });
});
