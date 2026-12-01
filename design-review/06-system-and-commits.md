# 06 — Design system consistency and recent commits

Scope: `frontend/src` and `docs/design.md` at `7ad264e`. `903fa13` only adds screenshots, so it is ignored here. I read every diff from `3162023` to `7ad264e` that touches `frontend` or `docs/design.md`. I counted classes with scripts over the source, and I measured the running build with Playwright at 1440 and 1920 px wide (computed font sizes, radii, widths and colours). I checked each visible finding against the screenshots in `design-review/shots/`, and checked pixel colours where it mattered.

Severity follows the brief: **High** = looks broken or blocks a task; **Medium** = clearly below a polished product's bar; **Low** = polish.

---

## Ranked findings

### 1. HIGH — Overrides added at the call site are silently dropped, so several red, quiet or larger controls render as plain ink

`cx()` (`components/ui.tsx:6`) only joins strings. When a call site adds a class that conflicts with one already in the shared class, the result depends on where Tailwind put each rule in the CSS file, not on the order written. Tailwind writes `.text-err` before `.text-ink`, `.text-body` before `.text-ink`, and `.text-sm` before `.text-xs`. So these overrides lose. I confirmed each one with computed styles in the running build and with pixel colours from the screenshots:

| Call site | Intent | Rendered | Screenshot |
|---|---|---|---|
| `features/settings/SettingsView.tsx:492` `cx(btn.ghost, "text-err")` | "Remove key" in red | `#111111` ink | `settings-managekey-desktop.png` (the trash and "Remove key" are black) |
| `components/ActionMenu.tsx:111` `${ITEM_CLS} text-err …` | "Delete answer…" in red | ink at rest (red only on hover/focus) | `ask-answer-menu-desktop.png` |
| `features/settings/SettingsView.tsx:529` `cx(btnSm.ghost, "text-body …")` | quiet jump links ("so they don't read as a row of buttons") | ink, 13px | `settings-desktop.png` (the "AI providers · Answers · Time zone · Advanced" row) |
| `features/data/DefinitionsTab.tsx:212` `cx(textBtnCls, "text-sm")` | 13px "Show formulas" | 12px | `data-tab-what-ask-can-count-desktop.png` |
| `features/data/ConnectSource.tsx:219` `cx(textBtnCls, "text-sm")` | 13px | 12px | — |

There are about 50 such `cx(shared, "…")` overrides in total (18 on `btn*`, about 30 on `inputCls`, `cardCls`, `textBtnCls` and others). Most only add layout classes and are safe. The colour and size ones work or fail by chance. The ActionMenu danger item has been wrong since before this range; the two Settings ones came in with `bb38b9c`, and the two text-size ones with `7ad264e`.
**Fix:** either swap `cx` for `twMerge(clsx(...))`, or, closer to the doc's "never restyle at the call site", add real variants: `btn.ghostDanger`, a `danger` flag on menu items, `textBtnCls` at 13px, and a `navQuietCls` for jump links. Then remove the overrides.

### 2. HIGH — The only button on the 404 page renders as plain text

`app/not-found.tsx` is a Server Component and imports `btn` from `components/ui.tsx`. That file starts with `"use client"`, so inside a Server Component its non-component exports arrive as client references, and `btn.primary` is `undefined`. The rendered `<a>` has `class=""`: no fill, 21px tall, ink text. See `notfound-desktop.png`, where "Go to Ask" under the heading looks like a caption. `app/error.tsx` works only because it is itself `"use client"`. This has been broken since `dbe73aa`; none of the seven commits touched it.
**Fix:** move the class-string tokens (`btn`, `inputCls`, `cardCls` and the rest) into a plain `components/styles.ts` with no directive, and keep only the hooks and components in `ui.tsx`. This also lets future server components use the system.

### 3. MEDIUM — A blue focus box appears around the selected dataset's title on every Data page load

