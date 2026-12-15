import type { Metadata } from "next";
import { LandingView } from "@/features/landing/LandingView";

const title = "Stitch: ask your data, check every number";
const description =
  "Stitch answers questions about your business data in plain language and links every figure to the rows it came from. It runs on your own machine.";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000"),
  title: { absolute: title },
  description,
  openGraph: { type: "website", siteName: "Stitch", title, description },
  twitter: { card: "summary_large_image", title, description },
};

/** The landing page. The app itself starts at /ask. */
export default function HomePage() {
  return <LandingView />;
}
