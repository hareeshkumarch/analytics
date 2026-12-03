import React from "react";

/** The name beside the mark: the display face at one weight everywhere; the size comes from the caller. */
export function Wordmark({ className = "text-xl" }: { className?: string }) {
  return <span className={`font-display font-medium leading-none tracking-[-0.01em] ${className}`}>Stitch</span>;
}

/**
 * Stitch mark: an "S" sewn as a running stitch, seven even stitches with one at each end. The tile uses the CTA colour
 * (near-black in light, near-white in dark). The favicon (`app/icon.svg`) has five longer, bolder stitches to read at 16px.
 */
export function LogoMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={`${className} shrink-0`} aria-hidden="true">
      <rect width="32" height="32" rx="8" className="fill-brand" />
      <path
        d="M21.6 10.2c-1.5-1.4-3.7-2-5.9-1.7-2.7.4-4.5 2.3-4.1 4.5.4 2.1 2.8 2.9 5.2 3.4 2.5.5 4.9 1.4 5.3 3.7.4 2.3-1.5 4.3-4.2 4.7-2.3.3-4.6-.3-6.1-1.8"
        fill="none"
        className="stroke-on-accent"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeDasharray="2.15 4.2"
      />
    </svg>
  );
}
