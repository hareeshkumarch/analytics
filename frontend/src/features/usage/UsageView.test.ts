import { describe, expect, it } from "vitest";
import { windowStart } from "./UsageView";

describe("windowStart", () => {
  const now = new Date("2026-12-16T15:42:00Z");

  it("starts a 7-day window at midnight six days back, so the chart shows seven whole days", () => {
    expect(windowStart("7d", now, 0)?.toISOString()).toBe("2026-12-10T00:00:00.000Z");
  });

  it("uses midnight in the business time zone", () => {
    expect(windowStart("7d", now, 330)?.toISOString()).toBe("2026-12-09T18:30:00.000Z");
  });

  it("starts the 24-hour window at the top of the hour 23 hours back", () => {
    expect(windowStart("24h", now, 0)?.toISOString()).toBe("2026-12-15T16:00:00.000Z");
  });

  it("has no start for all time", () => {
    expect(windowStart("all", now, 0)).toBeNull();
  });
});
