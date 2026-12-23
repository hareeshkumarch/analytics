import { extendTailwindMerge } from "tailwind-merge";

const merge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": [{ text: ["2xs", "md", "figure", "title", "title-lg"] }],
      shadow: [{ shadow: ["composer", "composer-focus", "pop", "segment"] }],
    },
  },
});

export function cx(...parts: (string | false | null | undefined)[]): string {
  return merge(parts.filter(Boolean).join(" "));
}

const btnBase =
  "inline-flex shrink-0 select-none items-center justify-center rounded-md font-medium transition-[color,background-color,box-shadow,transform] duration-100 ease-out active:scale-[0.98] disabled:cursor-not-allowed disabled:scale-100 [&:disabled:has([data-spinner])]:cursor-progress [&:disabled:has([data-spinner])]:opacity-100";
export const shellPadCls =
  "[--shell-x:1rem] sm:[--shell-x:1.25rem] md:[--shell-x:1.5rem] md:[--shell-y:2rem] lg:[--shell-x:2rem] px-[var(--shell-x)] pt-6 pb-[calc(5.5rem+env(safe-area-inset-bottom))] sm:pb-6 md:py-[var(--shell-y)]";
export const pageWidthCls = "max-w-[1480px]";
export const readingWidthCls = "max-w-[920px]";

export const coarseTallCls = "[@media(pointer:coarse)]:min-h-11";
export const coarseSquareCls = "[@media(pointer:coarse)]:h-11 [@media(pointer:coarse)]:w-11";
const btnMd = `min-h-[32px] ${coarseTallCls} gap-1.5 px-3 text-base`;
const btnSmSize = `min-h-[28px] ${coarseTallCls} gap-1.5 px-2.5 text-sm`;
const solid =
  "bg-accent text-on-accent hover:bg-accent-hover active:bg-accent disabled:bg-ink/[0.12] disabled:text-ink/45 disabled:hover:bg-ink/[0.12] [&:disabled:has([data-spinner])]:bg-accent [&:disabled:has([data-spinner])]:text-on-accent";
const tonalFill = "bg-ink/[0.06] hover:bg-ink/[0.1] dark:bg-ink/[0.1] dark:hover:bg-ink/[0.15]";
const tonalOff = "disabled:opacity-50 disabled:hover:bg-ink/[0.06] dark:disabled:hover:bg-ink/[0.1]";
export const tonalCls = `${tonalFill} ${tonalOff}`;
const tonal = `${tonalCls} text-ink`;
export const outlineCls = "bg-surface ring-1 ring-inset ring-border hover:ring-ink/30";
const quietFill =
  "hover:bg-ink/[0.07] disabled:opacity-50 disabled:hover:bg-transparent dark:hover:bg-ink/[0.1] dark:disabled:hover:bg-transparent";
const quiet = `text-ink ${quietFill}`;

export const chipBtnCls = `${tonalCls} inline-flex min-h-[32px] ${coarseTallCls} items-center rounded-md px-2.5 py-1.5 text-left text-base text-ink transition-[color,background-color,box-shadow,transform] duration-100 ease-out active:scale-[0.98] disabled:cursor-not-allowed disabled:scale-100`;
export const chipBtnOnCls = "!bg-ink !text-canvas";
const iconBtnShape = `inline-flex ${coarseSquareCls} shrink-0 items-center justify-center rounded-md text-secondary transition-colors hover:bg-ink/[0.07] disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent dark:hover:bg-ink/[0.1]`;
export const iconBtnSmCls = `${iconBtnShape} h-6 w-6 hover:text-ink`;
export const iconBtnCls = `${iconBtnShape} h-7 w-7 hover:text-ink`;
export const iconBtnLgCls = `${iconBtnShape} h-8 w-8 hover:text-ink`;
export const iconBtnDangerCls = `${iconBtnShape} h-7 w-7 hover:text-err`;
export const iconBtnSmDangerCls = `${iconBtnShape} h-6 w-6 hover:text-err`;
const textBtnBase = `inline-flex min-h-[28px] ${coarseTallCls} cursor-pointer items-center rounded-sm text-secondary underline decoration-border-strong underline-offset-4 transition-colors hover:text-ink hover:decoration-ink`;
export const textBtnCls = `${textBtnBase} text-xs`;
export const textBtnLgCls = `${textBtnBase} text-sm`;

