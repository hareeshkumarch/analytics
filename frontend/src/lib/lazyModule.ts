"use client";

import { useEffect, useState } from "react";

/**
 * A module loaded on first use, in its own chunk, like `next/dynamic` but without Suspense: React 19 holds a
 * suspended placeholder on screen for at least 300ms, so a chart whose code had already arrived still waited that
 * long. Here a component renders the moment its module is in, and `preload` can fetch it before the data arrives.
 */
export function lazyModule<T>(load: () => Promise<T>) {
  let loaded: T | null = null;
  let pending: Promise<T> | null = null;
  const preload = () => (pending ??= load().then((mod) => (loaded = mod)));

  function useModule(): T | null {
    const [mod, setMod] = useState<T | null>(loaded);
    useEffect(() => {
      if (mod) return;
      let live = true;
      void preload().then((next) => {
        if (live) setMod(next);
      });
      return () => {
        live = false;
      };
    }, [mod]);
    return mod;
  }

  return { preload, useModule };
}
