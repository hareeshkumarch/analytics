import { describe, expect, it } from "vitest";
import { previewExpression } from "./AddMetricForm";

describe("previewExpression", () => {
  it("matches the server's readable form for the shapes users can define", () => {
    expect(
      previewExpression({
        display_name: "Net sales",
        table: "orders",
        func: "sum",
        field_id: "amount",
        filters: [
          { field_id: "status", op: "eq", value: "paid" },
          { field_id: "region", op: "in", value: ["north", "o'hare"] },
          { field_id: "amount", op: "gt", value: 10 },
          { field_id: "refund_id", op: "is_null" },
        ],
      }),
    ).toBe("SUM(amount) WHERE status = 'paid' AND region IN ('north', 'o''hare') AND amount > 10 AND refund_id IS NULL");
    expect(previewExpression({ display_name: "Orders", table: "orders", func: "count", field_id: "*", filters: [] })).toBe("COUNT(*)");
    expect(previewExpression({ display_name: "Customers", table: "orders", func: "count_distinct", field_id: "customer_id", filters: [] })).toBe(
      "COUNT(DISTINCT customer_id)",
    );
  });
});