export const selectedCls = "bg-surface shadow-segment dark:bg-ink/[0.16] dark:shadow-none";
export const chipOnCls = "bg-ink/[0.08] dark:bg-ink/[0.14]";
export const segmentTrackCls = "rounded-md bg-ink/[0.05] p-0.5 dark:bg-ink/[0.08]";
export const navActiveCls = "bg-surface text-ink ring-1 ring-inset ring-border dark:bg-ink/[0.1] dark:ring-ink/[0.12]";
export const navIdleCls = "hover:bg-ink/[0.04] dark:hover:bg-ink/[0.07]";
const menuItemBase = `flex w-full items-center gap-2 rounded-sm px-2 py-1.5 ${coarseTallCls} text-left text-base hover:bg-ink/[0.07] focus:bg-ink/[0.07] focus-visible:[outline-offset:-2px] dark:hover:bg-ink/[0.1] dark:focus:bg-ink/[0.1]`;
export const menuItemCls = `${menuItemBase} text-ink`;
export const menuItemDangerCls = `${menuItemBase} text-err`;
export const popoverCls = "rounded-lg border border-ink/20 bg-popover shadow-pop";
export const dialogCls = "rounded-xl border border-ink/20 bg-popover shadow-pop";
export const overlayCls =
  "fixed inset-0 z-50 bg-black/45 data-[state=closed]:animate-fade-out data-[state=open]:animate-fade-in dark:bg-black/65";

export const btn = {
  primary: `${btnBase} ${btnMd} ${solid}`,
  secondary: `${btnBase} ${btnMd} ${tonal}`,
  ghost: `${btnBase} ${btnMd} ${quiet}`,
  ghostDanger: `${btnBase} ${btnMd} text-err ${quietFill}`,
  icon: `${btnBase} h-8 w-8 ${coarseSquareCls} ${tonal}`,
  iconDanger: `${btnBase} h-8 w-8 ${coarseSquareCls} bg-ink/[0.06] text-ink hover:bg-err/10 hover:text-err dark:bg-ink/[0.1] dark:hover:bg-err/20 ${tonalOff}`,
  link: `inline-flex min-h-[32px] ${coarseTallCls} items-center gap-1.5 px-1 text-sm font-medium text-ink underline decoration-border-strong underline-offset-4 hover:decoration-ink`,
};

export const btnSm = {
  primary: `${btnBase} ${btnSmSize} ${solid}`,
  secondary: `${btnBase} ${btnSmSize} ${tonal}`,
  ghost: `${btnBase} ${btnSmSize} ${quiet}`,
  ghostMuted: `${btnBase} ${btnSmSize} text-body hover:text-ink ${quietFill}`,
  icon: `${btnBase} h-7 w-7 ${coarseSquareCls} ${tonal}`,
};

const btnLgSize = "min-h-[44px] gap-2 px-5 text-md sm:min-h-[40px]";
export const btnLg = {
  primary: `${btnBase} ${btnLgSize} ${solid}`,
  secondary: `${btnBase} ${btnLgSize} ${tonal}`,
  onInk: `${btnBase} ${btnLgSize} bg-canvas text-ink hover:bg-canvas/85 dark:bg-accent dark:text-on-accent dark:hover:bg-accent-hover`,
  onInkSecondary: `${btnBase} ${btnLgSize} bg-canvas/[0.12] text-canvas hover:bg-canvas/20 dark:bg-ink/[0.1] dark:text-ink dark:hover:bg-ink/[0.15]`,
};

export const dangerConfirmBtnCls = `${btnBase} ${btnMd} bg-err text-surface hover:bg-err/90 disabled:opacity-50 disabled:hover:bg-err`;

const inputBaseCls =
  "w-full rounded-md border border-border-strong bg-surface px-2.5 text-[16px] sm:text-base text-ink placeholder:font-sans placeholder:normal-case placeholder:text-placeholder transition-shadow focus:border-focus focus:outline-none focus:ring-1 focus:ring-focus disabled:cursor-not-allowed disabled:opacity-60 aria-[invalid=true]:border-err dark:bg-ink/[0.05]";

export const inputCls = `min-h-[32px] ${coarseTallCls} ${inputBaseCls}`;
export const inputSmCls = `min-h-[32px] sm:h-7 sm:min-h-[28px] ${coarseTallCls} ${inputBaseCls}`;

export const cardCls = "rounded-xl border border-border bg-surface";

export const sectionTitleCls = "text-md font-semibold leading-snug text-ink";
export const pageTitleCls = "text-title font-[650] leading-[1.08] tracking-[-0.032em] text-ink [text-wrap:balance] sm:text-title-lg";
export const monoLabelCls = "font-mono text-2xs uppercase tracking-[0.16em] text-secondary";
export const figureCls = "text-figure font-semibold leading-tight tracking-tight text-ink tabular-nums";
export const eyebrowCls = "text-xs font-medium uppercase tracking-wide text-secondary";

export const tableHeadCls = "bg-panel text-xs text-secondary";