`features/data/DatasetPanel.tsx:113-114` focuses the `<h3>` when a dataset is revealed, and `:176` tries to hide the ring with a plain `outline-none`. The global `:focus-visible` rule in `app/globals.css:162` has the same specificity and comes later in the file, so it wins. The exemption made for route headings (`[data-route-focus]`, `globals.css:168`, added in `ec4622f`) was never applied to this heading. You can see a 2px `#257DE0` rectangle around "Payments sample" in `data-sample-desktop.png` and `data-sample-desktop-dark.png`; I checked the pixel colour.
**Fix:** set `data-route-focus=""` on that heading, or use `focus-visible:outline-none`. Then search for any other plain `outline-none` on elements that get focused by code.

### 4. MEDIUM — docs/design.md now disagrees with the code in at least ten places

1. **Landing top bar.** The doc says it "sits between two hairlines rather than in a box". The code draws a full four-sided `border` box and adds a drop shadow once scrolled: `shadow-[0_12px_30px_-20px_rgb(0_0_0/0.4)]`, `LandingView.tsx:313-314`. The doc sentence was written in `68310d1`, the same commit that changed `border-y` to `border`, so it was wrong from the start. Visible in `landing-firstscreen-desktop.png` and `landing-full-desktop-part02/03/05.png`.
2. **Composer.** "Composer & cards … separated by a 1px hairline rather than shadows" contradicts the doc's own Landing section, which says "bg-popover shadow-composer". Both composers carry an outer shadow (`AskComposer.tsx:114`, `LandingAsk.tsx:56`).
3. **Typography.** The doc says fonts load via `next/font/google`; the code uses `next/font/local` (`app/layout.tsx:7-19`). The doc names the variable `--font-newsreader`; the code uses `--font-display`. The doc says mono is JetBrains Mono; the code uses a system `ui-monospace` stack (`tailwind.config.ts`).
4. **Radii.** The doc lists only 3/4/6px. 2px (`rounded`, `rounded-sm`) is the second most common radius in the running UI: 60 elements across 7 pages, including menu items, Quick/Deep and theme options, tags, skeletons and the FileSource tabs. The `2xl` 8px token is never used.
5. **Mobile shell.** The doc says "< 768px: top bar + bottom tab bar". The bottom tab bar is `sm:hidden`, so it shows only below 640px; from 640 to 767px the header shows a scrolling nav row instead (`AppShell.tsx:198-218`, `:318`).
6. **Motion.** The doc says "the headline and 'Ask a question' are in place by about 0.7s". The hero has had no "Ask a question" button since `68310d1`; it is now the question box.
7. **Tokens.** `--accent-soft`, `--selection`, `--*-dot` and `--shadow` are undocumented, as are the dark values of `--data-1..3`. Tailwind registers only `data-1`; `data-2` and `data-3` are read at runtime through `useThemeColor`.
8. `ConnectorLogo.tsx:5-10` says brand colours are "the one place fixed brand colours are allowed, see docs/design.md". The doc says nothing about it.
9. The comment at `tailwind.config.ts:48` says "Six text steps. Headings use the default xl/2xl sizes". There are five custom steps, and `text-xl` and `text-2xl` are never used (see finding 5).
10. The `ui.tsx:13` header says "3px corners on buttons, fields and chips", but the segmented options inside those tracks are 2px.

**Fix:** one pass over design.md: document the 2px "inner control" radius (or remove it), the composer shadow exception, the boxed landing bar (or change the bar back to hairlines), the real font setup and the 640px breakpoint.

### 5. MEDIUM — The type scale is bypassed: 20 one-off font sizes, three different "headline number" sizes, three wordmarks, five eyebrow styles

