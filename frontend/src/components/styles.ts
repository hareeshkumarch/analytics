/**
 * The app's shared class strings, with no "use client": a Server Component that imports a string from a client module
 * gets a reference instead of the string, so its element renders with no classes at all. `ui.tsx` re-exports all of
 * this for client components; a server component (a page, PageHeader) imports from here directly.
 */
import { extendTailwindMerge } from "tailwind-merge";

// tailwind-merge told about this app's own scale steps, so "text-md" reads as a size rather than a colour.
const merge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": [{ text: ["2xs", "md", "figure", "title", "title-lg"] }],
      tracking: [{ tracking: ["heading", "label"] }],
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
 *           control's track and on tags. No pills.
 *   Fill    primary is solid accent blue; secondary is a 1px-bordered ghost on the surface; ghost has no edge until
 *           hovered. No shadows: edges are 1px borders.
 *   Motion  colour and border changes over 150ms only. Nothing scales, slides or fades in.
 *   Off     a disabled primary turns flat grey so it can't be mistaken for a secondary button; other
 *           disabled controls fade to half strength. Disabled controls don't react to hover.
 *   Busy    a button that is disabled because its own action is running (it holds a <Spinner />) keeps its
 *           normal fill and shows a progress cursor: grey and faded mean "not available", never "working".
 *   Text    14px at weight 450; small controls 13px.
 */
// The `[&:disabled:has([data-spinner])]` classes match a disabled button that holds a <Spinner />, meaning its own
// action is in flight. They are written out in full because Tailwind only generates classes it can read as literal text.
const btnBase =
  "inline-flex shrink-0 select-none items-center justify-center rounded-md font-medium transition-colors duration-150 disabled:cursor-not-allowed [&:disabled:has([data-spinner])]:cursor-progress [&:disabled:has([data-spinner])]:opacity-100";
/**
 * The app's side margin, set once on the shell so the top bar and the page share one left edge, and a page that runs to
 * the shell's edges (Ask's history rail) cancels exactly that much.
 */
export const shellXCls = "[--shell-x:1rem] sm:[--shell-x:1.25rem] md:[--shell-x:1.5rem] lg:[--shell-x:2rem]";
export const shellPadCls =
  "md:[--shell-y:1.5rem] px-[var(--shell-x)] pt-5 pb-[calc(5.5rem+env(safe-area-inset-bottom))] sm:pb-6 md:py-[var(--shell-y)]";
/** How wide a page's content runs: most pages stop at 1480px; Settings is one 920px reading column. */
export const pageWidthCls = "max-w-[1480px]";
export const readingWidthCls = "max-w-[920px]";

/** On touch screens (a coarse pointer), makes a control at least 44px tall; mouse and trackpad sizes are unchanged. */
export const coarseTallCls = "[@media(pointer:coarse)]:min-h-11";
/** The same for a square icon-only control: 44 by 44 on touch screens. */
export const coarseSquareCls = "[@media(pointer:coarse)]:h-11 [@media(pointer:coarse)]:w-11";
const btnMd = `min-h-[32px] ${coarseTallCls} gap-1.5 px-3 text-base`;
const btnSmSize = `min-h-[28px] ${coarseTallCls} gap-1.5 px-2.5 text-sm`;
const solid =
  "bg-accent text-on-accent hover:bg-accent-hover active:bg-accent disabled:bg-ink/[0.08] disabled:text-ink/45 disabled:hover:bg-ink/[0.08] [&:disabled:has([data-spinner])]:bg-accent [&:disabled:has([data-spinner])]:text-on-accent";
const edgeFill = "border border-ink/[0.16] bg-surface hover:border-ink/30 hover:bg-panel";
const edgeOff = "disabled:opacity-50 disabled:hover:border-ink/[0.16] disabled:hover:bg-surface";
export const edgeCls = `${edgeFill} ${edgeOff}`;
const edged = `${edgeCls} text-ink`;
const quietFill =
  "hover:bg-ink/[0.05] disabled:opacity-50 disabled:hover:bg-transparent dark:hover:bg-ink/[0.08] dark:disabled:hover:bg-transparent";
