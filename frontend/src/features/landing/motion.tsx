"use client";

import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { cx } from "@/components/ui";

/** A layout effect in the browser and a plain effect on the server, for measuring before the first paint. */
export const useIsoLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

/** Read at the moment it matters (inside an effect or a handler). Always false on the server. */
export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** True once at least `amount` of the element has been on screen; it then stays true. */
export function useInViewOnce<T extends Element>(amount = 0.35): [React.RefObject<T | null>, boolean] {
  const ref = useRef<T>(null);
  const [seen, setSeen] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return;
    if (typeof IntersectionObserver === "undefined") {
      setSeen(true);
      return;
    }
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        setSeen(true);
        observer.disconnect();
      },
      { threshold: amount },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [amount, seen]);

  return [ref, seen];
}

/**
 * Fades its content up into place the first time it scrolls into view (styles: `.reveal` in globals.css).
 *
 * The content is rendered visible. Only after the script has run, and only if the element is still below the fold
 * and the reader hasn't asked for reduced motion, is it hidden to be revealed later. So nothing is ever missing
 * without JavaScript, nothing above the fold flickers on load, and the motion happens once.
 */
export function Reveal({
  children,
  className,
  delay = 0,
  as = "div",
}: {
  children: React.ReactNode;
  className?: string;
  /** Milliseconds to wait after the block enters the view; use small steps to stagger siblings. */
  delay?: number;
  as?: "div" | "li" | "section" | "header";
}) {
  const ref = useRef<HTMLElement>(null);
  const [state, setState] = useState<"static" | "hidden" | "shown">("static");

  useIsoLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined" || prefersReducedMotion()) return;
    if (el.getBoundingClientRect().top < window.innerHeight * 0.92) return;
    setState("hidden");
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        setState("shown");
        observer.disconnect();
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.1 },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const Tag = as as React.ElementType;
  return (
    <Tag
      ref={ref}
      data-reveal={state}
      style={state === "shown" && delay ? { transitionDelay: `${delay}ms` } : undefined}
      className={cx("reveal", className)}
    >
      {children}
    </Tag>
  );
}
