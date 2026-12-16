import React from "react";
import { cx, eyebrowCls } from "@/components/styles";
import { container } from "@/features/landing/content";

export const frame = "relative mx-auto w-full max-w-[1200px]";

export function Rule({ index, label }: { index?: string; label?: string }) {
  return (
    <div className="border-t border-border">
      {label && (
        <p aria-hidden="true" className={cx(container, eyebrowCls, "flex gap-3 pt-4")}>
          {index && <span className="text-ink">{index}</span>}
          {label}
        </p>
      )}
    </div>
  );
}
