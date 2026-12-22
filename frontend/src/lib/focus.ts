"use client";

import { useCallback, useLayoutEffect, useRef } from "react";

/**
 * Sends keyboard focus back to whatever opened a Radix dialog when it closes.
 *
 * Our dialogs are opened from state rather than a `Dialog.Trigger`, so Radix has no trigger to return focus to and
 * focus fell to <body>. This remembers the focused element at the moment the dialog opens (a layout effect runs
 * before Radix moves focus inside) and refocuses it on close. When that element is gone (it was in a menu that
 * closed), `fallback` is used instead, and focus that has already moved elsewhere stays there. Pass the result to
 * `Dialog.Content`'s `onCloseAutoFocus`.
 */
export function useReturnFocus(open: boolean, fallback?: React.RefObject<HTMLElement | null>) {
  const opener = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const el = document.activeElement;
    opener.current = el instanceof HTMLElement && el !== document.body ? el : null;
  }, [open]);
  return useCallback(
    (event: Event) => {
      if (document.activeElement && document.activeElement !== document.body) return event.preventDefault();
      const target = opener.current?.isConnected ? opener.current : fallback?.current;
      if (!target?.isConnected) return;
      event.preventDefault();
      target.focus({ preventScroll: true });
    },
    [fallback],
  );
}
