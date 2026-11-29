/**
 * Example questions on the landing page and the answers the dots gather into. Each is the checked answer from the
 * example data the app's "Use sample data" button loads (fixtures/inr_acceptance/expected_answers.json), so someone
 * who loads it and asks the same question gets the same figure. Never put a figure here that the data doesn't give.
 */
// `label` is the short name on the example chip; picking it puts the full `question` in the box.
export const FIGURES = [
  {
    id: "net_sales",
    label: "Net sales in October",
    question: "What were net sales in October after refunds?",
    text: "₹3,000",
    caption: "Net sales in October, after refunds",
  },
  { id: "fees", label: "Fees we paid", question: "How much did we pay in fees?", text: "₹100", caption: "Fees paid on October's orders" },
  {
    id: "payouts",
    label: "Confirmed payouts",
    question: "What is the total of confirmed payouts?",
    text: "₹2,600",
    caption: "Payouts confirmed so far",
  },
] as const;

export type Figure = (typeof FIGURES)[number];
export type FigureId = Figure["id"];
