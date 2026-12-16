"use client";

import React, { useId, useRef } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { coarseTallCls, cx, iconBtnCls, inputCls, inputSmCls } from "@/components/styles";

export * from "@/components/styles";

export function Spinner({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <span aria-hidden="true" data-spinner="" className={`${className} inline-block animate-spin rounded-full border-2 border-current border-t-transparent`} />
  );
}

/** Loading placeholder: a flat block in the panel colour. */
export function Skeleton({ className }: { className: string }) {
  return <div aria-hidden="true" className={`rounded-md bg-panel ${className}`} />;
}

/** Placeholder for a list or table while it loads. */
export function SkeletonRows({ rows = 4, rowClassName = "h-10" }: { rows?: number; rowClassName?: string }) {
  return (
    <div className="space-y-2" role="status">
      <span className="sr-only">Loading…</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className={rowClassName} />
      ))}
    </div>
  );
}

type Tone = "neutral" | "ok" | "warn" | "err" | "info";

const NOTICE_TONES: Record<Tone, string> = {
  neutral: "border-border bg-panel text-body",
  info: "border-border bg-panel text-body",
  ok: "border-ok/25 bg-ok-soft text-ok",
  warn: "border-warn/30 bg-warn-soft text-warn",
  err: "border-err/25 bg-err-soft text-err",
};

export function Notice({
  tone,
  title,
  children,
  action,
  className = "",
}: {
  tone: Tone;
  title?: string;
  children?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      role={tone === "err" ? "alert" : "status"}
      className={cx("flex flex-wrap items-start justify-between gap-x-4 gap-y-2 rounded-lg border px-3.5 py-2.5 text-sm leading-relaxed", NOTICE_TONES[tone], className)}
    >
      {/* At least 16rem of text before the actions share its line: on a phone they move under it instead of squeezing it. */}
      <div className="min-w-0 flex-1 basis-64">
        {title && <p className="font-medium">{title}</p>}
        {children && <div className={title ? "mt-0.5 opacity-90" : ""}>{children}</div>}
      </div>
      {action && <div className="flex shrink-0 flex-wrap items-center gap-2">{action}</div>}
    </div>
  );
}

const BADGE_TONES: Record<Tone, { tag: string; dot: string }> = {
  neutral: { tag: "border-border bg-surface text-secondary", dot: "bg-secondary" },
  info: { tag: "border-border bg-surface text-secondary", dot: "bg-secondary" },
  ok: { tag: "border-ok/30 bg-ok-soft text-ok", dot: "bg-ok-dot" },
  warn: { tag: "border-warn/30 bg-warn-soft text-warn", dot: "bg-warn-dot" },
  err: { tag: "border-err/30 bg-err-soft text-err", dot: "bg-err-dot" },
};

