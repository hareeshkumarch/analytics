/**
 * The landing page's example answers. Each figure is the checked answer, and each row a real row, from the example
 * data the app's "Use sample data" button loads (fixtures/inr_acceptance), so someone who loads it and asks the same
 * question gets the same figure. Never put a figure or a row here that the data doesn't give.
 */
export interface SourceRow {
  id: string;
  detail: string;
  amount: string;
  /** The working line this row adds to; a row with none is left out, and `note` says why. */
  line?: string;
  note?: string;
}

export interface Example {
  id: string;
  label: string;
  question: string;
  figure: string;
  caption: string;
  lines: { id: string; label: string; amount: string }[];
  tables: { name: string; rows: SourceRow[] }[];
  check: string;
}

export const EXAMPLES: Example[] = [
  {
    id: "net_sales",
    label: "Net sales",
    question: "What were net sales in October after refunds?",
    figure: "₹3,000",
    caption: "Net sales in October, after refunds",
    lines: [
      { id: "paid", label: "Paid orders", amount: "₹6,500" },
      { id: "refunds", label: "Refunds", amount: "−₹3,500" },
    ],
    tables: [
      {
        name: "orders",
        rows: [
          { id: "00101", detail: "paid", amount: "₹1,000", line: "paid" },
          { id: "00102", detail: "paid", amount: "₹2,000", line: "paid" },
          { id: "00102", detail: "paid", amount: "₹2,000", note: "Repeated row, counted once" },
          { id: "00103", detail: "paid", amount: "₹3,000", line: "paid" },
          { id: "00104", detail: "paid", amount: "₹500", line: "paid" },
          { id: "00105", detail: "cancelled", amount: "₹1,500", note: "Cancelled, left out" },
        ],
      },
      {
        name: "refunds",
        rows: [
          { id: "REF-001", detail: "customer return", amount: "₹500", line: "refunds" },
          { id: "REF-002", detail: "damaged item", amount: "₹3,000", line: "refunds" },
        ],
      },
    ],
    check: "Matches its 6 source rows",
  },
  {
    id: "fees",
    label: "Fees paid",
    question: "How much did we pay in fees?",
    figure: "₹100",
    caption: "Fees paid on October's orders",
    lines: [{ id: "gateway", label: "Gateway fees", amount: "₹100" }],
    tables: [
      {
        name: "fees",
        rows: [
          { id: "FEE-001", detail: "gateway", amount: "₹25", line: "gateway" },
          { id: "FEE-002", detail: "gateway", amount: "₹35", line: "gateway" },
          { id: "FEE-003", detail: "gateway", amount: "₹40", line: "gateway" },
        ],
      },
    ],
    check: "Matches its 3 source rows",
  },
  {
    id: "payouts",
    label: "Payouts",
    question: "What is the total of confirmed payouts?",
    figure: "₹2,600",
    caption: "Payouts confirmed so far",
    lines: [{ id: "confirmed", label: "Confirmed payouts", amount: "₹2,600" }],
    tables: [
      {
        name: "payouts",
        rows: [
          { id: "PAY-001", detail: "confirmed", amount: "₹2,600", line: "confirmed" },
          { id: "PAY-002", detail: "in transit", amount: "₹300", note: "Still in transit, left out" },
        ],
      },
    ],
    check: "Matches its source row",
  },
];
