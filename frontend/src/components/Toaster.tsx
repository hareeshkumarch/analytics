"use client";

import React from "react";
import { Icon } from "@/components/Icon";
import { coarseSquareCls, cx } from "@/components/ui";
import { useToastStore } from "@/lib/toast";

/**
 * Stack of short confirmations at the top of the screen: the bottom belongs to Ask's pinned question box and the
 * phone tab bar, and a toast there covered the send button. Below md it clears the sticky header (55px on phones,
 * 99px with the nav row from sm); from md there is no header, so it takes the top-right corner.
 */
export function Toaster() {
  const toasts = useToastStore((s) => s.toasts);
  const dismiss = useToastStore((s) => s.dismiss);
  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed inset-x-4 top-[calc(4rem+env(safe-area-inset-top))] z-[70] flex flex-col items-center gap-2 sm:inset-x-auto sm:right-5 sm:top-28 sm:items-end md:top-5"
    >
      {toasts.map((t) => (
        <div
          key={t.id}
          className={`pointer-events-auto flex max-w-[min(420px,100%)] items-center gap-2.5 rounded-lg border border-ink/20 bg-popover py-1.5 pl-3.5 pr-1.5 text-sm text-ink shadow-pop ${
            t.leaving ? "animate-toast-out" : "animate-toast-in"
          }`}
        >
          <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-ok-soft text-ok">
            <Icon name="check" className="h-3 w-3" strokeWidth={2.5} />
          </span>
          <span className="min-w-0 flex-1 leading-snug">{t.text}</span>
          <button
            type="button"
            onClick={() => dismiss(t.id)}
            aria-label="Dismiss"
            className={cx("flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-secondary transition-colors hover:bg-ink/[0.07] hover:text-ink dark:hover:bg-ink/[0.1]", coarseSquareCls)}
          >
            <Icon name="x" className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
