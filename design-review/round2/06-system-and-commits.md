# 06 — Design system and the fix commits (round 2)

Scope: `frontend/src`, `frontend/tailwind.config.ts` and `docs/design.md` at `99ca417`, compared with round 1 (`design-review/06-system-and-commits.md`, written at `7ad264e`). I read every frontend and docs diff in `3f9dbe7 … 99ca417`. `903fa13`, `4488d7c` and `4827cec` only add review files and are ignored.

How I checked:
- **Static scan of every `className`.** A TypeScript-AST script resolved all `className` expressions in `src` through `cx()`, template literals, local constants and the shared tokens in `ui.tsx`. It reported every pair of classes from different sources that set the same CSS property under the same variant, and used the built stylesheet to work out which one wins.
- **Measurements in the running build.** Playwright on the build at `:3000`, with the round-2 mock: computed colours, sizes, outlines and widths at 1440 and 1920 px; a 390 px phone with and without touch; an 834 px touch tablet.
- **A scratch build** (a copy in my scratchpad, not the repo) with one extra Server Component page, to test the round-1 "404" mechanism.
- **Screenshots.** I cross-checked against `design-review/round2/shots/` and zoomed crops where it mattered.

Severity as in round 1: **High** = looks broken or blocks a task; **Medium** = clearly below a polished product's bar; **Low** = polish.

---

## Scorecard

| | High | Medium | Low | Total open |
|---|---|---|---|---|
| Round 1 (12 findings) | 2 | 6 | 4 | 12 |
| Round 2 (round-1 leftovers + new) | **0** | **3** | **11** | 14 |

Of the round-1 findings: **5 Fixed** (1, 2, 3, 5, 7), **6 Partly fixed** (4, 6, 9, 10, 11, 12), **1 No longer applies** (8), **0 Not fixed**.

**Overall impression:** this round did the hard, central work. There are now real danger and muted variants, one type scale that every app page stays on (9 rendered sizes, all tokens), one figure style, one wordmark, one chart theme hook, touch sizes built into `ui.tsx`, and docs that match the code again. What is left sits where code still lives outside `ui.tsx`: three segmented controls, three menu-row builds, two disclosure idioms, and local buttons that the new 44px rule doesn't reach. The one real regression is in the new stacked-table mode, which leaves invisible sort buttons in the Tab order.

---

## Part A — The fix commits, one by one

