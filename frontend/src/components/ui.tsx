"use client";

import React, { useEffect, useId, useRef, useState } from "react";
import { Icon } from "@/components/Icon";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

/*
 * Control rules (keep every control on these, never restyle one at the call site):
 *   Height  32px default, 28px small. Controls that share a row share a height.
 *   Shape   3px corners (`rounded-md`) on buttons, fields and chips, 2px (`rounded-sm`) on the options inside a
 *           control's track; only status badges are pills.
 *   Fill    primary is solid near-black (near-white in dark); secondary is a soft grey tile with no edge that
 *           deepens on hover; ghost has no fill until hovered. Only fields (and cards) carry an edge, so an
 *           outline always means "type here".
 *   Off     a disabled primary turns flat grey so it can't be mistaken for a secondary button; other
 *           disabled controls fade to half strength. Disabled controls don't react to hover.
 *   Busy    a button that is disabled because its own action is running (it holds a <Spinner />) keeps its
 *           normal fill and shows a progress cursor: grey and faded mean "not available", never "working".
 *   Text    14px at weight 450; small controls 13px.
 */
// A slight press (scale 0.98) on click; disabled controls don't move. The `[&:disabled:has([data-spinner])]`
// classes match a disabled button that holds a <Spinner />, meaning its own action is in flight. They are written
// out in full because Tailwind only generates classes it can read as literal text.
const btnBase =
  "inline-flex shrink-0 select-none items-center justify-center rounded-md font-medium transition-[color,background-color,box-shadow,transform] duration-100 ease-out active:scale-[0.98] disabled:cursor-not-allowed disabled:scale-100 [&:disabled:has([data-spinner])]:cursor-progress [&:disabled:has([data-spinner])]:opacity-100";
/** On touch screens (a coarse pointer), makes a control at least 44px tall; mouse and trackpad sizes are unchanged. */
export const coarseTallCls = "[@media(pointer:coarse)]:min-h-11";
/** The same for a square icon-only control: 44 by 44 on touch screens. */
export const coarseSquareCls = "[@media(pointer:coarse)]:h-11 [@media(pointer:coarse)]:w-11";
const btnMd = `min-h-[32px] ${coarseTallCls} gap-1.5 px-3 text-base`;
const btnSmSize = `min-h-[28px] ${coarseTallCls} gap-1.5 px-2.5 text-sm`;
const solid =
  "bg-accent text-on-accent hover:bg-accent-hover active:bg-accent disabled:bg-ink/[0.12] disabled:text-ink/45 disabled:hover:bg-ink/[0.12] [&:disabled:has([data-spinner])]:bg-accent [&:disabled:has([data-spinner])]:text-on-accent";
/** Fill and hover shared by secondary buttons, suggestion chips, icon buttons and filter-bar selects: no edge. */
const tonalFill = "bg-ink/[0.06] hover:bg-ink/[0.1] dark:bg-ink/[0.1] dark:hover:bg-ink/[0.15]";
/** Cancels the hover of the tonal fill on a disabled control. */
const tonalOff = "disabled:opacity-50 disabled:hover:bg-ink/[0.06] dark:disabled:hover:bg-ink/[0.1]";
export const tonalCls = `${tonalFill} ${tonalOff}`;
const tonal = `${tonalCls} text-ink`;
/** A whole card that is one button (a source in the connector catalogue): the cards' own hairline, darker on hover. */
export const outlineCls = "bg-surface ring-1 ring-inset ring-border hover:ring-ink/30";
const quietFill =
  "hover:bg-ink/[0.07] disabled:opacity-50 disabled:hover:bg-transparent dark:hover:bg-ink/[0.1] dark:disabled:hover:bg-transparent";
const quiet = `text-ink ${quietFill}`;

/** A suggested question or other tappable chip whose label may wrap: filled like a secondary button. */
export const chipBtnCls = `${tonalCls} inline-flex min-h-[32px] ${coarseTallCls} items-center rounded-md px-2.5 py-1.5 text-left text-base text-ink transition-[color,background-color,box-shadow,transform] duration-100 ease-out active:scale-[0.98] disabled:cursor-not-allowed disabled:scale-100`;
/** The pressed chip in a row of `chipBtnCls` chips (the landing page's example questions): inverted, so the one in force is unmistakable. */
export const chipBtnOnCls = "!bg-ink !text-canvas";
/**
 * Widens a small control's touch area to 44px with an invisible edge, without changing how it looks. The control
 * needs about 6px of free space around it, or the widened areas of neighbours overlap.
 */
