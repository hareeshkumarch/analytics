# 05 — Accessibility, responsive and front-end quality audit, round 2 (measured)

Every number below comes from Playwright runs against the production build at `http://127.0.0.1:3000` (BUILD_ID of Dec 2 03:09, which contains the last fix commit 99ca417; checked by grepping the built chunks for strings it adds). The API is mocked by `mock.js` (`install(page, "full" | "none")`). Chromium is `/opt/pw-browsers/chromium`; axe-core 4.10.3 via `@axe-core/playwright`.

To keep the numbers comparable, I re-ran **round 1's own scripts unchanged** (only their output folder differs): `audit.js`, `keyboard.js`, `keyboard2.js`, `contrast-pass.js`, `tokens.js`, `perf.js`, `perf3.js`, `stress.js`, `reflow.js`. One deliberate change: the touch-target probe now counts an `::after` hit area as well as `::before` (a finger gets either) and tags citation chips, so chips can be reported separately. New scripts cover what round 1 could not test or what is new: `grid.js` / `grid-h.js` (Data preview as a keyboard grid), `keyboard3.js` (focus hidden by sticky/fixed bars on every app page, including the phone layout a keyboard user gets at 300–400 % zoom), `stackfocus.js`, `overflow-all.js`, `lines.js`, `contrast-new.js`, `interactive2.js`, `motion2.js`, `perf4.js`, `shots.js`.

**Coverage:** the same 14 page states × light/dark × desktop 1440×900 / phone 390×844 (`isMobile` + `hasTouch`, `pointer: coarse` true) = **56 combinations**:
`/`; `/ask` setup (`"none"`), ready, `?run=run_net`; `/data?dataset=snap_sample` × its 5 tabs; `/data` empty (`"none"`); `/dashboard`; `/usage`; `/settings`; `/does-not-exist`. Plus overflow at 320/360/390/640/700/768/1024, 12 overlays/states × 2 themes, all five Ask runs for line length, a 100×12 stress preview, WCAG 1.4.12 text spacing, landing CPU/rAF, and reduced motion. As in round 1, axe/text/target runs use `reducedMotion: "reduce"` so landing reveals are visible to axe.

Evidence images: `/home/user/analytics/design-review/round2/shots/a11y/`. Scripts and raw JSON: `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/a11y2/` (`out/` holds the JSON and logs).

---

## Scorecard

| Area | Round 1 | Round 2 |
|---|---|---|
| axe WCAG A/AA/2.2 violations, 56 combinations | 0 | **0** |
| axe best-practice | `landmark-unique` 4 nodes (`/ask?run=run_net`) | **same 4 nodes** (label renamed to "Answer checks", still duplicated) |
| axe on overlays / interactive states | 0 new (7 × 2) | 0 on the 7 round-1 overlays and 5 new states; **`color-contrast` 4 nodes (light) / 3 (dark) + `empty-table-header` 1** on the Data "removed metric" row (not tested in round 1; code unchanged since) |
| Lowest text contrast on real pages | 4.60 light / 4.87 dark | **4.60 / 4.87** (unchanged) |
| Page-level horizontal overflow | 2 of 14 states at 320–700 px (+4 to +8 px) | **0 of 14 at every width** (320, 360, 390, 640, 700, 768, 1024) |
| Phone targets under 44 px (excl. citation chips) | 218 of 347 (63 %) | **5 of 290 (1.7 %)**, all on the landing page; 6 citation chips 20×18 (26×24 with `::after`) reported separately |
| Phone targets under 24 px (visual) | 61 | **1** (citation chips aside), WCAG 2.5.8 failures 0 |
| Data preview Tab stops | 1 per cell (49 on the mock, 1,200 on 100×12); 1,203 presses to get past | **1**; 4–5 presses from the first tab to leave the table; all 8 navigation keys work |
| Focus visible on Tab stops (same 7 runs) | 276/276 | **272/272** |
| Focus hidden behind the docked Ask box | 3 stops at 1440×900, 4 at 1280×720 | **0 and 0** |
| Focus hidden elsewhere (new measurement) | not measured | **Data preview: 5 of 40 ArrowUp steps fully under the sticky header row. Phone layout: 6 stops fully under the tab bar at 390×844, 17 at 320×640. Usage phone: 4 stops on visually hidden sort buttons** |
| Text below 12 px | 2–32 per page, incl. a 10 px initial | **1–31 per page, all 11 px** (10 px gone with workspaces) |
| Line length > 90 chars | answer prose 108 | **answer prose 80–85** (17 px lead 62–85); Data Notes/Details intros got longer: 118 → 127/130 |
| DOM size | 159–589 per page; 2,767 with 100×12 preview | **143–575; 2,743** |
| Console errors/warnings | 0 (plus the expected 404 status) | **0** (same) |
| Landing CPU | path 60 rAF/s forever (6 %); cloud 60/s with pointer resting (12.8 %) | **path stops 3.25 s after scrolling stops; cloud 0/s with the mouse resting** (60/s while a finger rests on a phone) |
| `prefers-reduced-motion` | landing perfect; 2 JS smooth scrolls ignore it | landing perfect; **both smooth scrolls still ignore it** (now both measured) |

**Open issues:** round 1 had **4 High / 6 Medium / 8 Low**. Round 2 has **1 High / 6 Medium / 10 Low** (details below). Every round-1 High is fixed; the one new High is a regression from the stacked tables.