- **In the source:** 5 token steps (`2xs` 11, `xs` 12, `sm` 13, `base` 14, `md` 15) plus `text-lg` once (an 18px Tailwind default that is not on the scale). On top of that, **20 distinct arbitrary sizes**: 10, 16, 17, 19, 20, 21, 22, 26, 28, 30, 32, 2rem, 40, 44, 56, 60, 64, 1.6rem, 0.8em, 0.86em, plus a `clamp()`. Usage: `text-xs` 125, `text-sm` 97, `text-base` 30, `text-md` 14, `text-2xs` 12, arbitrary 42.
- **Rendered at 1440px:** 17 distinct sizes across the 7 pages. App pages alone use 11: 10, 11, 12, 13, 14, 15, 17, 19, 25.6, 26, 32.
- **Headline figure.** The same idea has three sizes: Ask 32px (`AskThreadTurn.tsx:366`, `ask-answer-desktop.png` "₹3,000"), Dashboard 26px (`DashboardView.tsx:542`, `dashboard-desktop.png` "₹2,600"), Usage stats 25.6px with different tracking (`UsageView.tsx:97`, `usage-desktop.png`). Add a `figureCls` (or `figureLg` and `figureMd`) token.
- **Wordmark.** 20px at weight 540 on phones (`AppShell.tsx:191`), 19px at 450 in the sidebar (`:238`), 21px at 450 on the landing page (`LandingView.tsx:333`). The phone version is visibly heavier (compare `settings-phone.png` with `settings-desktop.png`). Make one `<Wordmark size>` component.
- **Page title.** `PageHeader` is 28/32px at weight 360 (`PageHeader.tsx:15`). The Ask start heading copies those classes by hand (`AskView.tsx:933`), and error/404 use 2rem at 450 with different tracking (`not-found.tsx:7`, `error.tsx:14`).
- **Uppercase eyebrow labels.** Five variants: `2xs/medium/tracking-wider` (`WorkspaceSwitcher.tsx:200`), `xs/medium/wide` (`AskThreadTurn.tsx:388`), `xs/semibold/wide` (`EvidencePanel.tsx:117,153`), `xs/medium/0.16em` (`LandingView.tsx:100`), `xs/medium/0.14em` (`LandingPath.tsx:306`). Compare "LIMITATIONS" in `ask-answer-desktop.png` with "WORKSPACES" in `workspace-menu-desktop.png`.
- **Section headings.** `sectionTitleCls` (15px) is used in 6 files. Dataset title and evidence title use 17px (`DatasetPanel.tsx:176`, `EvidencePanel.tsx:88`); markdown headings use 22/19/17 (`SafeMarkdown.tsx:398-401`).

**Fix:** add `text-lg` (17), `text-xl` (19), `text-2xl` (22), `figure` (26/32) and `display` (28/32) to `fontSize` in `tailwind.config.ts`, plus `eyebrowCls` and `figureCls` in ui.tsx, and replace the arbitrary values.

### 6. MEDIUM — The same primitive is built several times, and the copies have drifted apart

- **Segmented control (3 versions).** Quick/Deep (`AskComposer.tsx:142-165`: `aria-pressed`, sliding indicator), theme switch (`ThemeToggle.tsx:50-75`: `role=radio`, no slide, 28×36 options), import method (`FileSource.tsx:137-160`: `role=tab`, no slide). Each has its own ARIA pattern and its own options at 2px inside a 3px track. Make one `<Segmented>`.
- **Menu rows (4 versions).** ActionMenu 14px (`ActionMenu.tsx:12`), WorkspaceSwitcher 13px (`WorkspaceSwitcher.tsx:212,233`), RichSelect 14px (`RichSelect.tsx:278`), Settings "add model" 12px mono (`SettingsView.tsx:136`), plus the landing `menuRowCls`. The two menus side by side differ: 13px in `workspace-menu-desktop.png`, 14px in `ask-answer-menu-desktop.png`. Export `menuItemCls` next to `popoverCls`.
- **Ghost icon buttons (4 sizes, hand-copied).** `iconBtnCls` 28px, ThemeToggle compact 32px (`ThemeToggle.tsx:41`), Toaster dismiss 32px (`Toaster.tsx:36`), `CHIP_ICON_BTN` 24px at 2px radius that draws a text "×" (`SettingsView.tsx:860`, `:791`). Give `iconBtnCls` sizes.
- **Disclosures (2 idioms, 6 builds).** `Details` uses a left chevron-right that rotates 90° (`ui.tsx:398`). Hand-made buttons use a right chevron-down that rotates 180°: "More sources" (`ConnectorCatalog.tsx:94`), "Choose models for each step" (`SettingsView.tsx:703`), Advanced (`IncidentControls.tsx:140`), verification (`AnswerVerification.tsx:43`), Dashboard filters. "Technical details" re-implements `Details` as a button (`AskThreadTurn.tsx:485`). Compare `settings-desktop.png` with `usage-desktop.png` and `ask-answer-desktop.png`.
- **Loading placeholders.** `931b928` introduced the shimmer `<Skeleton>`, but 6 hand-rolled `animate-pulse rounded bg-panel` blocks remain: `SettingsView.tsx:557`, `IncidentControls.tsx:166`, `UsageView.tsx:98`, `AskThreadTurn.tsx:379-381`.
- **Armed destructive icon (3 builds).** `hover:!text-err` patches in `DatasetPanel.tsx:210`, `NotesTab.tsx:133` and `SettingsView.tsx:789`.
- **Outlined card buttons.** `cardBtnCls` (`ConnectorCatalog.tsx:24`, new in `7ad264e`) is `outlineCls` with different numbers: `border-ink/20` with hover `/45` against `ring-ink/25` with hover `/50`, and `dark:bg-transparent` against `dark:bg-ink/[0.06]`. The sample-data tile also re-builds `ConnectorLogo`'s neutral tile.
- **Chart theming.** The colour lookups are duplicated between `ChartPlot.tsx:30-33,51` and `UsageBarChart.tsx:20-24,34`. Both hard-code the tooltip radius (4), the bar radius (2) and the `shadow-pop` value as a literal, so the radius change in `bb38b9c` had to edit them by hand. The fallback for `muted` is `#787671`, while the token is `#676662`. Make one `useChartTheme()`.
- **Tags.** RichSelect draws status-like tags as uppercase 2px rectangles ("RECOMMENDED", "Draft": `RichSelect.tsx:222,287`) right next to `Badge` pills. The doc says "a pill always means status". See `settings-desktop.png`, "Balanced RECOMMENDED" a few rows below the "Connected" pills.
- **Totals.** 26 of the 134 `<button>`s (19%) use no shared class. Many are rightly special (nav rows, tabs, the send button); the duplicates above are the ones to fix.

