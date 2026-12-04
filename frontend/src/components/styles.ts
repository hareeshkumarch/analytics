/**
 * The app's shared class strings, with no "use client": a Server Component that imports a string from a client module
 * gets a reference instead of the string, so its element renders with no classes at all. `ui.tsx` re-exports all of
 * this for client components; a server component (a page, PageHeader) imports from here directly.
 */
import { extendTailwindMerge } from "tailwind-merge";

// tailwind-merge told about this app's own scale steps and shadows, so "text-md" reads as a size rather than a colour.
const merge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": [{ text: ["2xs", "md", "figure", "title", "title-lg"] }],
      shadow: [{ shadow: ["composer", "composer-focus", "pop", "segment"] }],
    },
  },
});

/**
 * Joins class names. When two set the same thing, the later one wins ("text-xs" passed after a variant's "text-sm"),
 * whatever order Tailwind happens to emit them in.
 */
export function cx(...parts: (string | false | null | undefined)[]): string {
  return merge(parts.filter(Boolean).join(" "));
}

/*
 * Control rules (keep every control on these; restyle one at the call site only through `cx`, never by joining strings):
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
/**
 * The page's padding inside the app shell, kept in variables so a page that runs to the shell's edges (Ask's history
 * rail) cancels exactly that much: `--shell-x` at each side, `--shell-y` above and below from 768px.
 */
export const shellPadCls =
  "[--shell-x:1rem] sm:[--shell-x:1.25rem] md:[--shell-x:1.5rem] md:[--shell-y:2rem] lg:[--shell-x:2rem] px-[var(--shell-x)] pt-6 pb-[calc(5.5rem+env(safe-area-inset-bottom))] sm:pb-6 md:py-[var(--shell-y)]";
/** How wide a page's content runs: most pages stop at 1480px; Settings is one 920px reading column. */
export const pageWidthCls = "max-w-[1480px]";
export const readingWidthCls = "max-w-[920px]";

/** The dot of anything still in progress (queued, working, updating): grey and pulsing; amber is kept for "needs a look". */
export const busyDotCls = "animate-pulse bg-secondary";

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
 * Icon-only buttons with no edge (dismiss, clear, move), in three sizes: 24px inside a chip, 28px beside a field or in
 * a list, 32px beside default buttons. Every size is 44 by 44 on touch screens. Always give one an aria-label.
 */
const iconBtnShape = `inline-flex ${coarseSquareCls} shrink-0 items-center justify-center rounded-md text-secondary transition-colors hover:bg-ink/[0.07] disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent dark:hover:bg-ink/[0.1]`;
export const iconBtnSmCls = `${iconBtnShape} h-6 w-6 hover:text-ink`;
export const iconBtnCls = `${iconBtnShape} h-7 w-7 hover:text-ink`;
export const iconBtnLgCls = `${iconBtnShape} h-8 w-8 hover:text-ink`;
/** The icon buttons for an action that deletes something: they turn red on hover. */
export const iconBtnDangerCls = `${iconBtnShape} h-7 w-7 hover:text-err`;
export const iconBtnSmDangerCls = `${iconBtnShape} h-6 w-6 hover:text-err`;
const textBtnBase = `inline-flex min-h-[28px] ${coarseTallCls} cursor-pointer items-center rounded-sm text-secondary underline decoration-border-strong underline-offset-4 transition-colors hover:text-ink hover:decoration-ink`;
/** A small underlined text action under a chart or table ("Show data", "View source query"). */
export const textBtnCls = `${textBtnBase} text-xs`;
/** The same text action at 13px, beside a toolbar or inside a form ("Show formulas"). */
export const textBtnLgCls = `${textBtnBase} text-sm`;

/** The selected option of a segmented control: a raised white tile on the grey track, lifted by a soft shadow. */
export const selectedCls = "bg-surface shadow-segment dark:bg-ink/[0.16] dark:shadow-none";
/** The selected chip in a row of filter chips: a plain tint, about twice the hover's. */
export const chipOnCls = "bg-ink/[0.08] dark:bg-ink/[0.14]";
/**
 * Track behind a segmented control (theme, Quick/Deep). The options inside use `selectedCls` when on.
 * Keep the fill at 5%: the unselected labels are secondary text, which only clears 4.5:1 on washes this light.
 */
export const segmentTrackCls = "rounded-md bg-ink/[0.05] p-0.5 dark:bg-ink/[0.08]";
/**
 * The current row of a navigation list (sidebar pages, question history, datasets): a white tile lifted like a
 * selected segment, with a heavier label added at the call site. A darker tint would be easier to miss, and the
 * secondary text in history rows falls under 4.5:1 on any wash stronger than 7%. No accent bar or coloured edge.
 */
export const navActiveCls = "bg-surface text-ink shadow-segment dark:bg-ink/[0.14] dark:shadow-none";
/** Hover of a navigation row that isn't current: about half the strength of the current row. */
export const navIdleCls = "hover:bg-ink/[0.04] dark:hover:bg-ink/[0.07]";
/** A row in a menu (More, Add model): 14px, a faint tint on hover and focus, 44px tall on touch screens. */
const menuItemBase = `flex w-full items-center gap-2 rounded-sm px-2 py-1.5 ${coarseTallCls} text-left text-base hover:bg-ink/[0.07] focus:bg-ink/[0.07] focus-visible:[outline-offset:-2px] dark:hover:bg-ink/[0.1] dark:focus:bg-ink/[0.1]`;
export const menuItemCls = `${menuItemBase} text-ink`;
/** The menu row for an action that deletes something, in red. */
export const menuItemDangerCls = `${menuItemBase} text-err`;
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

const inputBaseCls =
  "w-full rounded-md border border-border-strong bg-surface px-2.5 text-[16px] sm:text-base text-ink placeholder:font-sans placeholder:normal-case placeholder:text-placeholder transition-shadow focus:border-focus focus:outline-none focus:ring-1 focus:ring-focus disabled:cursor-not-allowed disabled:opacity-60 aria-[invalid=true]:border-err dark:bg-ink/[0.05]";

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
