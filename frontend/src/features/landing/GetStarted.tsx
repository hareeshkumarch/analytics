"use client";

import React from "react";
import Link from "next/link";
import { Icon } from "@/components/Icon";
import { SampleDataButton } from "@/components/SampleDataButton";
import { Badge, btn, eyebrowCls } from "@/components/ui";
import { useProviders, useSnapshots } from "@/lib/workspace";

function Step({ n, done, title, body, children }: { n: number; done: boolean | null; title: string; body: string; children: React.ReactNode }) {
  return (
    <li className="flex flex-col bg-canvas p-5 sm:p-6">
      <div className="flex min-h-[20px] items-center justify-between">
        <span aria-hidden="true" className={eyebrowCls}>
          Step {String(n).padStart(2, "0")}
        </span>
        {done && (
          <span aria-hidden="true">
            <Badge tone="ok">Done</Badge>
          </span>
        )}
      </div>
      <h3 className="mt-4 text-lg font-semibold tracking-[-0.01em] text-ink">
        {title}
        {done && <span className="sr-only"> (done)</span>}
      </h3>
      <p className="mt-1.5 flex-1 text-base leading-[1.6] text-body">{body}</p>
      <div className="mt-5 flex flex-wrap items-center gap-3">{children}</div>
    </li>
  );
}

/**
 * The three steps to a first answer, ticked off from the app's own state: a provider key, an approved dataset, then a
 * question. When the app can't be reached the steps show without ticks.
 */
export function GetStarted() {
  const providers = useProviders();
  const snapshots = useSnapshots();
  const hasKey = providers.data ? providers.data.providers.some((p) => p.configured) : null;
  const hasData = snapshots.data ? snapshots.data.snapshots.some((s) => s.approved) : null;
  const ready = hasKey === true && hasData === true;

  return (
    <ol className="mt-8 grid gap-px border border-border bg-border md:grid-cols-3">
      <Step n={1} done={hasKey} title="Add an AI key" body="Paste a key from OpenAI, Anthropic, Gemini, Groq, xAI, Kimi or NVIDIA NIM. You pay them directly.">
        <Link href="/settings#providers" className={hasKey ? btn.secondary : btn.primary}>
          {hasKey ? "Manage keys" : "Add a key"}
        </Link>
      </Step>
      <Step n={2} done={hasData} title="Add your data" body="Load the sample shop data in one click, or upload a file and approve what its numbers mean.">
        <SampleDataButton onImported={() => undefined} className={hasKey && !hasData ? btn.primary : btn.secondary} />
        <Link href="/data" className={btn.ghost}>
          Upload a file
        </Link>
      </Step>
      <Step n={3} done={null} title="Ask your first question" body="Ask in plain words. Every figure in the answer opens to the rows it came from.">
        <Link href="/ask" className={ready ? btn.primary : btn.secondary}>
          Open Ask
          <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
        </Link>
      </Step>
    </ol>
  );
}