### 7. MEDIUM — White connector and provider logo tiles glare in dark mode

`ConnectorLogo.tsx:24-49,134-142` hard-codes `bg: "#FFFFFF"` for PostgreSQL, MySQL, BigQuery, GCS, Google Sheets, GitHub, SQLite and Gemini, and `#F0EEE6` for Anthropic. In dark mode these are the brightest things on screen: `settings-desktop-dark.png` (Gemini, Anthropic), `data-sample-desktop-dark.png` (Sheets tile), `landing-full-desktop-dark-part03.png` (five white squares in "Connectors").
**Fix:** in dark mode, put marks whose brand colour reads on dark onto `bg-panel`, or tone the tile down to the popover colour with a hairline. Apart from this, dark mode is solid: no `bg-white` or `text-black` anywhere, and the only raw colours are the `bg-black/45` dialog overlay and `text-white` on a green dot.

### 8. MEDIUM — Churn across the seven commits

| What | Sequence |
|---|---|
| Settings layout | `3162023` regrouped routing → `bb38b9c` one column, providers first, key editor in the row → `68310d1` four renamed sections (Routing→Answers, Model providers→AI providers, Incident controls→Advanced, Save routing→Save). Three structures in about 36 hours. |
| Landing top bar | `bb38b9c` full-width bar with a bottom hairline → `95e7a25` centred logo, `border-y` and corner marks (new `CornerMarks.tsx`, bar 1180 / container 1120) → `68310d1` corner marks deleted, full box with shadow, bar 1200 / container 1280. Three designs in three commits, and the doc describes the middle one. |
| Ask history | `931b928` left column → `ec4622f` only when there is history, at xl → `bb38b9c` drop-down panel below 1280px. |
| Destructive confirm | `3162023` outlined red → `bb38b9c` solid red. |
| Navigation progress bar | added in `931b928` (with `nav-progress` keyframes) → removed in `bb38b9c`. It was removed cleanly. |
| Radii | changed once, centrally (`bb38b9c`, 4/6/8/10/14 → 2/2/3/4/6/8). Not churn, and a good example of the scale working. |

**Broken for one commit:** `68310d1` renamed the Settings anchor `#routing` to `#answers` but left the Ask composer's "Models" link on `/settings#routing`. `7ad264e` fixed it.

