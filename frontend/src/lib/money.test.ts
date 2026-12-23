import { describe, expect, it } from "vitest";
import { moneyLocale, readAmount } from "./money";

describe("money", () => {
  it("formats rupees with Indian grouping whatever the browser's language", () => {
    expect(new Intl.NumberFormat(moneyLocale("INR"), { style: "currency", currency: "INR" }).format(1234567.5)).toBe("₹12,34,567.50");
    expect(moneyLocale("USD")).toBeUndefined();
  });

  it("reads amounts typed with Indian or Western grouping", () => {
    expect(readAmount("1,00,000")).toBe(100000);
    expect(readAmount(" 1,234.5 ")).toBe(1234.5);
    expect(readAmount("-2 500")).toBe(-2500);
    expect(readAmount("")).toBeNull();
    expect(readAmount("ten")).toBeNull();
  });
});