| Commit | Did it fix what it says? | Regressions, churn, dead code |
|---|---|---|
| `3f9dbe7` broken-looking items | **Yes, all six that are in my area, measured:** "Remove key" `#A42528` (was `#111`); "Delete answer…" `#A42528` at rest; Settings jump links `#57534E` at 13px; "Show formulas" 13px (was 12); 404 "Go to Ask" is a 32px ink-filled button; the dataset `<h3>` is focused with `outline: none`. The variants are well shaped: `quiet` was split into `quietFill` + colour, so `btn.ghostDanger` and `btnSm.ghostMuted` add a colour without fighting one. The danger menu item became `ITEM_DANGER_CLS` instead of an override. | **Shortcut on the 404:** it made `not-found.tsx` a client component instead of moving the class tokens out of the `"use client"` module. The bug's mechanism is still there (new finding N5). No visual regressions found. |
| `43c328d` rename and logo | Yes. No "Ledgerline" or "ledger" left in `frontend/src` or `docs/design.md`. Storage keys are renamed (a saved theme resets once). | The new `LogoMark` keeps the old tile geometry (`rx="8"` on a 32 box), so round-1 note 10.4 stands unchanged. |
| `8b29b21` workspaces out, quieter hover | Yes, and cleanly. `WorkspaceSwitcher.tsx` is deleted, and with it the inline `<svg>` plus and the 13px menu rows that round 1 flagged (findings 6 and 12). The store has no leftover workspace state. The hover rule is written into `design.md`, and the citation chip and `btn.frame` follow it. | **Churn:** the landing cloud's hint text is rewritten here and then deleted in `99ca417`. |
| `b772738` trust | In my area: the 32px Ask headline figure is gone, which removes one of the three "headline figure" sizes from round-1 finding 5. `ClarificationReply` reuses the composer's own `composerCardCls`/`sendBtnCls` instead of copying them, which is good. | **Dead export:** it removed the last outside user of `inputBaseCls`, which is now exported but only used inside `ui.tsx`. |
| `86d7926` layout | **Settings field widths are fixed:** Prefer, Spending limit and Time zone now all end at x=698 (round 1: 698/693/657). The "Show models" links use `btnSm.ghostMuted` instead of a call-site recolour, so the new variant is used consistently. Provider key buttons share `min-w-[96px]`. | **Hidden coupling:** the Ask rail is made flush with `xl:-my-8 xl:-ml-8` (`AskView.tsx:1125`), which only works because `AppShell` pads `main` with `md:py-8 lg:px-8` (`AppShell.tsx:299`). The shell also special-cases `pathname !== "/ask"` (`AppShell.tsx:303`) (N9). **Churn:** this is the fourth structure for the Settings Answers card, and the fourth placement of Ask history. |
| `83f118c` phones and keyboard | Architecturally right: `coarseTallCls` and `coarseSquareCls` now sit inside `btnMd`, `btnSmSize`, `iconBtnBase`, `textBtnBase`, `chipBtnCls`, `inputCls`, `FilterChips` and `Details`, so every shared control grows on touch screens. `DataTable stack` and the one-Tab-stop preview grid are solid work. | **Regression:** stacked tables clip `<thead>` to 1×1 px but leave its sort buttons focusable (N1). **Gaps:** components built outside `ui.tsx` don't get the 44px (N2). Stacked rows with a one-line question link get a blank line under it (N8). `globals.css` hard-codes 12px and a shortened font stack for the stack labels. |
| `da5ae6b` consistency | **Mostly yes, measured.** App pages render **9 sizes, all on the scale** (11, 12, 13, 14, 15, 17, 19, 26, 32; round 1 had 11 sizes, including 10 and 25.6). Every big figure is 26px/540/−0.65px: 4 on Dashboard, 5 on Usage. One wordmark weight (450). `eyebrowCls` is used in 4 places. `useChartTheme` fixes the stale `#787671` axis grey. `Skeleton` is used everywhere, with no `animate-pulse` blocks left. The danger icon variants replace three `!important` patches. The source cards use `outlineCls`. RichSelect tags are plain words. Dark logo tiles no longer glare. Dead CSS and tokens are removed. The docs are synced. | **Side effects:** overriding Tailwind's default `lg` moved the landing hero subtitle from 18/28px to 17/27.6px (N3). Skeleton text lines went from 2px to 4px corners while the doc now says skeleton lines are 2px (N7). Postgres and MySQL marks are faint on the new dark tiles (N6). The `LogoMark` doc comment is now orphaned above `Wordmark` (`Logo.tsx:3-6`). |
| `99ca417` landing | Ruling CSS (`.bg-ledger-lines`) removed together with its use; the doc's Motion line no longer mentions it. The docs describe the new facts row, the band and the dots stopping. | **Churn:** the fourth top-bar arrangement in four review cycles, and the hint text deleted one commit after it was rewritten. The CTA band `h2` hand-copies the local `sectionTitle` classes (`LandingView.tsx:601-603`). |

### The specific checks you asked for

**New `ui.tsx` variants: are they used consistently?**

| Variant | Users | Verdict |
|---|---|---|
| `btn.ghostDanger` | `SettingsView.tsx:492` | ok |
| `btnSm.ghostMuted` | jump links (`SettingsView.tsx:529`), Show models | ok |
| `textBtnLgCls` | `DefinitionsTab.tsx:212`, `ConnectSource.tsx:219` | ok |
| `btn.iconDanger` | `DatasetPanel.tsx:203` | ok |
| `iconBtnDangerCls` | `NotesTab.tsx:133` | ok |
| `coarseTallCls` / `coarseSquareCls` | 27 users | ok, but see N2 |
| `figureCls` | Dashboard, Usage | ok |
| `pageTitleCls` | `PageHeader`, Ask start, landing proof title | ok |
| `eyebrowCls` | Limitations, Evidence, Result, Query | ok; the landing keeps 2 trackings of its own |

The step-editor remove chip got a third local danger hover (`CHIP_REMOVE_BTN`, `SettingsView.tsx:875`) instead of using `iconBtnDangerCls`.