**Overall:** the loud problems are gone and the fixes hold up under measurement — the touch-target and one-stop preview work is genuinely thorough. What is left is mostly about *where focus goes* in the new phone and grid patterns, plus the round-1 Lows nobody touched.

---

## Findings, ranked

### HIGH

**N1 (regression, 83f118c). On phones, the Usage "Questions" table has 4 invisible Tab stops, and its sorting is gone from view.**
- **What I measured.** Below 640 px, `.table-stack thead` is clipped to 1×1 px (`globals.css:166-172`), but the sortable column headers inside it ("When", "Model calls", "Tokens", "Cost"; `UsageView.tsx:609-610`, buttons from `DataTable.tsx:63-75`) keep `tabIndex 0`. Tab 15 on `/usage` at 390 px (touch or not) lands on "When"; `:focus-visible` is true but its box is inside a 1×1 clipped `thead`, so **nothing on screen shows focus** for 4 consecutive stops (WCAG 2.4.7 Focus Visible, AA). `keyboard3.js` sees the same stops as "off-screen" at 320 and 390. Sighted phone users also lose sorting: the only sort controls are invisible.
- **Who hits it.** Phone users with a keyboard or switch, and desktop keyboard users at 300–400 % zoom (a 1280 px window at 400 % is 320 CSS px, the phone layout).
- **Evidence.** `shots/a11y/stacked-sort-focus-invisible-390.png` (focus is on "When"; there is no ring anywhere).
- **Fix.** When a stacked table has sort buttons, don't clip its header on phones: in `.table-stack`, show `thead:has(button)` as one wrapped row of sort chips ("Sort: When ↓ · Model calls · Tokens · Cost") and hide only the plain `th` labels. Or render a small "Sort by" `RichSelect` above the stacked table and give the header buttons `tabIndex={-1}` below 640 px. Add a test that every focusable element in `/usage` at 390 px has a non-zero visible box.

### MEDIUM

