import { describe, expect, it } from "vitest";
import { warmZoneNames, zoneName, zoneOffsetMinutes } from "./workspaceSettings";

describe("time zones", () => {
  it("reads a zone's offset from UTC in minutes", () => {
    expect(zoneOffsetMinutes("Asia/Kolkata")).toBe(330);
    expect(zoneOffsetMinutes("UTC")).toBe(0);
    expect(zoneOffsetMinutes("America/St_Johns", new Date("2026-01-15T12:00:00Z"))).toBe(-210);
    expect(zoneOffsetMinutes("Not/A_Zone")).toBeNull();
  });

  it("names a zone by its place and offset, not its identifier", () => {
    expect(zoneName("Asia/Kolkata").label).toBe("Kolkata (GMT+5:30)");
    expect(zoneName("America/Argentina/Buenos_Aires").label).toBe("Buenos Aires (GMT−3)");
    expect(zoneName("UTC").label).toBe("UTC");
  });

  it("names zones in the background and stops when cancelled", async () => {
    await new Promise<void>((resolve) => warmZoneNames(["UTC", "Asia/Kolkata", "Europe/Kyiv"], resolve));
    let finished = false;
    warmZoneNames(["Asia/Tokyo"], () => (finished = true))();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(finished).toBe(false);
  });
});