**The `cx()` order problem, re-checked across all call sites.** The scan found 36 conflicting pairs:
- **No colour or size override silently loses any more.**
- **3 latent losses remain:**
  - `min-h-[112px]` (`FileSource.tsx:242`) and `min-h-[120px]` (`SourceForm.tsx:113`) lose to `inputCls`'s `min-h-[32px]`. The computed min-height is 32px, but `rows={5}` keeps the box at 112px today.
  - `cursor-not-allowed` on a disabled RichSelect option loses to `cursor-pointer` (`RichSelect.tsx:271`).
- **The other 33 work only because Tailwind 3 writes same-plugin utilities in alphabetical order.** In the built CSS:
  - text sizes: `2xl < 2xs < [16px] < base < figure < lg < md < sm < title < xl < xs`
  - text colours: `body < canvas < err < ink < on-accent < secondary`
  - radii: `rounded < full < lg < md < sm < xl`

  So `cx(btn.ghost, "text-sm")` wins, and `cx(x, "text-lg")` over a `text-sm` base would lose (N4).

**The type scale.**
- **Arbitrary sizes left in app code:** `text-[16px]` (8 uses, the iOS anti-zoom field size) and `text-[0.8em]`/`text-[0.86em]` (inline code). Everything else that is arbitrary is landing display type (30/40/44/56/60/64/clamp), which the doc allows.
- **Overriding the defaults:** `lg`, `xl` and `2xl` are now plain strings, so they carry no line-height. Before this round only one element used a default step, the landing hero subtitle (`sm:text-lg`), and its size and line-height both changed (N3). Every other `text-lg/xl/2xl` user replaced an arbitrary `text-[17/19/22px]`, which also had no line-height, so nothing else moved.

**`DataTable stack` and `globals.css`.** The layout works (`usage-phone.png`), but see N1, N8 and the hard-coded label style.

**PageHeader and `ui.tsx`: is any server component at risk?**
- **Today, no.** Every importer of `PageHeader`, `DataTable`, `VersionsTab` and `StepProgress` (all without a directive) is a client component, and every `app/**/page.tsx` only renders a client View.
- **But the mechanism is still live.** In a scratch build I added a Server Component page:
  - `<a className={btn.primary}>` rendered **with no `class` at all**, the round-1 bug exactly.
  - `PageHeader`'s `<h1 className={pageTitleCls}>` rendered correctly, because a named string export passed straight through survives the client reference. Only "dotting into" `btn.*`, or calling `cx`, breaks.

  So PageHeader is safe by the shape of its code, not by design (N5).

**Dead code after the rename, the workspace removal and the refactors.**
- **Clean:** no Ledgerline strings, no workspace state, no orphaned files, no unused icon glyphs. All 22 `Icon` names are used, and there is no inline `<svg>` outside `Icon`/`Logo`/`ConnectorLogo`. `.bg-ledger-lines`, `.reveal-rule`, `--shadow`, `shadow-card`, the `pattern-dot` utility and the 8px radius are all gone.
- **Left:**
  - `ProviderStatus` and `ModelStatus` (`lib/workspace.ts`) are still unused anywhere.
  - `inputBaseCls` is exported but used only inside `ui.tsx`.
  - The orphaned `LogoMark` comment.
  - Two names for one 2px radius (`rounded` = DEFAULT and `rounded-sm`).

---

## Part B — Round-1 findings, re-verified

### 1. HIGH → **Fixed** (with a Low residue, N4): call-site overrides silently dropped
All five listed sites now use variants, and the measured colours and sizes are right (see `3f9dbe7` above). You can see it in `settings-managekey-desktop.png` (red trash and "Remove key") and `ask-answer-menu-desktop.png` (red "Delete answer…"). `design.md` now states the rule ("Never recolour a shared class at the call site… Add a variant here instead"). The mechanism (`cx` = join) is unchanged, so N4 tracks what still depends on luck.

### 2. HIGH → **Fixed** (root cause remains, N5): the only 404 button was plain text
`notfound-desktop.png` shows a proper primary button. Measured 89×32, `#111` fill, white text. The 404 and error pages now use `PageHeader` and sit at the same place as every other page title (x=248 at 1440).

