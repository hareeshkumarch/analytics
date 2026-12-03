import { describe, expect, it } from "vitest";
import { columnWords, describeMetric, needsFormula } from "./describeMetric";

describe("describeMetric", () => {
  it("says what the usual metric shapes count, in words", () => {
    expect(describeMetric("SUM(amount_inr)", "fees")).toBe("Adds up amount (INR) in fees");
    expect(describeMetric("COUNT(DISTINCT fee_id)", "fees")).toBe("Counts each different fee ID in fees");
    expect(describeMetric("COUNT(*)", "orders")).toBe("Counts the rows in orders");
    expect(describeMetric("count(order_id)", "orders")).toBe("Counts the rows in orders where order ID is filled in");
    expect(describeMetric("AVG(total)", "orders")).toBe("Averages total in orders");
    expect(describeMetric("MAX(total)", "orders")).toBe("Finds the largest total in orders");
  });

  it("says which rows a filtered metric counts, with values marked as values", () => {
    expect(describeMetric("SUM(amount) WHERE status = 'confirmed'", "payouts")).toBe("Adds up amount in payouts, where status is “confirmed”");
    expect(describeMetric("SUM(amount) WHERE status != 'failed' AND amount >= 100", "orders")).toBe(
      "Adds up amount in orders, where status is not “failed” and amount is at least 100",
    );
    expect(describeMetric("COUNT(*) WHERE total > 5 AND total < 10 AND total <= 9", "orders")).toBe(
      "Counts the rows in orders, where total is more than 5 and total is less than 10 and total is at most 9",
    );
    expect(describeMetric("COUNT(*) WHERE region IN ('north', 'south', 'east')", "orders")).toBe(
      "Counts the rows in orders, where region is “north”, “south” or “east”",
    );
    expect(describeMetric("COUNT(*) WHERE country = 'IN'", "customers")).toBe("Counts the rows in customers, where country is “IN”");
    expect(describeMetric("COUNT(*) WHERE notes IS NULL AND paid_at IS NOT NULL", "orders")).toBe(
      "Counts the rows in orders, where notes is empty and paid at is filled in",
    );
    expect(describeMetric("COUNT(*) WHERE is_refund = TRUE", "orders")).toBe("Counts the rows in orders, where is refund is true");
  });

  it("reads dates as dates, an empty value as empty, and and in any case", () => {
    const day = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric" }).format(new Date(2026, 9, 1));
    expect(describeMetric("SUM(amount) WHERE order_date >= '2026-10-01'", "orders")).toBe(
      `Adds up amount in orders, where order date is on or after ${day}`,
    );
    expect(describeMetric("COUNT(*) WHERE status = ''", "orders")).toBe("Counts the rows in orders, where status is empty");
    expect(describeMetric("SUM(amount) WHERE status = 'paid' and currency = 'INR'", "orders")).toBe(
      "Adds up amount in orders, where status is “paid” and currency is “INR”",
    );
  });

  it("keeps quoted values whole, even when they hold AND, commas or quotes", () => {
    expect(describeMetric("SUM(amount) WHERE segment = 'Food AND Drink'", "orders")).toBe("Adds up amount in orders, where segment is “Food AND Drink”");
    expect(describeMetric("COUNT(*) WHERE city IN ('Paris, TX', 'O''Fallon')", "orders")).toBe(
      "Counts the rows in orders, where city is “Paris, TX” or “O'Fallon”",
    );
  });

  it("joins a filter onto a count of filled-in values", () => {
    expect(describeMetric("COUNT(order_id) WHERE status = 'paid'", "orders")).toBe(
      "Counts the rows in orders where order ID is filled in and status is “paid”",
    );
  });

  it("says when its formula decides the rows, and asks for the formula to be shown", () => {
    for (const formula of [
      "SUM(amount) WHERE LOWER(status) = 'paid'",
      "SUM(amount) WHERE status = 'paid' - SUM(refunds.amount)",
      "SUM(amount) WHERE status = 'paid' OR status = 'settled'",
    ]) {
      expect(describeMetric(formula, "orders")).toBe("Adds up amount in orders, for the rows its formula picks");
      expect(needsFormula(formula)).toBe(true);
    }
    expect(describeMetric("COUNT(*) WHERE amount > price", "orders")).toBe("Counts the rows in orders, for the rows its formula picks");
    expect(needsFormula("SUM(amount) WHERE status = 'paid'")).toBe(false);
  });

  it("calls anything else a custom calculation, whose formula is shown", () => {
    expect(describeMetric("SUM(amount) - SUM(refund)", "orders")).toBe("A custom calculation on orders");
    expect(describeMetric("SUM(CASE WHEN x THEN 1 END)", "orders")).toBe("A custom calculation on orders");
    expect(needsFormula("SUM(amount) - SUM(refund)")).toBe(true);
  });

  it("turns a column name into words", () => {
    expect(columnWords("amount_usd")).toBe("amount (USD)");
    expect(columnWords("refunds.amount")).toBe("amount");
    expect(columnWords("customer_id")).toBe("customer ID");
  });
});
