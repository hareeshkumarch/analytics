"use client";

import Link from "next/link";
import { useEffect } from "react";
import { PageHeader } from "@/components/PageHeader";
import { btn } from "@/components/ui";

export default function RouteError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <div className="space-y-6" role="alert">
      <PageHeader
        title="This page hit a problem"
        description="Something on this page couldn't be shown. Your data and questions are safe. Try again, or go back to Ask."
      />
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={reset} className={btn.primary}>
          Try again
        </button>
        <Link href="/ask" className={btn.secondary}>
          Go to Ask
        </Link>
      </div>
      {error.digest && <p className="font-mono text-xs text-secondary">Reference: {error.digest}</p>}
    </div>
  );
}