export function Badge({ tone = "neutral", dot = false, children }: { tone?: Tone; dot?: boolean; children: React.ReactNode }) {
  const t = BADGE_TONES[tone];
  return (
    <span
      className={`inline-flex min-h-[20px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-sm border px-1.5 font-mono text-2xs font-medium uppercase tracking-[0.04em] ${t.tag}`}
    >
      {dot && <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${t.dot}`} />}
      {children}
    </span>
  );
}

export function SearchInput({
  value,
  onChange,
  placeholder,
  label,
  className = "",
  dense = false,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
  className?: string;
  dense?: boolean;
}) {
  return (
    <div className={cx("relative min-w-0", className)}>
      <Icon name="search" className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-secondary" />
      <input
        type="search"
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          // A filter narrows a list as you type; Enter must never submit a form the field happens to sit in.
          if (e.key === "Enter") e.preventDefault();
          if (e.key === "Escape" && value) {
            e.preventDefault();
            onChange("");
          }
        }}
        placeholder={placeholder}
        className={cx(
          dense ? inputSmCls : inputCls,
          "pl-8 pr-8 [@media(pointer:coarse)]:pr-12",
          "[&::-webkit-search-cancel-button]:hidden"
        )}
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search"
          className={cx(iconBtnCls, "absolute top-1/2 -translate-y-1/2", dense ? "right-0 sm:h-6 sm:w-6 sm:right-0.5" : "right-0.5")}
        >
          <Icon name="x" className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

interface ChipOption<T extends string> {
  value: T;
  label: string;
  count?: number;
}

/** A row of mutually exclusive filter buttons. Wraps on small screens. */
export function FilterChips<T extends string>({
  label,
  options,
  value,
  onChange,
  className = "",
  fill = false,
}: {
  label: string;
  options: readonly ChipOption<T>[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
  /** Tighter padding and equal-width chips for narrow columns. Height and shape stay the same. */
  fill?: boolean;
}) {
  return (
    <div role="group" aria-label={label} className={cx("flex", fill ? "flex-nowrap gap-1" : "flex-wrap gap-1.5", className)}>
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(o.value)}
            className={cx(
              "inline-flex min-h-[28px] items-center gap-1.5 whitespace-nowrap rounded-md border transition-colors duration-150",
              coarseTallCls,
              fill ? "flex-auto justify-center px-1.5 text-xs" : "px-2.5 text-sm",
              active
                ? "border-accent/40 bg-accent-soft font-medium text-accent"
                : "border-transparent text-secondary hover:bg-ink/[0.04] hover:text-ink dark:hover:bg-ink/[0.07]"
            )}
          >
            {o.label}
            {o.count !== undefined && <span className="font-mono text-2xs tabular-nums">{o.count}</span>}
          </button>
        );
      })}
    </div>
  );
}

export function EmptyState({
  title,
  body,
  action,
  className = "",
}: {
  title: string;
  body?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("flex flex-col items-start gap-1.5 rounded-lg border border-dashed border-border-strong/50 bg-panel px-5 py-6", className)}>
      <p className="text-base font-medium text-ink">{title}</p>
      {body && <div className="max-w-prose text-sm leading-relaxed text-secondary">{body}</div>}
      {action && <div className="mt-2 flex flex-wrap gap-2">{action}</div>}
    </div>
  );
}

/**
 * Collapsible block for information most users don't need. Every disclosure in the app looks like this one: the label,
 * then a chevron that points down and turns over when it opens.
 */
export function Details({ summary, children, className = "" }: { summary: React.ReactNode; children: React.ReactNode; className?: string }) {
  const id = useId();
  return (
    <details className={cx("group", className)}>
      <summary
        id={id}
        className={cx("inline-flex min-h-[32px] cursor-pointer list-none items-center gap-1.5 px-1 text-sm text-secondary transition-colors duration-150 hover:text-ink [&::-webkit-details-marker]:hidden", coarseTallCls)}
      >
        {summary}
        <Icon name="chevron-down" className="h-3.5 w-3.5 group-open:rotate-180" />
      </summary>
      <div className="mt-2">{children}</div>
    </details>
  );
}

interface SegmentOption<T extends string> {
  value: T;
  label: string;
  /** Shown instead of the label, which then names the option for screen readers and in its tooltip. */
  icon?: IconName;
  title?: string;
}

/**
 * Two or three mutually exclusive options in a 1px-bordered group (Quick/Deep, Upload/Paste): a radio group whose
 * chosen option is filled with the accent. The arrow keys move the choice, as in any radio group, and only the chosen
 * option is a Tab stop. Options are 44px tall on touch screens, and icon options 44px wide.
 */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  disabled = false,
  className = "",
}: {
  label: string;
  options: readonly SegmentOption<T>[];
  value: T;
  onChange: (value: T) => void;
  disabled?: boolean;
  className?: string;
}) {
  const radios = useRef<(HTMLButtonElement | null)[]>([]);

  function onKey(e: React.KeyboardEvent, index: number) {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = (index + step + options.length) % options.length;
    onChange(options[next].value);
    radios.current[next]?.focus();
  }

  return (
    <div role="radiogroup" aria-label={label} className={cx("inline-flex gap-0.5 rounded-md border border-ink/[0.16] p-0.5", className)}>
      {options.map((o, index) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            ref={(el) => {
              radios.current[index] = el;
            }}
            type="button"
            role="radio"
            aria-checked={on}
            aria-label={o.icon ? o.label : undefined}
            title={o.title ?? (o.icon ? o.label : undefined)}
            tabIndex={on ? 0 : -1}
            disabled={disabled}
            onKeyDown={(e) => onKey(e, index)}
            onClick={() => onChange(o.value)}
            className={cx(
              "inline-flex min-h-[26px] items-center justify-center rounded-sm text-sm font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50",
              coarseTallCls,
              o.icon ? "w-9 [@media(pointer:coarse)]:w-11" : "px-2.5",
              on ? "bg-accent text-on-accent" : "text-secondary hover:bg-ink/[0.05] hover:text-ink dark:hover:bg-ink/[0.08]",
            )}
          >
            {o.icon ? <Icon name={o.icon} className="h-4 w-4" /> : o.label}
          </button>
        );
      })}
    </div>
  );
}
