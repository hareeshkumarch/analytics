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
  insufficient_data: { label: "Not enough data", tone: "warn" },
  answered: { label: "No data used", tone: "neutral" },
};

/** The outcome as history names it, with a dot colour only when the answer needs a second look. */
export function outcomeLook(outcome: string | null): { label: string; dot: string | null } {
  const shown = outcome ? OUTCOMES[outcome] : undefined;
  if (!shown) return { label: "Done", dot: null };
  return { label: shown.label, dot: shown.tone === "warn" ? "bg-warn-dot" : shown.tone === "err" ? "bg-err-dot" : null };
}

const STATUS_LABELS: Record<string, string> = {
  verified: "Verified",
  failed: "Failed",
  blocked: "Not checked",
  unreviewed: "Not reviewed",
  not_applicable: "Not applicable",
};

function checkCounts(criteria: Criterion[]) {
  // Criteria nobody reviewed (Quick mode has no evidence review) are reported apart from the checks that ran.
  const unreviewed = criteria.filter((c) => c.status === "unreviewed").length;
  return { passed: criteria.filter((c) => c.status === "verified").length, checked: criteria.length - unreviewed };
}

/** True when a check ran and didn't pass, so the list should be open from the start. */
export function checksNeedALook(criteria: Criterion[]): boolean {
  const { passed, checked } = checkCounts(criteria);
  return passed < checked;
}

/**
 * How far to trust a finished answer, on its heading line so it is read before the answer. When there are checks
 * behind it, the badge is also the way to them: it opens and closes their list (`AnswerChecks`) under the heading.
 */
export function OutcomeBadge({
  outcome,
  criteria = [],
  open = false,
  onToggle,
  controls,
}: {
  outcome: string | null;
  criteria?: Criterion[];
  open?: boolean;
  onToggle?: () => void;
  /** The id of the checks list this badge opens. */
  controls?: string;
}) {
  const shown = outcome ? OUTCOMES[outcome] : undefined;
  if (!shown) return null;
  const badge = (
    <Badge tone={shown.tone} dot>
      {shown.label}
    </Badge>
  );
  if (!criteria.length || !onToggle) return badge;
  const { passed, checked } = checkCounts(criteria);
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={open ? controls : undefined}
      onClick={onToggle}
      className={cx(
        "-mr-1.5 inline-flex min-h-[32px] items-center gap-2 rounded-md px-1.5 text-xs text-secondary transition-colors hover:bg-ink/[0.04] hover:text-ink dark:hover:bg-ink/[0.07]",
        coarseTallCls,
      )}
    >
      {badge}
      <span>{checked > 0 ? `${passed} of ${checked} checks` : "Not reviewed"}</span>
      <Icon name="chevron-down" className={cx("h-3.5 w-3.5 transition-transform", open && "rotate-180")} />
    </button>
  );
}

/** The checks behind an answer's badge, each with its result; opened from the badge. */
export function AnswerChecks({ criteria, id, label }: { criteria: Criterion[]; id: string; label: string }) {
  return (
    <section id={id} aria-label={label} className="animate-fade-in rounded-lg bg-panel px-3.5 py-3 text-sm">
      <ul className="space-y-1">
        {criteria.map((c) => (
          // A fixed status column keeps every criterion starting at the same place.
          <li key={c.criterion} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2">
            <span className={`whitespace-nowrap ${c.status === "verified" ? "text-ok" : c.status === "failed" ? "text-err" : "text-secondary"}`}>
              {STATUS_LABELS[c.status] ?? c.status}
            </span>
            <span className="text-body">
              {c.criterion}
              {c.detail ? <span className="text-secondary">. {c.detail}</span> : null}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