### 3. MEDIUM → **Fixed**: blue focus box around the dataset title
`DatasetPanel.tsx:176` carries `data-route-focus=""`. Measured: the heading is focused on load and its outline style is `none`. No other plain `outline-none` sits on an element that code focuses. The landing sections use `focus:outline-none` (0,2,0), which beats the global `:focus-visible` rule.

### 4. MEDIUM → **Partly fixed** (residue Low, N7): design.md disagreed with the code in ten places
Nine of the ten are fixed:
- the landing bar is now documented as a box with a scroll shadow;
- the composer's shadow exception is written down;
- `next/font/local`, `--font-display` and the system mono stack match the code;
- the 2px inner radius is documented;
- the 640/768 phone shell is described correctly;
- the "Ask a question" hero button line is gone;
- `--accent-soft`, `--selection` and the status dots are documented;
- the brand-colour rule is written down;
- the tailwind comment is accurate.

Still open: the dark values of `--data-1..3` are not documented. New drift has appeared (N7).

### 5. MEDIUM → **Fixed** (app); landing keeps its own: the type scale was bypassed
- **App pages render 9 sizes, all on the scale** (measured on 9 page states at 1440).
- **One figure style:** 26px/540/−0.65px on all 9 figures; Usage's 25.6px is gone.
- **One `Wordmark`:** 19px/450 in the sidebar and 22px/450 beside a 28px mark (phone header, landing bar). This follows the doc's own rule.
- **One `pageTitleCls`:** PageHeader, the Ask start screen, 404 and error.
- **Eyebrows** went from 5 variants to `eyebrowCls` (0.3px tracking) in the app, plus the landing's 1.92px and 1.68px.
- **Section headings:** the dataset and evidence titles use `text-lg` and the markdown headings use `2xl/xl/lg`.
- **Arbitrary `text-[…]` tokens:** 41 → 19, of which 8 are the 16px field size and 9 are landing display type.

### 6. MEDIUM → **Partly fixed** (still Medium): the same primitive is built several times
| Sub-point | Status | Evidence |
|---|---|---|
| Segmented controls (3 builds) | **Not fixed** | Quick/Deep (`AskComposer.tsx:146-170`, `aria-pressed` with a sliding indicator), theme (`ThemeToggle.tsx:50-77`, `role=radio`, `h-7 w-9` with no touch size), import method (`FileSource.tsx:137-160`, `role=tab`). |
| Menu rows | **Partly**: 4 → 3 app builds, plus the landing | ActionMenu 14px with touch sizing (`ActionMenu.tsx:11`), RichSelect 14px (`RichSelect.tsx:271`), Settings "Add model" 12px mono with **no touch sizing** (`SettingsView.tsx:136`), landing `menuRowCls` 15px/3px. The switcher's rows went with the file. |
| Ghost icon buttons (4 sizes) | **Not fixed** | `iconBtnCls` 28, ThemeToggle compact 32 (`ThemeToggle.tsx:41`), Toaster 32 (`Toaster.tsx:37`), model-chip 24 with text glyphs `‹ › ×` (`SettingsView.tsx:872-875`). |
| Disclosures (2 idioms) | **Not fixed** | Left chevron-right rotating 90° (`ui.tsx:427`, and a hand copy in `AskThreadTurn.tsx:461`) vs right chevron-down rotating 180° (`AnswerVerification.tsx:51`, `IncidentControls.tsx:162`, `SettingsView.tsx:724`, `ConnectorCatalog.tsx:104`, `DashboardView.tsx:328`), plus a third, the landing FAQ "+" rotating 45°. In `ask-answer-desktop.png` both app idioms sit 20px apart: "3 of 3 checks passed ⌄" and "› Technical details". |
| Loading placeholders | **Fixed** | No `animate-pulse` blocks left; the remaining pulses are status dots. |
| Armed destructive icon | **Fixed** | `btn.iconDanger`, `iconBtnDangerCls`, `CHIP_REMOVE_BTN`; no `!important`. |
| Outlined card buttons | **Fixed** | `cardBtnCls` = `outlineCls` (`ConnectorCatalog.tsx:24`). The sample tile still hand-builds `ConnectorLogo`'s neutral tile (`ConnectorCatalog.tsx:76-78`). |
| Chart theming | **Mostly fixed** | `useChartTheme` (`theme.ts:87-102`). Still literal: tooltip radius 4, a one-layer copy of `shadow-pop`, bar radius `[2,2,0,0]` in two files (`ChartPlot.tsx:66`, `UsageBarChart.tsx:33`), and the data colours looked up apart from the hook (`AnswerCharts.tsx:44`, `UsageBarChart.tsx:21`). |
| Tags beside pills | **Fixed** | Plain "Recommended" text in the list (`RichSelect.tsx:280`). |