const quiet = `text-ink ${quietFill}`;

/** A suggested question or other tappable chip whose label may wrap: edged like a secondary button. */
export const chipBtnCls = `${edgeCls} inline-flex min-h-[32px] ${coarseTallCls} items-center rounded-md px-2.5 py-1.5 text-left text-base text-ink transition-colors duration-150 disabled:cursor-not-allowed`;
/** The pressed chip in a row of `chipBtnCls` chips (the landing page's example answers). */
export const chipBtnOnCls = "!border-accent !bg-accent-soft !text-accent";
/**
 * Icon-only buttons with no edge (dismiss, clear, move), in three sizes: 24px inside a chip, 28px beside a field or in
 * a list, 32px beside default buttons. Every size is 44 by 44 on touch screens. Always give one an aria-label.
 */
const iconBtnShape = `inline-flex ${coarseSquareCls} shrink-0 items-center justify-center rounded-md text-secondary transition-colors duration-150 hover:bg-ink/[0.05] disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent dark:hover:bg-ink/[0.08]`;
export const iconBtnSmCls = `${iconBtnShape} h-6 w-6 hover:text-ink`;
export const iconBtnCls = `${iconBtnShape} h-7 w-7 hover:text-ink`;
export const iconBtnLgCls = `${iconBtnShape} h-8 w-8 hover:text-ink`;
/** The icon buttons for an action that deletes something: they turn red on hover. */
export const iconBtnDangerCls = `${iconBtnShape} h-7 w-7 hover:text-err`;
export const iconBtnSmDangerCls = `${iconBtnShape} h-6 w-6 hover:text-err`;
const textBtnBase = `inline-flex min-h-[28px] ${coarseTallCls} cursor-pointer items-center rounded-sm text-secondary underline decoration-border-strong underline-offset-4 transition-colors duration-150 hover:text-ink hover:decoration-ink`;
/** A small underlined text action under a chart or table ("Show data", "View source query"). */
export const textBtnCls = `${textBtnBase} text-xs`;
/** The same text action at 13px, beside a toolbar or inside a form ("Show formulas"). */
export const textBtnLgCls = `${textBtnBase} text-sm`;

/**
 * The current row of a navigation list (question history, datasets): a 2px accent rule on its left edge over a faint
 * blue tint, with a heavier label added at the call site. Rows carry `border-l-2`; idle rows keep the edge transparent.
 */
export const navActiveCls = "border-accent bg-accent-soft text-ink";
/** Hover of a navigation row that isn't current. */
export const navIdleCls = "border-transparent hover:bg-ink/[0.04] dark:hover:bg-ink/[0.07]";
/** A row in a menu (More, Add model): 14px, a faint tint on hover and focus, 44px tall on touch screens. */
const menuItemBase = `flex w-full items-center gap-2 rounded-sm px-2 py-1.5 ${coarseTallCls} text-left text-base hover:bg-ink/[0.05] focus:bg-ink/[0.05] focus-visible:[outline-offset:-2px] dark:hover:bg-ink/[0.08] dark:focus:bg-ink/[0.08]`;
export const menuItemCls = `${menuItemBase} text-ink`;
/** The menu row for an action that deletes something, in red. */
export const menuItemDangerCls = `${menuItemBase} text-err`;
/** Edge of a menu, listbox or other floating panel: a border, never a shadow. */
export const popoverCls = "rounded-lg border border-ink/20 bg-popover";
/** Surface of a centred dialog. */
export const dialogCls = "rounded-lg border border-ink/20 bg-popover";
/** Backdrop behind a dialog or drawer. */
export const overlayCls = "fixed inset-0 z-50 bg-black/40 dark:bg-black/65";

