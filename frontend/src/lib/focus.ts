"use client";

import { useCallback, useLayoutEffect, useRef } from "react";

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