export const touchAreaCls = "relative before:absolute before:-inset-1.5 before:content-['']";
/** A 28px icon-only button with no edge: dismiss, clear. Always give it an aria-label. */
const iconBtnBase = `inline-flex h-7 w-7 ${coarseSquareCls} shrink-0 items-center justify-center rounded-md text-secondary transition-colors hover:bg-ink/[0.07] dark:hover:bg-ink/[0.1]`;
export const iconBtnCls = `${iconBtnBase} hover:text-ink`;
/** The same icon button for an action that deletes something: it turns red on hover. */
export const iconBtnDangerCls = `${iconBtnBase} hover:text-err`;
const textBtnBase = `inline-flex min-h-[28px] ${coarseTallCls} cursor-pointer items-center rounded-sm text-secondary underline decoration-border-strong underline-offset-4 transition-colors hover:text-ink hover:decoration-ink`;
/** A small underlined text action under a chart or table ("Show data", "View source query"). */
export const textBtnCls = `${textBtnBase} text-xs`;
/** The same text action at 13px, beside a toolbar or inside a form ("Show formulas"). */
export const textBtnLgCls = `${textBtnBase} text-sm`;

/** The selected option of a segmented control: a raised white tile on the grey track, lifted by a soft shadow. */
export const selectedCls = "bg-surface shadow-segment dark:bg-ink/[0.16] dark:shadow-none";
/** The selected chip in a row of filter chips: a plain tint, about twice the hover's. */
const chipOnCls = "bg-ink/[0.08] dark:bg-ink/[0.14]";
/**
 * Track behind a segmented control (theme, Quick/Deep). The options inside use `selectedCls` when on.
 * Keep the fill at 5%: the unselected labels are secondary text, which only clears 4.5:1 on washes this light.
 */
export const segmentTrackCls = "rounded-md bg-ink/[0.05] p-0.5 dark:bg-ink/[0.08]";
/**
 * The current row of a navigation list (sidebar pages, question history): a plain tint, clearly stronger than the
 * hover tint, with a heavier label added at the call site. No accent bar or coloured edge. Keep the fill at 7%:
 * history rows carry secondary text, which only clears 4.5:1 on washes this light.
 */
export const navActiveCls = "bg-ink/[0.07] text-ink dark:bg-ink/[0.14]";
/** Hover of a navigation row that isn't current: about half the strength of the current row. */
export const navIdleCls = "hover:bg-ink/[0.04] dark:hover:bg-ink/[0.07]";
/** Edge of a menu, listbox or other floating panel. */
export const popoverCls = "rounded-lg border border-ink/20 bg-popover shadow-pop";
/** Surface of a centred dialog. */
export const dialogCls = "rounded-xl border border-ink/20 bg-popover shadow-pop";
/** Backdrop behind a dialog or drawer. */
export const overlayCls =
  "fixed inset-0 z-50 bg-black/45 data-[state=closed]:animate-fade-out data-[state=open]:animate-fade-in dark:bg-black/65";

export const btn = {
  primary: `${btnBase} ${btnMd} ${solid}`,
  secondary: `${btnBase} ${btnMd} ${tonal}`,
  ghost: `${btnBase} ${btnMd} ${quiet}`,
  /** The first, reversible step of a destructive action ("Remove key"): a ghost button in red. */
  ghostDanger: `${btnBase} ${btnMd} text-err ${quietFill}`,
  /** Square icon-only button at the default height. */
  icon: `${btnBase} h-8 w-8 ${coarseSquareCls} ${tonal}`,
  /** The square icon button for an action that deletes something (the trash icon): its tint and icon turn red on hover. */
  iconDanger: `${btnBase} h-8 w-8 ${coarseSquareCls} bg-ink/[0.06] text-ink hover:bg-err/10 hover:text-err dark:bg-ink/[0.1] dark:hover:bg-err/20 ${tonalOff}`,
  link: `inline-flex min-h-[32px] ${coarseTallCls} items-center gap-1.5 px-1 text-sm font-medium text-ink underline decoration-border-strong underline-offset-4 hover:decoration-ink`,
};

