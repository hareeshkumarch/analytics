import type { Metadata } from "next";
import localFont from "next/font/local";
import { LandingView } from "@/features/landing/LandingView";

export const metadata: Metadata = {
  title: { absolute: "Ledgerline: ask your data, check every number" },
  description:
    "Ledgerline answers questions about your business data in plain language and shows the working behind every figure. It runs on your own machine.",
};

// The display face's italic, for the second line of the landing headline only. Declared here rather than in the root
// layout so the app's own pages don't download it.
const displayItalic = localFont({
  src: "../../node_modules/@fontsource-variable/newsreader/files/newsreader-latin-wght-italic.woff2",
  weight: "200 800",
  style: "italic",
  variable: "--font-display-italic",
  display: "swap",
});

/** The landing page. The app itself starts at /ask. */
export default function HomePage() {
  return (
    <div className={displayItalic.variable}>
      <LandingView />
    </div>
  );
}