**Fix:**
- one `<Segmented>` (pick one ARIA pattern, keep the sliding indicator, `coarseTallCls` on the options);
- export `menuItemCls`/`menuItemDangerCls` beside `popoverCls`;
- an `iconBtnCls` size map (`sm` 24, `md` 28, `lg` 32), all with `coarseSquareCls`;
- make `Details` the only disclosure, with a `trailing` chevron option for full-width rows.

### 7. MEDIUM → **Fixed** (new Low, N6): white logo tiles glared in dark mode
`ConnectorLogo.tsx:182-193` puts white and cream tiles on `bg-panel` in dark mode and turns near-black marks to ink. `settings-desktop-dark.png` (Gemini, Anthropic) and `landing-full-desktop-dark-part03.png` show no glare any more.

### 8. MEDIUM → **No longer applies** (re-assessed): churn
Round 1's finding described the earlier commits. This round, most commits finish what they start. Leftovers that look like churn:
- the landing bar's fourth arrangement;
- the Settings Answers card's fourth structure;
- Ask history's fourth placement;
- the cloud hint rewritten in `8b29b21` and deleted in `99ca417`;
- `coarseTallCls` and `touchAreaCls` on the landing CTA and chips, added in round-1-era commits and removed in `83f118c`.

None of these broke anything for a commit, the way `#routing` did in round 1.

### 9. LOW → **Partly fixed**: dead code and tokens
Removed: `.reveal-rule`, `--shadow`, `shadow-card`, the `pattern-dot` utility, the 8px radius, the `"px-2" : "px-2"` ternary, the `ChipOption` export and the stale `#787671`. The shadowing `navIdleCls` was renamed. Left over:
- `ProviderStatus` and `ModelStatus` are unused (`lib/workspace.ts`).
- `inputBaseCls` is exported for nobody.
- The orphaned `LogoMark` comment (`Logo.tsx:3-6`).
- The composer focus-shadow literal is duplicated (`AskComposer.tsx:16`, `LandingAsk.tsx:56`).

### 10. LOW → **Partly fixed**: radius, border and shadow exceptions
- **Shadows** are now documented (composer, landing bar on scroll, `shadow-pop`).
- **Unchanged:**
  - pill-shaped Usage meters (`UsageView.tsx:179-180`) and numbered setup steps (`AskView.tsx:954`, `StepProgress.tsx:26`);
  - card-like containers at 4px instead of 6px (Ask setup `AskView.tsx:949`, chart figure `AnswerCharts.tsx:58`);
  - still **18 distinct `ink` alphas** (same list as round 1).
- **Rendered radii at 1440 across the app pages:** 3px ×120, full ×59, 2px ×27, 6px ×21, 4px ×16.

### 11. LOW → **Partly fixed**: container widths and alignment
- **Fixed:** Settings fields now share one width (right edges all at x=698). 404 and error now sit in the normal page flow.
- **Unchanged:** Settings is still a left-aligned 920px column inside the centred 1480px container. At 1920 it runs from x=328 to x=1248, against 1808 for the other pages' headers, leaving 560px of empty space.
- **Added:** Ask is now uncapped. Its thread is centred in what the rail leaves (x=832-1592 at 1920), while every other page starts at x=328. That is deliberate and documented, but there are still no named widths (`pageWide`/`pageReading`/`thread`).

### 12. LOW → **Partly fixed**: icons
- **Gone with the switcher:** the inline `<svg>` plus.
- **Unchanged:**
  - `ConnectorLogo` glyphs are drawn at stroke 2.0 (`ConnectorLogo.tsx:87`) next to `Icon` at 1.75, and the sample tile's 1.75 database glyph still sits beside 2.0 upload glyphs (`data-empty-desktop.png`);
  - text glyphs in the model chips: now `‹`, `›` and `×` (`SettingsView.tsx:777-800`);
  - one-off icon sizes: 10, 12, 14, 15 (theme), 16, 17 (tab bar, send), 22 (`h-[22px]`). Measured rendered sizes on the app pages: 12, 14, 15, 16, 17, 22.