### 9. LOW — Dead code and dead tokens left behind

- `.reveal .reveal-rule` CSS (`globals.css:241-249`): its last use went away in `68310d1`.
- `--shadow` is defined in both themes (`globals.css:35,77`) and never read.
- `boxShadow.card: "none"` (`tailwind.config.ts:67`) is unused (cards dropped it before this range).
- The `pattern-dot` colour utility (`tailwind.config.ts:31`) is never used as a class; only the CSS variable is read.
- The `rounded-2xl` 8px token (`tailwind.config.ts:18`) is unused.
- `collapsed ? "px-2" : "px-2"` (`AppShell.tsx:227`).
- `LandingView.tsx:107` defines a local `navIdleCls` that shadows the ui.tsx token of the same name with a different value.
- Exported but never imported elsewhere: `ChipOption` (ui.tsx), and `ProviderStatus` and `ModelStatus` (`lib/workspace.ts`), which are not used at all.
- Stale chart fallback `#787671` (see finding 6).
- No orphaned component files: `CornerMarks.tsx` was deleted when it went out of use, and `ChartPlot` and `UsageBarChart` are loaded through `dynamic()`. Every export of ui.tsx except `ChipOption` has users.

### 10. LOW — Radius, border and shadow exceptions

- **Pills used for things that are not status:** the Usage "By model" meters (`UsageView.tsx:176-177`, `usage-desktop.png`) are pill-shaped while chart bars are 2px-square. The numbered setup steps (`AskView.tsx:946`, `StepProgress.tsx:26`, `ask-setup-desktop.png`) are also pills.
- **Card-like containers at 4px instead of the 6px card radius:** the Ask setup card (`AskView.tsx:941`, `ask-setup-desktop.png`, sitting directly above the 6px composer) and the chart figure (`AnswerCharts.tsx:58`). Connector choice cards use 3px (`ConnectorCatalog.tsx:24`).
- **Shadows outside the doc's rule:** the landing bar shadow (finding 4.1) and the composer shadow (finding 4.2). `shadow-pop` on menus, dialogs and toasts matches the doc.
- **Logo tile:** `rx="8"` on a 32 viewBox (`Logo.tsx:9`), about 6-7px at the sizes used. That is rounder than any control. Acceptable for a brand mark, but worth checking on purpose.
- **Inks at many strengths:** 18 distinct `ink` alphas (.03, .04, .05, .06, .07, .08, .10, .12, .14, /10, /15, /20, /25, /30, /40, /45, /50, /70), and hover tints alone use .04, .05, .07 and .10. Name the few that matter (`hoverTint`, `pressTint`, `edge`, `edgeStrong`) and use those.

### 11. LOW — Container widths and alignment vary between pages

| Page | Width | Alignment |
|---|---|---|
| App shell | `max-w-[1480px]` (`AppShell.tsx:310`) | centred |
| Data, Dashboard, Usage | fill the shell: 1160 at 1440px, 1480 at 1920px | centred |
| Settings | `max-w-[920px]` (`SettingsView.tsx:520`) | left-aligned inside the centred shell (at 1920px, 560px of empty space on its right) |
| Ask | history 248 + thread `max-w-[760px]` centred in the remaining space (`AskView.tsx:896,922`); hero copy 560 | thread floats free of the history column |
| Error / 404 | `max-w-lg` (512) | centred (`not-found.tsx:6`), unlike Settings |
| Evidence drawer | 640 | — |
| Landing | 1280 container / 1200 bar | — |

The range is defensible: dense data pages are wide and the form page is a reading column. The **alignment** is not consistent: one page is left-aligned, others are centred, and Ask floats. Name three widths in one place (`pageWide`, `pageReading`, `thread`) and pick one alignment rule.

Inside Settings, three fields that stack in one column end at near-miss widths: Prefer at 425 (half grid), spending limit at 420 (`SettingsView.tsx:679`), time zone at 384 (`BusinessTimezone.tsx:37`). Their right edges sit at about x=698, 693 and 657 in `settings-desktop.png`. Use one field width.

### 12. LOW — Icons

