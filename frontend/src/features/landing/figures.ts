/**
 * Example questions on the landing page and the answers the dots gather into. Each is the checked answer from the
 * example data the app's "Use sample data" button loads (fixtures/inr_acceptance/expected_answers.json), so someone
 * who loads it and asks the same question gets the same figure. Never put a figure here that the data doesn't give.
 */
// `label` is the name on the example chip (`short` on phones, so the three fit one row); picking it puts the full
// `question` in the box.
export const FIGURES = [
  {
    id: "net_sales",
    label: "Net sales in October",
    short: "Net sales",
    question: "What were net sales in October after refunds?",
    text: "₹3,000",
    caption: "Net sales in October, after refunds",
  },
  { id: "fees", label: "Fees we paid", short: "Fees", question: "How much did we pay in fees?", text: "₹100", caption: "Fees paid on October's orders" },
  {
    id: "payouts",
    label: "Confirmed payouts",
    short: "Payouts",
    question: "What is the total of confirmed payouts?",
    text: "₹2,600",
    caption: "Payouts confirmed so far",
  },
] as const;

export type Figure = (typeof FIGURES)[number];
export type FigureId = Figure["id"];

/**
 * How the first answer is made, from the same example data (expected_answers.json: gross_paid_orders 6500 over four
 * paid orders, total_refunds 3500 over two refunds, net_sales 3000). "How it works" shows it under the answer, so a
 * checked answer is something to see rather than a claim.
 */
export const NET_SALES_WORKING = {
  lines: [
    { label: "Paid orders", rows: 4, amount: "₹6,500" },
    { label: "Refunds", rows: 2, amount: "−₹3,500" },
  ],
  total: "Net sales",
  check: "Matches its 6 source rows",
  note: "A repeated row for order 00102 is counted once, and a cancelled order is left out.",
} as const;