---

## New findings (ranked)

### N1. MEDIUM — Stacked tables leave invisible sort buttons in the Tab order (regression, `83f118c`)
- **What I measured:** below 640px, `.table-stack thead` is clipped to 1×1 px (`globals.css:166-173`), but the sort `<button>`s inside it keep `tabIndex=0`. On `/usage` at 390px, the 15th Tab lands on "When", a 65×28 button inside the 1×1 clip. No focus ring is visible anywhere. Three more invisible stops follow (Model calls, Tokens, Cost).
- **Screenshot:** scratch capture `usage-phone-focus-hidden-sort.png` (focus is on the hidden button; nothing on screen shows it).
- **Who it hits:** keyboard users at phone width, which includes a narrow desktop window. Touch users get no way to sort at all.
- **Fix:** in stack mode, hide the head with `display:none`, or render the sortable columns as a "Sort by" `RichSelect` in the table's toolbar below `sm`. Then add stacked Usage to the keyboard spec.

### N2. MEDIUM — The 44px touch rule doesn't reach controls built outside `ui.tsx`
- **Phone (390, touch), measured** with Settings → "Choose models for each step" open: 7 chip buttons at 24×24 (`‹ › ×`, `SettingsView.tsx:872-875`) and the "Add model" menu rows at 30px (`SettingsView.tsx:136`).
- **Tablet (834, touch), measured:** the collapsed sidebar's nav rows are 35×32, Expand is 35×32, and the theme button is 32×32 (`AppShell.tsx` nav rows have no `coarseTallCls`). The sidebar theme radios are `h-7` with no touch class (`ThemeToggle.tsx:69`).
- **Why the commit missed it:** its "0 of 215" was measured on phone pages in their resting state.
- **Fix:** move the chip buttons and menu rows onto shared tokens (see finding 6), add `coarseTallCls` to the sidebar nav rows and theme options, and measure the tablet layout too.

### N3. LOW — Overriding Tailwind's `lg` silently changed the landing hero subtitle
- **What changed:** before `da5ae6b`, `sm:text-lg` was Tailwind's default `[18px, 28px]`, and its media-query line-height beat `leading-relaxed`. It now renders **17px / 27.6px** (measured, `LandingView.tsx:443`). The new `lg`, `xl`, `2xl`, `figure` and `title` steps are bare strings, so they carry no line-height.
- **Effect elsewhere:** markdown `h1` at 22px inherits the prose wrapper's `leading-[1.7]` (37px lines). This is unchanged from before, but it is the same gap.
- **Fix:** give each step a `[size, { lineHeight }]` tuple, then decide on purpose whether the hero subtitle is 17 or 18px.

### N4. LOW — Residual `cx()` overrides: 3 latent losses, 33 that work only by alphabetical luck
- The details are in Part A. Tailwind's alphabetical order means a future `cx(base, "text-lg")` over a `text-sm` base, or `cx(base, "text-ink")` over `text-secondary`, will silently lose.
- Call sites that still restyle shared buttons:
  - `AskComposer.tsx:213` `cx(btn.ghost, "whitespace-nowrap !px-2 text-sm")`
  - `SourceForm.tsx:44` `cx(btn.link, "min-h-[32px] text-xs")`
  - `AskThreadTurn.tsx:390` `cx(btnSm.secondary, "font-normal")`
- **Fix:** make `cx` = `twMerge(clsx(...))` (one dependency, one line), or add `btnSm.ghostInline`, `btn.linkSm` and a regular-weight secondary, and drop the `min-h-[112px]`/`min-h-[120px]` dead weight.

### N5. LOW — The 404 bug's mechanism is still live
- **Verified in a scratch build:** in a Server Component, `className={btn.primary}` renders no class; `className={pageTitleCls}` works.
- **Who is exposed:** `PageHeader`, `DataTable`, `VersionsTab` and `StepProgress` have no directive, so they would render in a server tree. `PageHeader` passes `pageTitleCls` straight through, so it would survive; the other three use `cx`/`btnSm`/`tableHeadCls` and would not.
- **Fix:** move the class-string tokens into a directive-free `components/styles.ts` and re-export them from `ui.tsx`.

