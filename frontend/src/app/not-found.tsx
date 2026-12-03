import type { Metadata } from "next";
import Link from "next/link";
import { PageHeader } from "@/components/PageHeader";
import { btn } from "@/components/styles";

export const metadata: Metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <div className="space-y-6">
      <PageHeader title="Page not found" description="That address doesn't match a page in Stitch." />
      <Link href="/ask" className={btn.primary}>
        Go to Ask
      </Link>
    </div>
  );
}
