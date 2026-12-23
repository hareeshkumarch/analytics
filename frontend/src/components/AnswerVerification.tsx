"use client";

import React from "react";
import { Icon } from "@/components/Icon";
import { Badge, coarseTallCls, cx } from "@/components/ui";
import type { CriterionOut } from "@/lib/api/types";

export type Criterion = Pick<CriterionOut, "criterion" | "status"> & Partial<Pick<CriterionOut, "detail">>;

const OUTCOMES: Record<string, { label: string; tone: "ok" | "warn" | "err" | "neutral" }> = {
  success: { label: "Verified", tone: "ok" },
  partial_success: { label: "Partly verified", tone: "warn" },
  needs_review: { label: "Needs review", tone: "err" },
  unchecked: { label: "Not checked", tone: "warn" },
  insufficient_data: { label: "Not enough data", tone: "warn" },
  answered: { label: "No data used", tone: "neutral" },
};

export function outcomeLook(outcome: string | null): { label: string; dot: string | null } {
  const shown = outcome ? OUTCOMES[outcome] : undefined;
  if (!shown) return { label: "Done", dot: null };
  return { label: shown.label, dot: shown.tone === "warn" ? "bg-warn-dot" : shown.tone === "err" ? "bg-err-dot" : null };
}

const STATUS_LABELS: Record<string, string> = {
  verified: "Verified",
  unmet: "Not met",
  failed: "Failed",
  blocked: "Not checked",
  unreviewed: "Not reviewed",
  not_applicable: "Not applicable",
};

export function OutcomeBadge({ outcome }: { outcome: string | null }) {
  const shown = outcome ? OUTCOMES[outcome] : undefined;
  if (!shown) return null;
  return (
    <Badge tone={shown.tone} dot>
      {shown.label}
    </Badge>
  );
}

export function AnswerVerification({
  outcome,
  criteria,
  label = "Answer checks",
}: {
  outcome: string | null;
  criteria: Criterion[];
  label?: string;
}) {
  if (!outcome || !OUTCOMES[outcome] || criteria.length === 0) return null;
  const passed = criteria.filter((c) => c.status === "verified").length;
  const unreviewed = criteria.filter((c) => c.status === "unreviewed").length;
  const checked = criteria.length - unreviewed;
  return (
    <section aria-label={label} className="mt-4">
      <details open={passed < checked || undefined} className="group text-sm">
        <summary className={cx("flex min-h-[32px] cursor-pointer list-none items-center gap-2 text-secondary hover:text-ink [&::-webkit-details-marker]:hidden", coarseTallCls)}>
          {passed === checked && checked > 0 ? (
            <Icon name="check" className="h-3.5 w-3.5 text-ok" strokeWidth={2.25} />
          ) : (
            <span aria-hidden="true" className="mx-[3px] h-2 w-2 rounded-full bg-warn-dot" />
          )}
          <span>
            {passed} of {checked} checks passed
            {unreviewed > 0 ? `, ${unreviewed} not reviewed` : ""}
          </span>
          <Icon name="chevron-down" className="h-3.5 w-3.5 transition-transform group-open:rotate-180" />
        </summary>
        <ul className="mt-1.5 animate-fade-in space-y-1">
          {criteria.map((c) => (
            <li key={c.criterion} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2">
              <span className={`whitespace-nowrap ${c.status === "verified" ? "text-ok" : c.status === "failed" ? "text-err" : c.status === "unmet" ? "text-warn" : "text-secondary"}`}>
                {STATUS_LABELS[c.status] ?? c.status}
              </span>
              <span className="text-body">
                {c.criterion}
                {c.detail ? <span className="text-secondary">. {c.detail}</span> : null}
              </span>
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}
