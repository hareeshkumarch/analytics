import type React from "react";
import { OutcomeBadge } from "@/components/AnswerVerification";
import { cx } from "@/components/styles";
import { EXAMPLES } from "@/features/landing/figures";

const example = EXAMPLES[0];
const rows = example.tables.flatMap((t) => t.rows.map((r) => ({ ...r, table: t.name })));
const traced = [...rows.filter((r) => r.line), ...rows.filter((r) => !r.line)];
const count = (line: string) => traced.filter((r) => r.line === line).length;

export function HeroTrace() {
  return (
    <figure className="w-full">
      <p className="text-sm font-medium text-secondary sm:text-md">{example.caption}</p>
      <p
        aria-hidden="true"
        className="mt-5 font-display text-[clamp(5rem,19vw,12.5rem)] font-[520] leading-[0.82] tracking-[-0.045em] text-ink tabular-nums"
      >
        {example.figure}
      </p>
      <p className="mt-5 inline-flex flex-wrap items-center justify-center gap-x-2.5 gap-y-1 text-sm text-body">
        <OutcomeBadge outcome="success" />
        {example.check}
      </p>
      <svg aria-hidden="true" viewBox="0 0 1000 100" preserveAspectRatio="none" className="mt-4 hidden h-20 w-full overflow-visible lg:block">
        {traced.map((r, i) => {
          const x = ((i + 0.5) / traced.length) * 1000;
          return (
            <path
              key={`${r.id}-${i}`}
              d={`M500 0 C500 55 ${x} 45 ${x} 100`}
              pathLength={1}
              style={{ "--d": `${450 + i * 60}ms` } as React.CSSProperties}
              className={cx(
                "fill-none motion-safe:[animation-delay:var(--d)]",
                r.line ? "motion-safe:animate-trace stroke-data-1 [stroke-dasharray:1] [stroke-width:1.5]" : "motion-safe:animate-rise stroke-border [stroke-dasharray:3_4]",
              )}
            />
          );
        })}
      </svg>
      <ul aria-hidden="true" className="mx-auto mt-8 grid max-w-[560px] grid-cols-2 gap-2 text-left lg:mt-0 lg:max-w-none lg:grid-cols-8">
        {traced.map((r, i) => (
          <li
            key={`${r.id}-${i}`}
            style={{ "--d": `${700 + i * 60}ms` } as React.CSSProperties}
            className={cx(
              "rounded-lg border px-3 py-2 motion-safe:animate-rise lg:py-2.5 motion-safe:[animation-delay:var(--d)]",
              r.line ? "border-data-1/30 bg-surface shadow-pop" : "border-dashed border-border bg-transparent opacity-60",
            )}
          >
            <span className="hidden font-mono text-2xs text-secondary lg:block">{r.table}</span>
            <span className="flex items-baseline justify-between gap-2 lg:block">
              <span className={cx("font-mono text-xs text-ink lg:mt-0.5 lg:block", !r.line && "line-through")}>{r.id}</span>
              <span className="text-sm font-semibold tabular-nums text-ink lg:mt-1.5 lg:block">
                {r.line === "refunds" ? `−${r.amount}` : r.line ? `+${r.amount}` : r.amount}
              </span>
            </span>
            {r.note && <span className="mt-0.5 block text-2xs text-secondary">{r.note.split(",")[0]}</span>}
          </li>
        ))}
      </ul>
      <figcaption className="sr-only">
        {`${example.caption}: ${example.figure}, from ${count("paid")} paid orders and ${count("refunds")} refunds. A repeated order row and a cancelled order were left out.`}
      </figcaption>
    </figure>
  );
}
