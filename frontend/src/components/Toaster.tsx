"use client";

import React from "react";
import { Icon } from "@/components/Icon";
import { iconBtnLgCls } from "@/components/ui";
import { useToastStore } from "@/lib/toast";

/**
 * Stack of short confirmations just under the top bar: the bottom belongs to Ask's pinned question box and the phone
 * tab bar, and a toast there covered the send button. Centred on phones, at the right edge from 640px.
 */
export function Toaster() {
  const toasts = useToastStore((s) => s.toasts);
  const dismiss = useToastStore((s) => s.dismiss);
  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed inset-x-4 top-[calc(var(--bar-h)+0.75rem+env(safe-area-inset-top))] z-[70] flex flex-col items-center gap-2 sm:inset-x-auto sm:right-5 sm:items-end"
    >
      {toasts.map((t) => (
        <div
          key={t.id}
          className="pointer-events-auto flex max-w-[min(420px,100%)] items-center gap-2.5 rounded-lg border border-ink/20 bg-popover py-1.5 pl-3 pr-1.5 text-sm text-ink"
        >
          <Icon name="check" className="h-4 w-4 shrink-0 text-ok" strokeWidth={2.5} />
          <span className="min-w-0 flex-1 leading-snug">{t.text}</span>
          <button
            type="button"
            onClick={() => dismiss(t.id)}
            aria-label="Dismiss"
            className={iconBtnLgCls}
          >
            <Icon name="x" className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