### N6. LOW — Some brand marks are faint on the new dark tiles
- **Measured contrast on `--panel`:** PostgreSQL `#4169E1` 3.16:1, MySQL `#4479A1` 3.28:1, Gemini 3.9:1.
- At the landing's 16px mark size, the thin MySQL logotype almost disappears: zoomed crop of `landing-full-desktop-dark-part03.png`.
- **Fix:** in dark mode, when the mark's contrast on `--panel` is under about 4.5:1, use `text-ink` (as is done for near-black marks) or the brand's light variant.

### N7. LOW — New drift between docs and code
- `design.md` says `rounded-sm` 2px is for "skeleton lines", but `Skeleton` is `rounded-lg` 4px (`ui.tsx:163`). `da5ae6b` itself turned the 2px pulse lines in `AskThreadTurn.tsx:357-359` into 4px skeletons.
- The doc says touch sizing is built into "every … select" and that components setting their own height add it; N2 shows where that isn't true.
- The config comment and the doc say inner options use `sm`, but the code uses `rounded` (DEFAULT, also 2px) in ActionMenu, RichSelect, Quick/Deep, theme and FileSource.
- The dark values of `--data-1..3` are still undocumented.
- **Fix:** pick one 2px name (drop `DEFAULT` or `sm`), make `Skeleton` follow the doc or the doc follow `Skeleton`, and add the dark data colours.

### N8. LOW — Stacked rows space unevenly; stack labels hard-code their style
- In `usage-phone.png`, one-line questions ("What is the total of confirmed payouts?") have an empty line under them before "When", while two-line questions sit tight. The cause is `coarseTallCls` (44px minimum) on a block `line-clamp-2` link (`UsageView.tsx:627`).
- The `::before` labels hard-code `font-size: 12px` and a shortened copy of the sans stack (`globals.css:196-204`).
- **Fix:** widen the hit area with `touchAreaCls` (or an inner inline-flex) instead of a minimum height, and use `theme("fontSize.xs")` and `theme("fontFamily.sans")`.

### N9. LOW — Ask rail and AppShell know each other's padding
- **What I see:** `xl:-my-8 xl:-ml-8` (`AskView.tsx:1125`) undoes `main`'s `md:py-8 lg:px-8` (`AppShell.tsx:299`), and the shell branches on `pathname !== "/ask"` (`AppShell.tsx:303`). A change to the shell's padding would detach the rail.
- **Fix:** expose the shell padding as a CSS variable (or a `layout="rail"` prop on the shell), and drop the pathname check.

---

## What is genuinely good now (keep it)

- **Variants instead of overrides.** The `quietFill`/`outlineFill` split lets a variant add a colour without fighting one. `ghostDanger`, `ghostMuted`, `iconDanger`, `iconBtnDangerCls` and `textBtnLgCls` all compose that way, and the doc explains why. The scan finds no colour or size override that silently fails any more.
- **One type scale, really used.** 9 rendered sizes on app pages, all tokens. One figure (26/540, 9 of 9 figures), one page title, one wordmark, one app eyebrow. Arbitrary `text-[…]` tokens are down from 41 to 19, and the rest are justified.
- **Touch sizing as a property of the system.** Built into the size constants in `ui.tsx` rather than sprinkled on call sites, and documented. Mouse sizes are unchanged (the measured desktop controls are the same 28/32px).
- **Stacked tables done in CSS** with `data-label`, `data-stack-lead`, `-wide` and `-hide`, so the four tables needed only attributes. `usage-phone.png` reads well.
- **Dark mode stays clean:** no new raw palette colours (only `bg-black` overlays and one `text-white` on a dot, as before). The logo tiles no longer glare.
- **Clean removals:** workspaces (frontend state, file, API types), the ledger ruling CSS, five dead tokens. No orphaned files or icons.
- **Docs that match the code again.** `design.md` was updated in the same commit as each change, including the reasoning, which makes reviewing easy.
- **Spacing and the radius scale stayed coherent:** 5 rendered radii, a 4px grid, hairline cards. Hex colours outside logos and `global-error` went from 12 to 10, all of them chart and theme fallbacks.
