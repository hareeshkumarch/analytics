import type { Metadata } from "next";
import { AskView } from "@/features/ask/AskView";

export const metadata: Metadata = { title: "Ask" };

export default function AskPage() {
  return <AskView />;
}
