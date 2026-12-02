import { describe, expect, it } from "vitest";
import { describeMetric } from "./describeMetric";

describe("describeMetric", () => {
  it("says what the usual metric shapes count, in words", () => {
    expect(describeMetric("SUM(amount_inr)", "fees")).toBe("Adds up amount_inr in fees");
    expect(describeMetric("COUNT(DISTINCT fee_id)", "fees")).toBe("Counts each different fee_id in fees");
    expect(describeMetric("COUNT(*)", "orders")).toBe("Counts the rows in orders");
    expect(describeMetric("count(order_id)", "orders")).toBe("Counts the rows in orders where order_id is filled in");
    expect(describeMetric("AVG(total)", "orders")).toBe("Averages total in orders");
    expect(describeMetric("MAX(total)", "orders")).toBe("Finds the largest total in orders");
  });

  it("says which rows a filtered metric counts", () => {
    expect(describeMetric("SUM(amount) WHERE status = 'confirmed'", "payouts")).toBe("Adds up amount in payouts, where status is confirmed");
    expect(describeMetric("SUM(amount) WHERE status != 'failed' AND amount >= 100", "orders")).toBe(
      "Adds up amount in orders, where status is not failed and amount is at least 100",
    );
    expect(describeMetric("COUNT(*) WHERE total > 5 AND total < 10 AND total <= 9", "orders")).toBe(
      "Counts the rows in orders, where total is more than 5 and total is less than 10 and total is at most 9",
    );
    expect(describeMetric("COUNT(*) WHERE region IN ('north', 'south', 'east')", "orders")).toBe(
      "Counts the rows in orders, where region is north, south or east",
    );
    expect(describeMetric("COUNT(*) WHERE region IN ('north')", "orders")).toBe("Counts the rows in orders, where region is north");
    expect(describeMetric("COUNT(*) WHERE notes IS NULL AND paid_at IS NOT NULL", "orders")).toBe(
      "Counts the rows in orders, where notes is empty and paid_at is filled in",
    );
    expect(describeMetric("COUNT(*) WHERE is_refund = TRUE", "orders")).toBe("Counts the rows in orders, where is_refund is true");
  });

  it("keeps quoted values whole, even when they hold AND, commas or quotes", () => {
    expect(describeMetric("SUM(amount) WHERE segment = 'Food AND Drink'", "orders")).toBe("Adds up amount in orders, where segment is Food AND Drink");
    expect(describeMetric("COUNT(*) WHERE city IN ('Paris, TX', 'O''Fallon')", "orders")).toBe(
      "Counts the rows in orders, where city is Paris, TX or O'Fallon",
    );
  });

  it("joins a filter onto a count of filled-in values", () => {
    expect(describeMetric("COUNT(order_id) WHERE status = 'paid'", "orders")).toBe(
      "Counts the rows in orders where order_id is filled in and status is paid",
    );
  });

  it("falls back to a general note when a condition isn't in a known shape", () => {
    expect(describeMetric("SUM(amount) WHERE LOWER(status) = 'paid'", "orders")).toBe("Adds up amount in orders, for matching rows only");
    expect(describeMetric("SUM(amount) WHERE status = 'paid' - SUM(refunds.amount)", "orders")).toBe("Adds up amount in orders, for matching rows only");
    expect(describeMetric("COUNT(*) WHERE amount > price", "orders")).toBe("Counts the rows in orders, for matching rows only");
  });

  it("calls anything else a custom calculation", () => {
    expect(describeMetric("SUM(amount) - SUM(refund)", "orders")).toBe("A custom calculation on orders");
    expect(describeMetric("SUM(CASE WHEN x THEN 1 END)", "orders")).toBe("A custom calculation on orders");
  });
});