There is one icon set (`Icon.tsx`: 22 glyphs on a 24px grid, stroke 1.75), and it is mostly respected. Exceptions:
- An inline `<svg>` plus sign duplicates `Icon name="plus"` (`WorkspaceSwitcher.tsx:237`, from `3162023`), against the rule in `Icon.tsx`'s own header.
- `ConnectorLogo` carries a second glyph set at stroke 2.0 (`ConnectorLogo.tsx:81`). Its upload glyph sits next to the 1.75 database icon in `data-empty-desktop.png`; the difference in weight is visible when zoomed in.
- A text "×" in Settings model chips (`SettingsView.tsx:791`).
- Seven icon sizes: 10, 12, 14, 15, 16, 17 and 22px. The 15px theme icons (`ThemeToggle.tsx`) and 17px tab bar icons (`AppShell.tsx`) are one-offs; settle on 12, 14 and 16, plus 20 for the tab bar.

---

## Tallies (requested)

- **Arbitrary Tailwind values:** **270** bracketed values in 40 files, plus **67** arbitrary opacity modifiers (`/[0.07]` and similar).
  - Worst files: `LandingView.tsx` 52, `ui.tsx` 23, `AskComposer.tsx` 17, `AppShell.tsx` 16, `AskView.tsx` 16, `SafeMarkdown.tsx` 15, `SettingsView.tsx` 14, `AskThreadTurn.tsx` 12, `UsageView.tsx` 10.
  - By utility: `min-h` 50 (mostly the 28/32/44 control heights, which should be tokens: `h-control`, `h-control-sm`), `text-[…]` 42, `max-w` 33, `min-w` 20, `w` 20, `tracking` 18, `h` 12, `grid-cols` 12.
- **Hex colours:** 39 in `ConnectorLogo` (brand colours, acceptable) and 13 in `global-error.tsx` (needed before CSS loads). Only **12** elsewhere: 12 chart fallbacks (one stale), 2 `themeColor` values and 1 canvas `#000`. **rgb() literals:** the composer shadow string is duplicated in arbitrary classes (`AskComposer.tsx:114`, `LandingAsk.tsx:56`), the landing bar shadow (`LandingView.tsx:314`), and the tooltip shadow literals in both charts.
- **Font sizes:** 5 token steps plus 1 default step plus 20 arbitrary sizes in the source; 17 distinct sizes rendered.
- **Font weights:** 450 (74), 540 (35), 360 (7, arbitrary), normal (2), bold (1).
- **Spacing:** 20 standard steps (0 to 24) plus 8 arbitrary values (3px, 7px, 38px, 0.14em, 6vh, safe-area calcs). Spacing is coherent: a 4px grid with 10px and 14px half-steps used consistently.
- **Rendered radii** (7 pages at 1440px): 3px ×226, 2px ×60, full ×59, 6px ×20, 4px ×15.

---

## Part A — Commit by commit