**N2 (new with the keyboard grid). Moving up the Data preview with the arrow keys puts the focused cell under the sticky header row.**
- **What I measured** (`grid.js`, 100×12 preview, 1440×900): after walking 40 rows down, 40 × ArrowUp left the focused cell **100 % covered by the sticky `thead` on 5 steps** (rows 33, 26, 19, 12, 5) and 60 % covered on 5 more. Horizontally, ArrowLeft/Right sometimes leave the cell partly outside the scroll box (40–80 % visible). WCAG 2.4.11 Focus Not Obscured (AA) fails on the fully hidden steps.
- **Cause.** `PreviewTab.tsx:137` calls `.focus()`; the browser scrolls the cell to the top edge of the scroll region (`DataTable.tsx:96`, `max-h-[480px] overflow-auto`), and the header row `sticky top-0 z-10` (`DataTable.tsx:49`) sits on top of it. The region has no `scroll-padding`.
- **Evidence.** `shots/a11y/preview-focus-under-sticky-header.png`: focus is on `order_id-34`; only the bottom 2 px of the ring shows under the header.
- **Fix.** Add `scroll-pt-10 scroll-px-2` (about the header's 40 px height) to the scrolling `div` at `DataTable.tsx:96`. Extend `tests/preview-keyboard.spec.ts` to assert that the focused cell's centre is not under the header after ArrowUp.
- Everything else about the grid is right; see §4.

**N3 (pre-existing, not measured in round 1). In the phone layout, the fixed tab bar covers controls that keyboard focus moves to.**
- **What I measured** (`keyboard3.js`, no touch, so this is also a desktop at 300–400 % zoom):
  - 390×844: **6 stops 100 % hidden** under `nav[aria-label="Primary Navigation"]`: Dashboard "Re-run Refunds by customer" and its "More actions"; Usage "Which marketing channel…"; Settings "Add key for xAI", "Try another model", "Asia/Kolkata".
  - 320×640: **17 stops 100 % hidden and 4 more 50–99 %** across Ask (ready), Data, Data › What Ask can count, Dashboard, Usage and Settings.
  - At 1440 and 1280: 0 on every page.
  - `/ask?run=…` is the only page protected, because the dock sets `scroll-padding-bottom` (180 px at 390, 220 px at 320).
- **Cause.** The tab bar is `fixed bottom-0`, 56 px plus the safe area (`AppShell.tsx:313-315`). `globals.css:296-300` gives phones `scroll-padding-top: 120px` but no `scroll-padding-bottom`.
- **Evidence.** `shots/a11y/focus-under-tabbar-390-settings.png` and `focus-under-tabbar-320-usage.png`.
- **Fix.** In the same media block, add `@media (max-width: 639.98px) { html { scroll-padding-bottom: calc(3.5rem + env(safe-area-inset-bottom) + 0.5rem); } }`. The Ask dock's inline value already includes the bar, so it keeps working.

**N4 (pre-existing, newly tested). A removed metric dims its whole row to 50 %, "Restore" button included.**
- **What I measured** (`interactive2.js`, `/data?dataset=snap_saas` → Edit definitions → Remove):
  - axe `color-contrast`, 4 nodes in light: the struck-through name, the description, the unit and the Restore button, `#888888` on white = **3.54:1**.
  - In dark, 3 nodes at **3.32:1**.
  - Also `empty-table-header` (minor): the edit column's `th` is empty.
- **Cause.** `DefinitionsTab.tsx:250` (`removed && "opacity-50"` on the `tr`) and `:239` (`...(editing ? [""] : [])`).
- **Visible result.** The one control that undoes the removal looks disabled. See `shots/a11y/removed-metric-row-light.png`.
- **Fix.**
  - Keep the line-through on the name and use `text-secondary` (4.6:1 or better) for the dimmed cells instead of row opacity.
  - Leave Restore at full strength.
  - Give the actions column an sr-only header ("Actions").
  - Unrelated, but visible in the same image: the 80 px unit field truncates "customers" to "custome".

**M4 (round 1, partly fixed). Text below 12 px.** The 10 px workspace initial is gone with the workspace switcher. Everything else is still 11 px:

| Element (source) | Where | Count (light, all runs) |
|---|---|---|
| Chart axis ticks (`ChartPlot.tsx:34,38`, `UsageBarChart.tsx:26-27`, `fontSize={11}`) | Ask answers, Dashboard, Usage | 86 |
| Phone tab-bar labels (`AppShell.tsx:323`, `text-2xs`) | every app page on phone | 65 (5 per page) |
| "Ctrl B" `kbd` (`AppShell.tsx:287`) | desktop sidebar | 13 |
| History row meta "Done · Quick · …" (`AskView.tsx:77`) | `/ask` | 12 |
| Filter-chip counts (`ui.tsx:386`) | Ask history, Dashboard | 11 |

Per page (round 1 → round 2):

| Page | Desktop | Phone |
|---|---|---|
| landing | 0 → 0 | 0 → 0 |
| ask setup | 2 → 1 | 6 → 5 |
| ask ready | 12 → 11 | 6 → 5 |
| ask `run_net` | 32 → 31 | 22 → 21 |
| data (each tab), data empty, 404 | 2 → 1 | 6 → 5 |
| dashboard | 21 → 22 | 19 → 20 |
| usage | 15 → 14 | 16 → 15 |
| settings | 5 → 1 | 8 → 5 |

`text-2xs` is still `11px` (`tailwind.config.ts:51`), and the new type-scale comment says "text from 11 to 15px", so the 11 px step is now official. **Fix:** make `2xs` 12 px (keeping 11 only for the `kbd`), and use 12 px chart ticks.

**M5 (round 1, partly fixed). Line length.**
- **Fixed for answers.** I counted characters per rendered line with a Range per character, at 1440 and 1280 (same result at both):

  | Run | Body prose (15 px, 643 px wide) | Lead sentence (17 px, 729 px wide) | Round 1 |
  |---|---|---|---|
  | `run_net` | **80** | – | 108 |
  | `run_customers` | – | **85** | – |
  | `run_fees` | – | **64** | – |
  | `run_payouts` | – | **62** | – |

  The `max-w-[68ch]` at `SafeMarkdown.tsx:412` works. 68ch of "0" glyphs is about 80–85 real characters, which is under 90 but above the 75 the round-1 fix aimed for.
- **Not fixed, and two got longer**, because the flatter Data panel is wider (749 → 806 px):

  | Text | Round 1 | Round 2 | Source |
  |---|---|---|---|
  | Notes intro | 118 | **127** | `NotesTab.tsx:72` |
  | Details "This is the only version…" | 118 | **130** | `VersionsTab.tsx:20` |
  | Landing providers footnote | 112 | 114 | `LandingView.tsx:558` |
  | Data empty connector note | 105 | 101 | `ConnectSource.tsx:368` |
  | Settings intro | 94 | 100 | `SettingsView.tsx:553` |
  | Data and Usage page subtitles | 96–97 | 96–97 | `PageHeader` |

- **Fix.** Put the same `max-w-[68ch]` (or `max-w-prose`) on those paragraphs.

**M6 (round 1, not fixed). Text-field focus is still the weakest indicator.** `inputBaseCls` (`ui.tsx:131`) is unchanged: the border changes from border-strong to focus (**1.24:1** light, **1.22:1** dark) and adds a `ring-focus/15` halo (**1.20 / 1.18**). Every other focus style is a 2 px `#257DE0` ring. **Fix:** `focus:ring-2 focus:ring-focus` (or `/60`).

### LOW

- **L1 (not fixed).** `landmark-unique`: still 4 nodes, one per desktop/phone × light/dark on `/ask?run=run_net`, and also on `run_fees`. The region was renamed from "Answer verification" to "Answer checks" (`AnswerVerification.tsx:43`) but every turn still uses the same label. Fix: `aria-labelledby` pointing at the turn's own "3 of 3 checks passed" summary, or append the question number.
- **L2 (not fixed, now measured twice).** With `reducedMotion: "reduce"`:
  - switching turns in the Ask history fired `scrollIntoView({behavior:"smooth"})` ×2 (`AskView.tsx:454`);
  - "Import new version" on Data fired 1 smooth scroll (`ConnectSource.tsx:345`). I measured this by giving the mock's snapshot a `reimport`.

  Fix: reuse the landing page's `scrollBehavior()` helper (`LandingView.tsx:110`).
- **L3 (not fixed).** Under reduced motion the Dashboard's running pin shows a frozen `animate-spin` ring and `animate-pulse` dot (duration 1e-05 s × 1, `globals.css:302-310`). Exempt `[data-spinner]`, or swap the spin for a slow opacity pulse.
- **L4 (not fixed).** `/data?dataset=…` still focuses the dataset `<h3>` on load (`DatasetPanel.tsx:111-116`, triggered by `DataView.tsx:27-35`). The first Tab goes to "Ask about this data", so the skip link and sidebar are skipped; `/data` with no parameter starts on `<body>`. Fix: only reveal and focus on an in-page selection, not on the initial URL parameter.
- **L5 (unchanged, acceptable).** In an Ask thread the Tab order is thread → follow-up suggestions → composer → New question → history. The history rail is on the left from 1280 px, so it comes last; "Jump to question history" is the first stop in `<main>`.
- **L6 (not fixed).** Faint control edges in dark mode. All 110 token pairs are byte-identical to round 1: dark input border vs fill **2.93:1**; secondary-button edge 1.61–2.62:1.
- **L7 (partly fixed).** WCAG 1.4.12 text spacing: Usage question links (`line-clamp-2`, `UsageView.tsx:627`) clip **1 item on desktop (was 1) and 0 on phone (was 3)**, because the phone table is now stacked. Nothing else clipped; 320 px reflow overflow: none.
- **L8 (not fixed).** `prefersReducedMotion()` is read once when each canvas is created (`LandingCloud.tsx:37`, `LandingPath.tsx:62`, `:276`), so turning reduced motion on during a visit takes a reload.
- **N5 (new, landing, motion on).** In "How it works", the answer figure (44 px "₹3,000") is drawn at `opacity-30` until the stream reaches it (`LandingPath.tsx:351`): **1.96:1** light and **2.49:1** dark. Large text needs 3:1. Measured with the path's top at 95/80/70/60 % of the window; it is lit at 50 %. The stream now stops 3.25 s after scrolling stops, so a reader who stops in that band keeps a dim figure. See `shots/a11y/landing-how-dimmed-answer-70pct.png`. Fix: `opacity-60` as the unlit state (about 4:1).
- **N6 (new, landing).** On a phone, the cloud redraws **60 times a second while a finger rests on it** after a small sideways drag, and 0 after lifting. A touch pointer keeps `pointer.on` true until `pointerup` (`LandingCloud.tsx:185,228-245`). Apply the round-1 idea of a `lastMoveAt` cutoff to touch. Note how M2 was fixed: `onMove` now ignores `pointerType === "mouse"`, so a mouse no longer turns the cloud at all.
- **N7 (new, stacked tables).** Column labels are spoken twice on phones. The `td[data-label]::before` text is exposed (the accessibility tree has `cell "Unit INR"`, `row "gpt-5.1 OpenAI Calls 142 Tokens 1,840,000 …"`), and the visually hidden `thead` still supplies the same column header. A screen reader moving across cells hears "Calls, Calls 142". Fix: `content: attr(data-label) / "";` (CSS alt text, which removes it from the accessibility tree), or render the label as an `aria-hidden` span.
- **N8 (new, Data preview).** Empty cells are reachable buttons named "null" with `aria-disabled` (`PreviewTab.tsx:62,70`). Fine for sighted users, but a screen reader hears "null, button, dimmed". Fix: `aria-label="Empty"`.
- **N9 (landing, phone).** The hero question field is 223×40 px, and the footer links "Ask", "FAQ", "Data" and "Usage" are 23–39 px wide by 44 tall. These are the only targets under 44 px on any phone page. WCAG 2.5.8 passes.
- **Tests.** `tests/accessibility.spec.ts` still runs axe without `wcag22aa` and checks overflow only on `/data`. Neither the `/ask` overflow (H2) nor any of N1–N3 is guarded. Worth adding: a 390 px no-overflow loop over all pages, a "no focused element has an invisible box" check, and a "focused element not under fixed bars" check.

---

## Verification of round-1 findings

| # | Round-1 finding | Status | Evidence (round 2 measurement) |
|---|---|---|---|
| H1 | Every preview cell is a Tab stop (1,203 presses for 100×12) | **Fixed** (new caveat N2) | 1 cell in the Tab order (mock: 18 cells; stress: 1,200 cells). 4 presses from the first tab to leave the table (`grid.js`), 5 by round 1's `stress.js`, was 1,203. Arrow keys, Home/End, Ctrl+Home/End, PageUp/PageDown (10 rows) all land on the expected cell (13/13). Enter and Space open; Escape returns to the same cell with `:focus-visible`; Shift+Tab returns to the last-used cell. Phone cells are 44 px tall (were 19.5). |
| H2 | `/ask` 8 px wider than a phone | **Fixed** | `scrollWidth` = `clientWidth` at 320, 360, 390, 640, 700, 768 and 1024 on all 14 states. The dot grid is now `-inset-x-4 sm:-inset-x-5 md:-inset-x-6` (`AskView.tsx:940`). The tab bar measures 78×56 on every page. |
| H3 | Focus hidden behind the docked composer | **Fixed** | 0 of 45 stops covered at 1440×900 and 1280×720 (round 1: 3 and 4). `scroll-padding-bottom` is 132 px, kept in step by a ResizeObserver (`AskView.tsx:422-442`). "Show data" now stops exactly at the dock's top edge with its whole ring visible (`shots/a11y/focus-above-dock-1440.png`). |
| H4 | 404 "Go to Ask" unstyled | **Fixed** | Solid ink button, 89×32 on desktop and 89×44 on phone (was a 64×21 bare link). `not-found.tsx` is now `"use client"`. `shots/a11y/notfound-cta-desktop.png`. |
| M1 | Path stream at 60 fps forever | **Fixed** | Stops **3.25 s** after scrolling stops (13 buckets of 15–16 draws per 250 ms, then 0). A nudge after it has arrived costs 0. Idle in view: 0 rAF/s, 0.8 % main thread (was 60 rAF/s, 6.3 %). That is under the 5 s of WCAG 2.2.2. |
| M2 | Cloud at 60 fps with the pointer resting | **Fixed** (by dropping mouse interaction) | Mouse resting on the cloud: 0 draws/s, 0 % (was 60/s, 12.8 %). A finger resting: 60/s (N6). |
| M3 | 63 % of phone targets under 44 px | **Fixed** | 5 of 290 under 44, all on the landing page (N9); 0 on every app page. Buckets: <24: 1, 24–31: 2, 32–39: 1, 40–43: 1, ≥44: 285. Citation chips: 6 at 20×18 (26×24 with `::after`), spacing OK, and inline-text targets are exempt under 2.5.8. The theme toggle is 32×32 with a 44×44 `::before`. |
| M4 | Text below 12 px | **Partly fixed** | 10 px gone; 11 px everywhere else (table above). |
| M5 | Line length | **Partly fixed** | Answers 108 → 80–85. Notes/Details 118 → 127/130 (worse). |
| M6 | Weak text-field focus | **Not fixed** | 1.24 / 1.20:1, same class. |
| L1 | `landmark-unique` | **Not fixed** | 4 nodes; renamed but still duplicated. |
| L2 | Smooth scrolls ignore reduced motion | **Not fixed** | Ask ×2 and Data re-import ×1 smooth under `reduce`. |
| L3 | Frozen spinner | **Not fixed** | `spin` and `pulse` 1e-05 s × 1. |
| L4 | `/data?dataset=` moves focus on load | **Not fixed** | Initial `activeElement` is the `H3` "Payments sample" (`tabindex=-1`). |
| L5 | Ask Tab order differs from visual order | Unchanged (acceptable) | thread → suggestions → composer → history. |
| L6 | Faint control edges in dark | **Not fixed** | Tokens identical (0 of 110 pairs changed). |
| L7 | Text spacing clips Usage question links | **Partly fixed** | Desktop 1 (was 1); phone 0 (was 3). |
| L8 | Reduced motion read once | **Not fixed** | Same `const still = prefersReducedMotion()`. |

Tally: **Fixed 7** (H1–H4, M1–M3) · **Partly fixed 3** (M4, M5, L7) · **Not fixed 7** (M6, L1–L4, L6, L8) · **Unchanged / acceptable 1** (L5).

---

## 1. axe-core

Tags: `wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa, best-practice`.

| Rule | Impact | Tag | Nodes | Where | Round 1 |
|---|---|---|---|---|---|
| `landmark-unique` | moderate | best-practice | 4 (1 per combination) | `/ask?run=run_net`, desktop/phone × light/dark; `section[aria-label="Answer"] > .mt-4[aria-label="Answer checks"]` | same 4 nodes |

**No WCAG violation in any of the 56 combinations.** Axe could not decide 310 nodes over 22 runs (round 1: 313 over 26). Of those:
- 278 are text over canvas or SVG;
- 26 are content under the phone header or tab bar;
- 4 are short text and 2 are gradients.

**Overlays and states** (`interactive2.js`, light and dark). For each: where focus goes when it opens, then after Esc.

| Overlay or state | On open | After Esc | axe |
|---|---|---|---|
| Evidence drawer | Close | the citation chip | 0 |
| Answer menu | first item | More actions | 0 new |
| Cell modal | Close | FEE-001 | 0 |
| More sources | trigger (disclosure) | trigger | 0 |
| Manage key | its input | – | 0 |
| Landing phone menu | Menu | Menu | 0 |
| Usage Provider select (new) | combobox | – | 0 |
| `run_failed`, `run_customers`, `run_payouts` | – | – | 0 |
| `run_fees` | – | – | `landmark-unique` only |
| **Removed-metric row** | – | – | **`color-contrast` ×4 light / ×3 dark, `empty-table-header` ×1** (N4) |

**Lowest passing text contrast** (axe `passes` data, per run): light **4.60:1** and dark **4.87:1**, unchanged.
- Light 4.60:1: the 11 px history meta, and now also the 12 px "fees +3 more" on Data's selected dataset row (`#676662` on `#E7E6E2`). Data tabs therefore dropped from 4.91 to 4.60.
- Dark 4.87:1: the unselected "Deep" segment.

## 2. Horizontal overflow (`document.documentElement.scrollWidth > clientWidth`)

| Width | Round 1 | Round 2 |
|---|---|---|
| 1024 | 0/14 | **0/14** |
| 768 | 0/14 | **0/14** |
| 700 | 2/14 (+4 px) | **0/14** |
| 640 | 2/14 (+4 px) | **0/14** |
| 390 | 2/14 (+8 px) | **0/14** |
| 360 | 2/14 (+8 px) | **0/14** |
| 320 | 2/14 (+8 px) | **0/14** |

Inner horizontal scrollers, as intended:
- Data has 1–2 per tab, including the tab strip.
- Usage has 1 on phones, down from 3: By model and Questions are now stacked, so only Tool calls scrolls. It has 3 from 640 px up.
- The 100×12 stress preview does not overflow the page at 1440 or 390.

## 3. Touch targets (phone 390×844, `pointer: coarse`)

"Effective" counts an absolutely positioned `::before` or `::after` hit area. In each cell: total targets / under 44 px / under 24 px visual / failing 2.5.8 spacing.

| Page | Round 1 | Round 2 | Smallest in round 2 |
|---|---|---|---|
| landing | 29 / 6 / 1 / 0 | 29 / **5** / 1 / 0 | footer "Ask" 23×44; hero field 223×40 |
| ask setup | 11 / 4 / 0 / 0 | 10 / **0** / 0 / 0 | – |
| ask ready | 16 / 8 / 0 / 0 | 15 / **0** / 0 / 0 | – |
| ask `run_net` | 33 / 27 / 6 / 0 | 32 / **0** / 0 / 0, plus 6 citation chips at 26×24 effective | – |
| data – Your data | 69 / 60 / 49 / 0 | 37 / **0** / 0 / 0 | cells 82–102×44 |
| data – What Ask can count | 23 / 13 / 0 / 0 | 21 / **0** / 0 / 0 | – |
| data – Columns | 21 / 11 / 0 / 0 | 19 / **0** / 0 / 0 | – |
| data – Notes | 22 / 13 / 0 / 0 | 21 / **0** / 0 / 0 | – |
| data – Details | 21 / 11 / 0 / 0 | 20 / **0** / 0 / 0 | – |
| data – empty | 11 / 1 / 0 / 0 | 10 / **0** / 0 / 0 | – |
| dashboard | 20 / 14 / 4 / 0 | 19 / **0** / 0 / 0 | – |
| usage | 35 / 27 / 0 / 0 | 29 / **0** / 0 / 0 | – |
| settings | 28 / 21 / 0 / 0 | 27 / **0** / 0 / 0 | – |
| 404 | 8 / 2 / 1 / 0 | 7 / **0** / 0 / 0 | – |
| **Total** | **347 / 218 (63 %) / 61 / 0** | **296 / 5 (1.7 %) / 1 / 0**, citation chips separate | |

The drop in totals is the workspace switcher (1 per page) and the 49 → 18 preview cells: the fees table has 3 rows, versus the old 7-row mock.

## 4. Keyboard

**Tab walk** (round 1's `keyboard.js`: `/ask` ready light and dark, `/ask?run=run_net`, `/data?dataset=snap_sample` light and dark, `/settings`, landing):
- **272/272 stops show focus.** 260 use the global 2 px `#257DE0` outline. The other 12 have a transparent outline plus a ring: the composer's inset ring and the cell's `ring-2`. Round 1 had 54 of those, 46 of them cells.
- **Skip link:** the first stop. It is now 124×35 when shown (was 93×20). Enter, then Tab, lands inside `<main>` on `/ask`, `/ask?run`, `/settings` and `/` (4/4). `/data?dataset=` still bypasses it (L4).
- **Order:**
  - Sidebar: logo → 5 nav links → theme → Collapse (no workspace stop now).
  - `/ask` ready: Jump to question history → question → Quick/Deep → dataset → Prefer → 3 suggestions → New question → Search history → filters → history.
  - Settings: section links → providers row by row → Prefer → fallback → budget → step models → time zone → Advanced.
  - All logical.

**Data preview grid** (`grid.js`, 1440×900):

| Check | Round 1 | Round 2 |
|---|---|---|
| Tab stops in the table | 1 per cell (49 mock / 1,200 stress) | **1** (roving `tabindex`) |
| Tab presses, first dataset tab → past the table | 1,203 (stress) | **4** (tabs → tab panel → table picker → cell → out) |
| ArrowRight / ArrowDown / End / Home | – | 0:1 / 1:1 / 1:11 / 1:0 ✓ |
| Ctrl+End / Ctrl+Home | – | 99:11 / 0:0 ✓ |
| PageDown ×2 / PageUp / ArrowUp | – | 10:0, 20:0 / 10:0 / 9:0 ✓ |
| ArrowUp at row 0, ArrowLeft at column 0 | – | stays ✓ |
| Enter | opens | opens the dialog, focus on Close ✓ (Space also opens) |
| Escape | – | dialog closed, focus back on the **same** cell, `:focus-visible` ✓ |
| Shift+Tab back into the table | – | returns to the last-used cell ✓ |
| Empty cell + Enter | – | opens nothing (`aria-disabled`) ✓ |
| Focused cell hidden while navigating | – | **5 of 40 ArrowUp steps 100 % under the sticky header; 5 more 60 %** (N2) |
| Table semantics | table | still `table` / `columnheader` / `cell` with a button inside; no `role="grid"` (fine: the visible hint says "the arrow keys move between cells") |
| DOM, 100×12 preview | 2,767 desktop / 2,751 phone | **2,743 / 2,729** |

**Focus hidden behind sticky or fixed bars** (`keyboard2.js` + `keyboard3.js`, every Tab stop sampled on a 5×5 grid):

| Viewport | Round 1 | Round 2 |
|---|---|---|
| 1440×900, `/ask?run=run_net` | 3 fully hidden | **0** |
| 1280×720, `/ask?run=run_net` | 1 fully + 3 at 40 % | **0** |
| 1440 and 1280, all 7 app pages | – | **0** |
| 390×844 without touch (≈ zoomed desktop) | not measured | **6 fully hidden** (Dashboard 2, Usage 1, Settings 3), all under the tab bar (N3) |
| 320×640 without touch | not measured | **17 fully + 4 partly hidden** (N3); 4 more on Usage's invisible sort buttons (N1) |

## 5. Text size and line length

See M4 and M5. The landing page has no text below 12 px at either width, as in round 1. The hero figcaption is a single centred line of 95 visible characters at 1440; my counter reported 169 because it includes an sr-only sentence, so I did not count it as a finding.

## 6. Contrast

**Semantic tokens** (`tokens.js`, WCAG relative luminance): **all 110 pairs are byte-identical to round 1**, so round 1's §6 table stands. The ones still below their bar:
- secondary on 7 % ink over the sidebar (unused): 4.39;
- border-strong if it were used as text: 3.07–3.54 (it isn't);
- dark input border vs fill: 2.93;
- secondary-button edge: 1.61–2.62;
- input focus state change: 1.24 / 1.22, and halo: 1.20 / 1.18;
- focus blue if it were used as link text: 3.82–4.30 (it isn't).

**New elements** (`contrast-new.js`, measured in the page with alpha compositing):

| Element | Light | Dark | Needs |
|---|---|---|---|
| "How it works" band vs page (`bg-panel` on canvas) | 1.08:1 (`#EFEDE8` on `#F7F6F2`) | 1.16:1 | decorative; it barely reads as a band in light |
| Lowest text in the band ("Net sales in October, after refunds", 13 px secondary) | **4.91** | **6.91** | 4.5 |
| Worked-answer lines: "Paid orders" / "Refunds" labels (body) | 6.52 | 8.43 | 4.5 |
| Worked-answer lines: "· 4 rows" and the footnote (secondary, 12–13 px) | 4.91 | 6.91 | 4.5 |
| Worked-answer lines: amounts (ink) | 16.14 | 13.20 | 4.5 |
| Answer figure before the stream arrives (`opacity-30`, 44 px), motion on | **1.96** | **2.49** | 3 (large) — N5 |
| Closing CTA band vs page | 17.46 (ink band) | 1.31 (popover tile with a 15 % ink edge) | – |
| CTA body text (`text-canvas/75`; dark `text-body`) | 10.02 | 7.45 | 4.5 |
| CTA heading | 17.46 | 11.66 | 3 |
| CTA buttons' text | 17.46 | 11.66–15.28 | 4.5 |
| Focus ring on the CTA band, and vs the filled button | 4.58 and 3.82 | 3.28 and 3.55 | 3 |
| Stacked-table labels (`td[data-label]::before`, 12 px muted on surface) | **5.75** | **7.51** | 4.5 (axe can't see pseudo-elements, so measured directly) |
| Logo tiles, dark: cream tiles (Anthropic, Gemini, Sheets) | – | now panel `#262522`; Anthropic mark turns ink, 13.2:1; Gemini mark `#8E75B2` 3.90:1; Sheets 5.02:1 | logos: no requirement |
| Logo tiles, dark: near-black tiles (NVIDIA `#1A1A1A`, Supabase, Airtable, OpenAI, xAI) | – | tile vs page 1.02–1.26:1, framed only by the hairline (1.16–1.24); marks 7.2–21:1 | cosmetic |
| Logo tiles, brand fills | HubSpot white on `#FF7A59` 2.57; Groq 3.45; S3 4.52; Sheets green on white 3.06 | same | brand marks; exempt |

## 7. Performance

**DOM elements per page**, round 1 → round 2 (light; dark within ±9):

| Page | Desktop | Phone |
|---|---|---|
| landing | 418 → 394 | 412 → 395 |
| ask setup | 222 → 197 | 205 → 190 |
| ask ready | 284 → 257 | 263 → 248 |
| ask `run_net` | 589 → 575 | 560 → 553 |
| data – Your data | 374 → 274 | 352 → 263 |
| data – count | 312 → 279 | 287 → 258 |
| data – columns | 320 → 289 | 307 → 282 |
| data – notes | 261 → 237 | 255 → 225 |
| data – details | 329 → 298 | 311 → 291 |
| data empty | 220 → 198 | 206 → 187 |
| dashboard | 409 → 399 | 387 → 377 |
| usage | 547 → 528 | 521 → 508 |
| settings | 358 → 336 | 345 → 326 |
| 404 | 174 → 157 | 161 → 143 |
| 100×12 preview | 2,767 → 2,743 | 2,751 → 2,729 |

**Console:** 0 errors, 0 warnings and 0 page errors on all 56 runs and all overlay runs. The only entry is the 404 document status on `/does-not-exist`.

**Landing canvases** (1440×900, 1× DPR; `perf.js`, `perf3.js`, `perf4.js`):

| Scenario | Round 1: draws/s, rAF/s, main thread | Round 2: draws/s, rAF/s, main thread |
|---|---|---|
| Top of page, idle, pointer away | 0, 0, 0.1 % | 0, 0, 0.1 % |
| **Mouse resting on the cloud** | **60, 60, 12.8 %** | **0, 0, 0 %** |
| Wheel-scrolled away / pointer moved | 0 | 0 |
| **"How it works" in view, idle; and 10 s later** | **60, 60, 6.3 %** | **0, 0, 0.8 %**; 0 |
| Path right after a reader-paced wheel scroll | – | 60/s for 3.25 s, then 0 (3.3 % over the 6 s window) |
| Footer in view | 0 | 0 |
| Path in view, tab in background | ~1 rAF/s | ~1 rAF/s |
| Phone: finger resting on the cloud after a small drag | – | **60/s** until lift, then 0 (N6) |
| Reduced motion, every scenario | 0 | 0 |

## 8. `prefers-reduced-motion` (`motion2.js`)

| Check | `no-preference` | `reduce` | Round 1 `reduce` |
|---|---|---|---|
| Landing animations 300 ms after load | 33 | **0** | 0 (of 34) |
| Landing `.reveal` blocks | 14 hidden for reveal | **14 static** | 16 static |
| Animations still running 3 s after load | 0 | 0 | – |
| Landing rAF when idle / path in view / mouse on cloud | 0 / 0 after 3.25 s / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Landing in-page link scroll | smooth | **auto** ✓ | auto ✓ |
| Ask: switching turns in history (`AskView.tsx:454`) | smooth ×2 | **smooth ×2 ✗** | smooth ✗ |
| Data: Import new version (`ConnectSource.tsx:345`) | smooth | **smooth ✗** (now measured) | by code reading ✗ |
| Dashboard spinner and pulse | `spin` 1 s ∞, `pulse` 2 s ∞ | frozen (1e-05 s × 1) ✗ (L3) | frozen ✗ |

The landing page is still exemplary. The app still has the same two JS smooth scrolls and the frozen spinner.

---

## What is genuinely good now (keep it)

- **The touch work is complete, not cosmetic.** `coarseTallCls` and `coarseSquareCls` are built into every shared control (`ui.tsx:30-32`), so app pages went from 218 targets under 44 px to 0. Mouse sizes are unchanged at 1440. The 32 px theme toggle gets a 44×44 `::before`.
- **The data preview is a proper keyboard widget.**
  - It is one Tab stop instead of 1,200, and every navigation key lands where it should (13/13).
  - Enter, Space and Escape do the right thing, and focus comes back to the exact cell.
  - Shift+Tab remembers your place, and empty cells are reachable but inert.
  - It is covered by `tests/preview-keyboard.spec.ts`.
- **The docked composer fix is robust.** The scroll padding tracks the dock's real height with a ResizeObserver (132 px desktop, 180 px phone, 220 px at 320). Focus sits exactly at the dock's edge with the ring fully visible, at both desktop sizes.
- **No page overflows at any width from 320 to 1024**, and the 404 call to action is a real button.
- **Stacked tables on phones keep their semantics.** Chromium still exposes `table` / `row` / `columnheader` / `cell` with `display: grid` rows. The labels are 5.75:1 (light) and 7.51:1 (dark), and no figure sits off-screen.
- **Landing motion now costs nothing at rest.**
  - The path stops 3.25 s after scrolling stops, which is within WCAG 2.2.2's 5 s.
  - The cloud is idle when the mouse rests on it.
  - Reduced motion is still drawn static and complete.
- **Contrast discipline held through a rebrand.** The tokens are untouched, the lowest real text is still 4.60 (light) and 4.87 (dark), and every new surface checks out:
  - the How it works band: 4.91 or better;
  - the worked answer: 4.91–16.14;
  - the CTA band: 7.45 or better;
  - dark logo tiles: Anthropic's mark now reads at 13.2:1 instead of glaring.
- **Still 0 WCAG violations on 56 combinations and 0 console errors**, with 3–25 % smaller DOMs on every page.

## Artifacts

- **Scripts** in `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/a11y2/`:
  - Round-1 scripts, re-run unchanged: `audit.js`, `keyboard.js`, `keyboard2.js`, `contrast-pass.js`, `tokens.js`, `perf.js`, `perf3.js`, `stress.js`, `reflow.js`. `probes.js` is extended for `::after` and citation chips.
  - New scripts: `grid.js`, `grid-h.js`, `keyboard3.js`, `stackfocus.js`, `overflow-all.js`, `lines.js`, `contrast-new.js`, `interactive2.js`, `motion2.js`, `perf4.js`, `shots.js`, `analyze.js`, `analyze-targets.js`.
- **Raw data** in `…/a11y2/out/`: `audit.json` (56 runs), `grid.json`, `keyboard.json`, `keyboard3.json`, `overflow-all.json`, `lines.json`, `contrast-new.json`, `contrast-pass.json`, `tokens.json`, `interactive2.json`, `motion2.json`, `perf4.json`, and the `*.log` files.
- **Evidence** in `/home/user/analytics/design-review/round2/shots/a11y/`:
  - `stacked-sort-focus-invisible-390.png`
  - `preview-focus-under-sticky-header.png`
  - `focus-under-tabbar-390-settings.png`
  - `focus-under-tabbar-320-usage.png`
  - `removed-metric-row-light.png`
  - `landing-how-dimmed-answer-70pct.png`
  - `focus-above-dock-1440.png`
  - `notfound-cta-desktop.png`
