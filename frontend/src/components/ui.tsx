"use client";

import React, { useEffect, useId, useRef, useState } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { chipOnCls, coarseTallCls, cx, iconBtnCls, inputCls, inputSmCls, segmentTrackCls, selectedCls } from "@/components/styles";

export * from "@/components/styles";

export function Spinner({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <span aria-hidden="true" data-spinner="" className={`${className} inline-block animate-spin rounded-full border-2 border-current border-t-transparent`} />
  );
}

/** Loading placeholder: a soft highlight sweeps across instead of the whole block blinking. */
export function Skeleton({ className }: { className: string }) {
  return (
    <div
      aria-hidden="true"
      className={`animate-shimmer rounded-lg bg-panel bg-[linear-gradient(90deg,transparent_0%,rgb(var(--ink)/0.045)_50%,transparent_100%)] bg-[length:200%_100%] bg-no-repeat ${className}`}
    />
  );
}

type IndicatorBox = { left: number; top: number; width: number; height: number };

/**
 * A highlight that slides to the selected button of a group (`aria-pressed="true"`). It measures the button, so
 * options may differ in width and wrap onto several rows. The container must be `relative`; until the first
 * measurement the selected button keeps its own fill, and the slide only starts after it has been placed once.
 */
export function useSlidingIndicator<T extends HTMLElement>(key: string) {
  const ref = useRef<T>(null);
  const [box, setBox] = useState<IndicatorBox | null>(null);
  const [placed, setPlaced] = useState(false);

  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    const measure = () => {
      const el = root.querySelector<HTMLElement>('[aria-pressed="true"], [aria-checked="true"]');
      setBox(el ? { left: el.offsetLeft, top: el.offsetTop, width: el.offsetWidth, height: el.offsetHeight } : null);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(root);
    return () => observer.disconnect();
  }, [key]);

  useEffect(() => {
    if (!box || placed) return;
    const id = window.requestAnimationFrame(() => setPlaced(true));
    return () => window.cancelAnimationFrame(id);
  }, [box, placed]);

  const indicator = (className: string) =>
    box ? (
      <span
        aria-hidden="true"
        className={cx("pointer-events-none absolute", placed && "transition-[left,top,width,height] duration-200 ease-out", className)}
        style={box}
      />
    ) : null;
  return { ref, ready: Boolean(box), indicator };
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
  neutral: "rounded-lg border border-border bg-panel text-body",
  info: "rounded-lg border border-border bg-panel text-body",
  ok: "rounded-lg border border-ok/25 bg-ok-soft text-ok",
  warn: "rounded-lg border border-warn/25 bg-warn-soft text-warn",
  err: "rounded-lg border border-err/25 bg-err-soft text-err",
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
      className={cx("flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-3.5 py-2.5 text-sm leading-relaxed", NOTICE_TONES[tone], className)}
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

const BADGE_TONES: Record<Tone, { pill: string; dot: string }> = {
  neutral: { pill: "bg-panel text-body", dot: "bg-secondary" },
  info: { pill: "bg-panel text-body", dot: "bg-secondary" },
  ok: { pill: "bg-ok-soft text-ok", dot: "bg-ok-dot" },
  warn: { pill: "bg-warn-soft text-warn", dot: "bg-warn-dot" },
  err: { pill: "bg-err-soft text-err", dot: "bg-err-dot" },
};

export function Badge({
  tone = "neutral",
  dot = false,
  pulse = false,
  children,
}: {
  tone?: Tone;
  dot?: boolean;
  pulse?: boolean;
  children: React.ReactNode;
}) {
  const t = BADGE_TONES[tone];
  return (
    <span className={`inline-flex min-h-[24px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-xs font-medium ${t.pill}`}>
      {dot && <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${t.dot} ${pulse ? "animate-pulse" : ""}`} />}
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
  const slide = useSlidingIndicator<HTMLDivElement>(`${value}|${options.map((o) => `${o.label}:${o.count ?? ""}`).join(",")}`);
  return (
    <div ref={slide.ref} role="group" aria-label={label} className={cx("relative flex", fill ? "flex-nowrap gap-1" : "flex-wrap gap-1.5", className)}>
      {slide.indicator(`rounded-md ${chipOnCls}`)}
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(o.value)}
            className={cx(
              "relative inline-flex min-h-[28px] items-center gap-1.5 whitespace-nowrap rounded-md transition-colors",
              coarseTallCls,
              fill ? "flex-auto justify-center px-1.5 text-xs" : "px-2.5 text-sm",
              active
                ? cx("font-medium text-ink", !slide.ready && chipOnCls)
                : "text-secondary hover:bg-ink/[0.04] hover:text-ink dark:hover:bg-ink/[0.07]"
            )}
          >
            {o.label}
            {o.count !== undefined && (
              <span className={cx("tabular-nums text-xs", active ? "text-accent" : "text-secondary")}>{o.count}</span>
            )}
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
  icon,
  className = "",
}: {
  title: string;
  body?: React.ReactNode;
  action?: React.ReactNode;
  icon?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("flex flex-col items-center gap-2 rounded-lg bg-panel px-6 py-10 text-center", className)}>
      {icon && <div className="mb-1 flex h-10 w-10 items-center justify-center rounded-full bg-surface text-ink ring-1 ring-border">{icon}</div>}
      <p className="text-base font-medium text-ink">{title}</p>
      {body && <div className="max-w-md text-sm leading-relaxed text-secondary">{body}</div>}
      {action && <div className="mt-2 flex flex-wrap justify-center gap-2">{action}</div>}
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
        className={cx("inline-flex min-h-[32px] cursor-pointer list-none items-center gap-1.5 px-1 text-sm text-secondary transition-colors hover:text-ink [&::-webkit-details-marker]:hidden", coarseTallCls)}
      >
        {summary}
        <Icon name="chevron-down" className="h-3.5 w-3.5 transition-transform group-open:rotate-180" />
      </summary>
      {/* Replays each time the section opens, since the content goes from hidden to shown. */}
      <div className="mt-2 animate-fade-in">{children}</div>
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
 * Two or three mutually exclusive options on a grey track (Quick/Deep, the theme, Upload/Paste): a radio group whose
 * chosen option sits on a raised tile that slides to the next choice. The arrow keys move the choice, as in any radio
 * group, and only the chosen option is a Tab stop. Options are 44px tall on touch screens, and icon options 44px wide.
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
  const slide = useSlidingIndicator<HTMLDivElement>(`${value}|${options.map((o) => o.label).join(",")}`);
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
    <div ref={slide.ref} role="radiogroup" aria-label={label} className={cx("relative inline-flex", segmentTrackCls, className)}>
      {slide.indicator(cx("rounded", selectedCls))}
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
              "relative inline-flex min-h-[28px] items-center justify-center rounded text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
              coarseTallCls,
              o.icon ? "w-9 [@media(pointer:coarse)]:w-11" : "px-2.5",
              on ? cx("text-ink", !slide.ready && selectedCls) : "text-secondary hover:text-ink",
            )}
          >
            {o.icon ? <Icon name={o.icon} className="h-[15px] w-[15px]" /> : o.label}
          </button>
        );
      })}
    </div>
  );
}
