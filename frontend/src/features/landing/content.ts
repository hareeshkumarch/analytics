import type { IconName } from "@/components/Icon";
import type { ConnectorId } from "@/lib/connectors";

/** One width for everything, the top bar included, so every edge on the page lines up. */
export const container = "mx-auto w-full max-w-[1200px] px-5 sm:px-8";

export const SECTIONS = [
  { id: "how", label: "How it works" },
  { id: "trust", label: "Why trust it" },
  { id: "connectors", label: "Connectors" },
  { id: "faq", label: "FAQ" },
] as const;

export type SectionId = (typeof SECTIONS)[number]["id"] | "start";

export const APP_LINKS: { href: string; label: string; icon: IconName }[] = [
  { href: "/ask", label: "Ask", icon: "chat" },
  { href: "/data", label: "Data", icon: "database" },
  { href: "/dashboard", label: "Dashboard", icon: "grid" },
  { href: "/usage", label: "Usage", icon: "gauge" },
  { href: "/settings", label: "Settings", icon: "sliders" },
];

/** A dozen familiar sources; the full catalog is on the Data page. */
export const CONNECTOR_PICKS: { id: ConnectorId; label: string }[] = [
  { id: "file", label: "CSV, Excel, Parquet" },
  { id: "postgresql", label: "PostgreSQL" },
  { id: "mysql", label: "MySQL" },
  { id: "bigquery", label: "BigQuery" },
  { id: "stripe", label: "Stripe" },
  { id: "hubspot", label: "HubSpot" },
  { id: "airtable", label: "Airtable" },
  { id: "google_sheets", label: "Google Sheets" },
  { id: "s3", label: "Amazon S3" },
  { id: "supabase", label: "Supabase" },
  { id: "github", label: "GitHub" },
  { id: "rest_json", label: "Any REST JSON API" },
];

export const PROVIDERS = ["openai", "anthropic", "gemini", "groq", "xai", "kimi", "nvidia_nim"];

export const REPO_URL = "https://github.com/hareeshkumarch/analytics";

export const QUESTIONS = [
  { q: "Where does Stitch run?", a: "On your own machine. The app listens on localhost only, so other computers can't reach it, and there is no account to create." },
  {
    q: "What is sent to the AI provider?",
    a: "Your question, the names of your tables and columns, and the results of the calculations it runs to answer. The imported copy of your data stays on your machine, and your keys are stored encrypted.",
  },
  {
    q: "Does it change my data?",
    a: "No. It reads a source only when you import it, and answers from that copy. Changes made to the source later show up when you import it again.",
  },
  {
    q: "How do I know a number is right?",
    a: "Open a figure to see its rows and the calculation behind it. A second AI model and the app also compare every number and statement with the query results. The answer says how that went: Verified, Partly verified, Needs review or Not checked, with the reason.",
  },
  {
    q: "What does a question cost?",
    a: "You pay your AI provider directly, at their prices. Deep questions make more model calls than Quick ones, so they cost more; set a cost cap per question in Settings and a question stops before it would go over.",
  },
  {
    q: "What kinds of questions can I ask?",
    a: "Totals, breakdowns, comparisons between periods, trends and distributions over the data you have approved. Quick has one analyst work until it can answer; Deep plans several steps and has a second analyst review them.",
  },
  {
    q: "How mature is it?",
    a: "Stitch is an early release. The core path from import to a checked answer works, and known problems are tracked openly as GitHub issues.",
  },
];
