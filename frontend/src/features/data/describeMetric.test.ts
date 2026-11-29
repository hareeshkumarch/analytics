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

  it("notes a filter without spelling out the condition", () => {
    expect(describeMetric("SUM(amount) WHERE status = 'confirmed'", "payouts")).toBe("Adds up amount in payouts, for matching rows only");
  });

  it("calls anything else a custom calculation", () => {
    expect(describeMetric("SUM(amount) - SUM(refund)", "orders")).toBe("A custom calculation on orders");
    expect(describeMetric("SUM(CASE WHEN x THEN 1 END)", "orders")).toBe("A custom calculation on orders");
  });
});