| Commit | What changed in the UI | Verdict |
|---|---|---|
| `3162023` Warm neutral palette… | Warm off-white canvas, white cards, `#111` ink and CTA, stone greys tuned for AA; matching dark theme; dot grid behind the Ask heading; logo and send button follow the CTA. Also bundles a workspace switcher, editable definitions, the Settings regroup, Dashboard rename/schedules/export, Usage filters, and the split of Ask into 3 files. | **Forward.** It laid down the current token architecture, with the reasoning written next to the values (`globals.css:14-16`). Downsides: a huge mixed commit ("also includes pending work"). The new WorkspaceSwitcher arrived with its own inline svg and menu rows. The outlined destructive button it introduced was replaced the next day. |
| `931b928` UI layout pass… | Ask: history column, one centred reading column, pinned follow-up box, answers without a card or "Completed" pill, one action row plus "Technical details". Dashboard: title opens the answer, auto re-run moves to More. Motion system: keyframes in tailwind, sliding indicator, shimmer skeleton, navigation progress bar; reduced-motion respected. | **Forward:** quieter answers, motion as tokens. **Half-finished:** shimmer `Skeleton` adopted in some places, with 6 pulse blocks left; sliding indicator on 2 of 3 segmented controls; the progress bar was removed 9 hours later. |
| `ec4622f` UI audit fixes… | Focus return for menus and dialogs, keyboard menus, Enter to send, focus to the page heading on route change, page titles, history shown only when it exists, boxed 12px evidence chips, right-aligned numeric columns, 3-significant-digit axis labels. | **Forward** (accessibility and numbers). The `[data-route-focus]` exemption was not extended to the DatasetPanel heading (finding 3). It was the second change to history placement in a row. |
| `bb38b9c` Sharper controls… | Radii cut to 2-6px. Secondary buttons become a white surface with a 1px edge; disabled, busy and destructive states defined; outlined selects and chips; selected items as raised tiles; one shared popover edge; one height per row; theme switch as icons. New landing page. Settings in one column with the key editor in the row. Many fixes. | **Biggest step forward:** ui.tsx became a real, documented system, and the radius change happened centrally. **Regressions:** `text-err` on "Remove key" and `text-body` on the section links do nothing (finding 1); the undocumented 2px radius; chart radii still hard-coded; Settings field widths of 420/384 introduced. Also the second Settings restructure. |
| `95e7a25` Landing… split top bar | Centred logo with corner marks and `border-y` hairlines, Product menu, example-question chips that drive the dot cloud (`chipBtnOnCls`), a framed "Open app" (`btn.frame`), a facts row, an FAQ. | **Mixed.** Richer landing page, but `CornerMarks` and the 1120/1180 width mismatch were both undone in the next commit: pure churn. |
| `68310d1` Simpler Settings, landing hero… | Settings in four plainly named sections with models folded; Answers save model; Advanced folded. Landing: hero question box (`LandingAsk`), scroll path (`LandingPath`), container 1280, boxed bar. | **Forward** for copy and information architecture. **Regressions:** the `#routing` link left dangling; `.reveal-rule` CSS left behind; the doc describes a hairline bar while the code ships a box with a shadow; the motion doc still mentions a hero button that no longer exists. |
| `7ad264e` Plain Data page and Ask box | Add data shows Upload / Google Sheets / Try sample as cards, with "More sources (21)" folded; dataset tabs renamed; metrics read as sentences; Ask start shows only the setup steps until ready; Quick and Deep explained under the box; "Prefer Balanced" link; plain intros on every page. | **Forward** for non-technical users (`data-empty-desktop.png` is clear). **Drift:** a new `cardBtnCls` that is a near-copy of `outlineCls`; another `textBtnCls` size override that fails; another `btn.ghost` override (`!px-2 text-sm`); the sample tile re-builds the logo tile; two icon stroke weights side by side. |

---

## What is genuinely great (keep this)

- **Token architecture.** Every colour is an RGB-triplet variable with alpha support, there is one dark override block, and the reasons are written next to the values (contrast targets in `globals.css:14-16`, `ui.tsx:63-71`). No `bg-white`, `text-black` or raw Tailwind palette colours in app code; dark mode works across every page captured.
- **A real primitive library.** `ui.tsx` is used heavily: 118 `btn.*` uses, 105 `Notice`, 67 `Badge`, 37 `Spinner`. Every text input uses `inputCls`, and there is no native `<select>` (all go through `RichSelect`). Control states are well thought out: a disabled primary turns flat grey, a busy button keeps its fill with a spinner (the disabled "Save" in `settings-desktop.png` reads correctly as unavailable), and destructive actions need two steps.
- **The radius scale works.** Cutting corners app-wide in `bb38b9c` was a config change, and the running UI uses only 5 radii.
- **Spacing is coherent** on a 4px grid. Cards are consistently hairline with no shadow (`cardCls` in 7 files), visible in Dashboard, Usage and Settings.
- **Motion is centralised.** Named keyframes and durations live in `tailwind.config.ts`, with a global reduced-motion switch (`globals.css:265`). Charts draw once, in CSS only.
- **One icon file**, with a stated rule, and it is mostly followed.
- **Touch helpers.** `touchAreaCls` and `coarseTallCls` give 44px targets without changing the mouse layout.
- **Clean removals.** `CornerMarks` and the navigation progress bar were taken out completely, keyframes included.
- **Clear intent.** Commit messages and code comments explain why. The plain-language copy in `68310d1` and `7ad264e` is a real improvement.
