import React from "react";
import { cx } from "@/components/ui";

/**
 * Four small corner ticks, like the crop marks on a printed sheet: the landing page's way of framing something
 * (the top bar, the drawing) without putting it in a box. Purely decorative. The parent must be `relative`.
 */
export function CornerMarks({ className = "border-ink/55" }: { className?: string }) {
  const tick = cx("pointer-events-none absolute h-2.5 w-2.5", className);
  return (
    <>
      <span aria-hidden="true" className={cx(tick, "-left-px -top-px border-l border-t")} />
      <span aria-hidden="true" className={cx(tick, "-right-px -top-px border-r border-t")} />
      <span aria-hidden="true" className={cx(tick, "-bottom-px -left-px border-b border-l")} />
      <span aria-hidden="true" className={cx(tick, "-bottom-px -right-px border-b border-r")} />
    </>
  );
}
