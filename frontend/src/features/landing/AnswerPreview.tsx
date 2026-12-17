"use client";

import React, { useState } from "react";
import { OutcomeBadge } from "@/components/AnswerVerification";
import { Icon } from "@/components/Icon";
import { chipBtnCls, chipBtnOnCls, cx } from "@/components/ui";
import { EXAMPLES, type SourceRow } from "@/features/landing/figures";

function rowCls(row: SourceRow, active: string | null) {
  if (!row.line) return "text-secondary";
  if (!active) return "text-ink";
  return row.line === active ? "bg-data-1/[0.09] text-ink shadow-[inset_2px_0_0_rgb(var(--data-1))]" : "text-ink opacity-40";
}

/**
 * The hero's product picture: an answer as Ask shows it, built from the sample data's real rows. Picking a line of the
 * working lights the rows it adds up, so "every figure has a source" is something to try rather than a claim.
 */
export function AnswerPreview() {
  const [exampleId, setExampleId] = useState(EXAMPLES[0].id);
  const [active, setActive] = useState<string | null>(null);
  const example = EXAMPLES.find((e) => e.id === exampleId) ?? EXAMPLES[0];
  const activeLine = example.lines.find((l) => l.id === active);
  const activeCount = example.tables.flatMap((t) => t.rows).filter((r) => r.line === active).length;

  return (
    <figure aria-label="An answer from the sample data" className="w-full">
      <div className="overflow-hidden rounded-xl border border-ink/15 bg-surface shadow-[0_40px_80px_-40px_rgb(0_0_0/0.35),0_2px_6px_rgb(0_0_0/0.04)] dark:shadow-[0_40px_80px_-40px_rgb(0_0_0/0.8)]">
        <div className="flex items-center justify-between gap-3 border-b border-border bg-sidebar px-4 py-2.5">
          <p className="flex min-w-0 items-center gap-2 text-xs text-secondary">
            <Icon name="chat" className="h-3.5 w-3.5" />
            <span>Ask</span>
            <Icon name="chevron-right" className="h-3 w-3 max-sm:hidden" />
            <span className="truncate text-ink max-sm:hidden">Sample shop data</span>
          </p>
          <div role="group" aria-label="Example questions" className="flex shrink-0 gap-1">
            {EXAMPLES.map((e) => (
              <button
                key={e.id}
                type="button"
                aria-pressed={e.id === example.id}
                onClick={() => {
                  setExampleId(e.id);
                  setActive(null);
                }}
                className={cx(chipBtnCls, "min-h-[28px] px-2 py-1 text-xs", e.id === example.id && chipBtnOnCls)}
              >
                {e.label}
              </button>
            ))}
          </div>
        </div>

        <div className="p-4 sm:p-6">
          <p className="ml-auto w-fit max-w-[88%] rounded-lg bg-bubble px-3.5 py-2 text-base text-ink">{example.question}</p>

          <div className="mt-5 grid gap-5 md:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] md:gap-6">
            <div>
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm text-secondary">{example.caption}</p>
                <OutcomeBadge outcome="success" />
              </div>
              <p className="mt-2 text-[44px] font-semibold leading-none tracking-[-0.03em] text-ink tabular-nums">{example.figure}</p>

              <p className="mt-6 text-2xs font-medium uppercase tracking-[0.12em] text-secondary">How it adds up</p>
              <ul className="mt-2 divide-y divide-border border-y border-border">
                {example.lines.map((line) => (
                  <li key={line.id}>
                    <button
                      type="button"
                      aria-pressed={active === line.id}
                      onClick={() => setActive((a) => (a === line.id ? null : line.id))}
                      className={cx(
                        "flex min-h-[36px] w-full items-center justify-between gap-3 px-2 text-left text-sm transition-colors focus-visible:[outline-offset:-2px]",
                        active === line.id ? "bg-data-1/[0.09] text-ink" : "text-body hover:bg-ink/[0.04]",
                      )}
                    >
                      <span className="flex items-center gap-2">
                        <span aria-hidden="true" className={cx("h-2 w-2 rounded-full", active === line.id ? "bg-data-1" : "bg-ink/25")} />
                        {line.label}
                      </span>
                      <span className="tabular-nums text-ink">{line.amount}</span>
                    </button>
                  </li>
                ))}
                <li className="flex min-h-[36px] items-center justify-between px-2 text-sm font-semibold text-ink">
                  <span>{example.caption.split(",")[0]}</span>
                  <span className="tabular-nums">{example.figure}</span>
                </li>
              </ul>
              <p className="mt-3 flex items-center gap-1.5 text-xs text-ok">
                <Icon name="check" className="h-3.5 w-3.5" />
                {example.check}
              </p>
            </div>

            <div className="rounded-lg border border-border bg-canvas/60">
              <p className="border-b border-border px-3 py-2 text-xs text-secondary">
                {activeLine ? `${activeCount} rows make up ${activeLine.label.toLowerCase()}` : "Source rows. Pick a line to trace it."}
              </p>
              {example.tables.map((table) => (
                <div key={table.name}>
                  <p className="bg-panel/60 px-3 py-1 font-mono text-2xs text-secondary">{table.name}</p>
                  <ul>
                    {table.rows.map((row, i) => (
                      <li
                        key={`${row.id}-${i}`}
                        className={cx("grid grid-cols-[auto_minmax(0,1fr)_auto] items-baseline gap-x-3 px-3 py-1.5 text-xs transition-[opacity,background-color] duration-150", rowCls(row, active))}
                      >
                        <span className="font-mono">{row.id}</span>
                        <span className="truncate">{row.note ?? row.detail}</span>
                        <span className={cx("tabular-nums", !row.line && "line-through")}>{row.amount}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
      <figcaption className="mt-3 text-center text-xs text-secondary">The sample data&apos;s real answer and rows. Load it and ask the same question to get the same figure.</figcaption>
      <p role="status" className="sr-only">
        {activeLine ? `${activeCount} rows make up ${activeLine.label}.` : ""}
      </p>
    </figure>
  );
}