export const btn = {
  primary: `${btnBase} ${btnMd} ${solid}`,
  secondary: `${btnBase} ${btnMd} ${edged}`,
  ghost: `${btnBase} ${btnMd} ${quiet}`,
  /** The first, reversible step of a destructive action ("Remove key"): a ghost button in red. */
  ghostDanger: `${btnBase} ${btnMd} text-err ${quietFill}`,
  /** Square icon-only button at the default height. */
  icon: `${btnBase} h-8 w-8 ${coarseSquareCls} ${edged}`,
  /** The square icon button for an action that deletes something (the trash icon): its edge and icon turn red on hover. */
  iconDanger: `${btnBase} h-8 w-8 ${coarseSquareCls} border border-ink/[0.16] bg-surface text-ink hover:border-err/40 hover:bg-err-soft hover:text-err ${edgeOff}`,
  link: `inline-flex min-h-[32px] ${coarseTallCls} items-center gap-1.5 px-1 text-sm font-medium text-ink underline decoration-border-strong underline-offset-4 hover:decoration-ink`,
};

export const btnSm = {
  primary: `${btnBase} ${btnSmSize} ${solid}`,
  secondary: `${btnBase} ${btnSmSize} ${edged}`,
  ghost: `${btnBase} ${btnSmSize} ${quiet}`,
  /** A ghost button in body text, for in-page links that shouldn't read as a row of buttons. */
  ghostMuted: `${btnBase} ${btnSmSize} text-body hover:text-ink ${quietFill}`,
  /** Square icon-only button at the small height, beside a dense select or small buttons. */
  icon: `${btnBase} h-7 w-7 ${coarseSquareCls} ${edged}`,
};

/** Large buttons for the landing page's calls to action: 40px, and 44px on phones for thumbs. */
const btnLgSize = "min-h-[44px] gap-2 px-4 text-md sm:min-h-[40px]";
export const btnLg = {
  primary: `${btnBase} ${btnLgSize} ${solid}`,
  secondary: `${btnBase} ${btnLgSize} ${edged}`,
};

/** Confirms a destructive action: solid red, so it never reads as the safe choice next to Cancel. */
export const dangerConfirmBtnCls = `${btnBase} ${btnMd} bg-err text-surface hover:bg-err/90 disabled:opacity-50 disabled:hover:bg-err`;

const inputBaseCls =
  "w-full rounded-md border border-border-strong bg-surface px-2.5 text-[16px] sm:text-base text-ink placeholder:font-sans placeholder:normal-case placeholder:text-placeholder transition-colors duration-150 focus:border-focus focus:outline-none focus:ring-1 focus:ring-focus disabled:cursor-not-allowed disabled:opacity-60 aria-[invalid=true]:border-err dark:bg-ink/[0.03]";

/** Default 32px field. */
export const inputCls = `min-h-[32px] ${coarseTallCls} ${inputBaseCls}`;
/** 28px field for filter bars, next to small buttons and chips. */
export const inputSmCls = `min-h-[32px] sm:h-7 sm:min-h-[28px] ${coarseTallCls} ${inputBaseCls}`;

export const cardCls = "rounded-lg border border-border bg-surface";

/** Heading for a card or page section. */
export const sectionTitleCls = "text-md font-semibold leading-snug tracking-[-0.01em] text-ink";
/** A page's title (PageHeader, the Ask start screen, the 404 and error pages): 24px, 28px from `sm`, tight. */
export const pageTitleCls = "text-title font-semibold tracking-heading text-ink sm:text-title-lg";
export const leadCls = "max-w-prose text-md leading-[1.6] text-body";
/** A large figure read at a glance: a Dashboard card's headline number, a Usage total. */
export const figureCls = "font-mono text-figure font-medium tracking-[-0.03em] text-ink tabular-nums";
/** A small uppercase mono label over a block ("Limitations", "Evidence", "Query"). */
export const eyebrowCls = "font-mono text-2xs font-medium uppercase tracking-label text-secondary";

/** Header row shared by every data table. */
export const tableHeadCls = "bg-panel text-xs text-secondary";
