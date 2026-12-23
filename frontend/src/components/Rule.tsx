import React from "react";
import { cx, monoLabelCls } from "@/components/styles";

export function Cross({ className }: { className: string }) {
  return (
    <span aria-hidden="true" className={cx("pointer-events-none absolute h-[11px] w-[11px]", className)}>
      <span className="absolute left-1/2 top-0 h-full w-px -translate-x-1/2 bg-ink/35" />
      <span className="absolute left-0 top-1/2 h-px w-full -translate-y-1/2 bg-ink/35" />
    </span>
  );
}

export function RuleLabel({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <span className={cx(monoLabelCls, "inline-flex items-center gap-1.5", className)}>
      <span aria-hidden="true" className="text-ink/30">
        [
      </span>
      {children}
      <span aria-hidden="true" className="text-ink/30">
        ]
      </span>
    </span>
  );
}

export function SectionRule({
  label,
  id,
  meta,
  action,
  heading: Heading = "h2",
  className,
}: {
  label: string;
  id?: string;
  meta?: React.ReactNode;
  action?: React.ReactNode;
  heading?: "h2" | "h3" | "p";
  className?: string;
}) {
  return (
    <div className={cx("flex min-h-[28px] items-center gap-3", className)}>
      <Heading id={id} className="m-0 shrink-0">
        <RuleLabel>{label}</RuleLabel>
      </Heading>
      {meta && <span className="shrink-0 font-mono text-2xs tabular-nums text-secondary">{meta}</span>}
      <span aria-hidden="true" className="h-px min-w-6 flex-1 bg-border" />
      {action && <span className="flex shrink-0 items-center gap-2">{action}</span>}
    </div>
  );
}
