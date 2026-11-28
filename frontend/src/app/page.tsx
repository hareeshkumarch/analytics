import type { Metadata } from "next";
import { LandingView } from "@/features/landing/LandingView";

export const metadata: Metadata = {
  title: { absolute: "Ledgerline: ask your data, check every number" },
  description:
    "Ledgerline answers questions about your business data in plain language and shows the working behind every figure. It runs on your own machine.",
};

/** The landing page. The app itself starts at /ask. */
export default function HomePage() {
  return <LandingView />;
}
