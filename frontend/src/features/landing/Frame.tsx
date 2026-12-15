import React from "react";
import { cx } from "@/components/styles";

export const frame = "relative mx-auto w-full max-w-[1200px]";

const corners = ["left-0 top-0", "right-0 top-0", "bottom-0 left-0", "bottom-0 right-0"];

export function Handles() {
  return (
    <span aria-hidden="true" className="pointer-events-none absolute -inset-[4px]">
      {corners.map((at) => (
        <span key={at} className={cx("absolute h-[7px] w-[7px] border border-ink/45 bg-canvas", at)} />
      ))}
    </span>
  );
}

function Cross({ side }: { side: "left" | "right" }) {
  return (
    <span aria-hidden="true" className={cx("absolute top-0 h-[11px] w-[11px] -translate-y-1/2", side === "left" ? "left-0 -translate-x-1/2" : "right-0 translate-x-1/2")}>
      <span className="absolute left-1/2 top-0 h-full w-px -translate-x-1/2 bg-ink/40" />
      <span className="absolute left-0 top-1/2 h-px w-full -translate-y-1/2 bg-ink/40" />
    </span>
  );
}

export function Rule({ label }: { label?: string }) {
  return (
    <div className="relative border-t border-border">
      <div className={cx(frame, "max-sm:hidden")}>
        <Cross side="left" />
        <Cross side="right" />
      </div>
      {label && (
        <p aria-hidden="true" className="absolute left-1/2 top-0 z-10 -translate-x-1/2 -translate-y-1/2 whitespace-nowrap bg-canvas px-3 font-mono text-2xs uppercase tracking-[0.16em] text-secondary">
          <span className="text-ink/30">[</span> {label} <span className="text-ink/30">]</span>
        </p>
      )}
    </div>
  );
}