export const btnSm = {
  primary: `${btnBase} ${btnSmSize} ${solid}`,
  secondary: `${btnBase} ${btnSmSize} ${tonal}`,
  ghost: `${btnBase} ${btnSmSize} ${quiet}`,
  /** A ghost button in body text, for in-page links that shouldn't read as a row of buttons. */
  ghostMuted: `${btnBase} ${btnSmSize} text-body hover:text-ink ${quietFill}`,
  /** Square icon-only button at the small height, beside a dense select or small buttons. */
  icon: `${btnBase} h-7 w-7 ${coarseSquareCls} ${tonal}`,
};

/** Large buttons for the landing page's calls to action: 40px, and 44px on phones for thumbs. */
const btnLgSize = "min-h-[44px] gap-2 px-5 text-md sm:min-h-[40px]";
export const btnLg = {
  primary: `${btnBase} ${btnLgSize} ${solid}`,
  secondary: `${btnBase} ${btnLgSize} ${tonal}`,
  /**
   * On the landing page's one inverted (ink) band the fills swap: solid paper, and a faint paper tint. In dark mode that
   * band is a raised surface rather than a near-white slab, so these fall back to the usual primary and secondary.
   */
  onInk: `${btnBase} ${btnLgSize} bg-canvas text-ink hover:bg-canvas/85 dark:bg-accent dark:text-on-accent dark:hover:bg-accent-hover`,
  onInkSecondary: `${btnBase} ${btnLgSize} bg-canvas/[0.12] text-canvas hover:bg-canvas/20 dark:bg-ink/[0.1] dark:text-ink dark:hover:bg-ink/[0.15]`,
};

/** Confirms a destructive action: solid red, so it never reads as the safe choice next to Cancel. */
export const dangerConfirmBtnCls = `${btnBase} ${btnMd} bg-err text-surface hover:bg-err/90 disabled:opacity-50 disabled:hover:bg-err`;

export const inputBaseCls =
  "w-full rounded-md border border-border-strong bg-surface px-2.5 text-[16px] sm:text-base text-ink placeholder:font-sans placeholder:normal-case placeholder:text-placeholder transition-shadow focus:border-focus focus:outline-none focus:ring-[3px] focus:ring-focus/15 disabled:cursor-not-allowed disabled:opacity-60 aria-[invalid=true]:border-err dark:bg-ink/[0.05]";

/** Default 32px field. */
export const inputCls = `min-h-[32px] ${coarseTallCls} ${inputBaseCls}`;
/** 28px field for filter bars, next to small buttons and chips. */
export const inputSmCls = `min-h-[32px] sm:h-7 sm:min-h-[28px] ${coarseTallCls} ${inputBaseCls}`;

export const cardCls = "rounded-xl border border-border bg-surface";

/** Heading for a card or page section. */
export const sectionTitleCls = "text-md font-semibold leading-snug text-ink";
/** A page's title (PageHeader, the Ask start screen, the 404 and error pages): the display face at 28px, 32px from `sm`. */
export const pageTitleCls = "font-display text-title font-[360] leading-[1.2] text-ink sm:text-title-lg";
/** A large figure read at a glance: a Dashboard card's headline number, a Usage total. */
export const figureCls = "text-figure font-semibold leading-tight tracking-tight text-ink tabular-nums";
/** A small uppercase label over a block ("Limitations", "Evidence", "Query"). */
export const eyebrowCls = "text-xs font-medium uppercase tracking-wide text-secondary";

/** Header row shared by every data table. */
export const tableHeadCls = "bg-panel text-xs text-secondary";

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
      const el = root.querySelector<HTMLElement>('[aria-pressed="true"]');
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
              <span className={cx("tabular-nums text-2xs", active ? "text-accent" : "text-secondary")}>{o.count}</span>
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

/** Collapsible "technical details" block for information most users don't need. */
export function Details({ summary, children, className = "" }: { summary: string; children: React.ReactNode; className?: string }) {
  const id = useId();
  return (
    <details className={cx("group", className)}>
      <summary
        id={id}
        className={cx("inline-flex min-h-[32px] cursor-pointer list-none items-center gap-1.5 px-1 text-sm text-secondary transition-colors hover:text-ink [&::-webkit-details-marker]:hidden", coarseTallCls)}
      >
        <Icon name="chevron-right" className="h-3 w-3 transition-transform group-open:rotate-90" />
        {summary}
      </summary>
      {/* Replays each time the section opens, since the content goes from hidden to shown. */}
      <div className="mt-2 animate-fade-in">{children}</div>
    </details>
  );
}
