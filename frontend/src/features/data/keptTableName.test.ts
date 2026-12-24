import { describe, expect, it } from "vitest";
import { keptTableName } from "./ConnectSource";

describe("keptTableName", () => {
  it("keeps a single table's own name", () => {
    expect(keptTableName(["orders"])).toBe("orders");
  });
  it("keeps the name the sheets of a workbook were imported under", () => {
    expect(keptTableName(["budget__q1", "budget__q2_plan", "budget__summary"])).toBe("budget");
    expect(keptTableName(["sales__2025_north", "sales__2025_south"])).toBe("sales");
  });
  it("gives no name when the tables share none", () => {
    expect(keptTableName(["orders", "customers"])).toBeNull();
    expect(keptTableName([])).toBeNull();
  });
});
