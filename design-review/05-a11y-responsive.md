# 05 — Accessibility, responsive and front-end quality audit (measured)

Every number below comes from Playwright runs against the production build at `http://127.0.0.1:3000`, with the API mocked by `mock.js` (`install(page, "full" | "none")`). Chromium is `/opt/pw-browsers/chromium` and axe-core is 4.10.3 via `@axe-core/playwright`.

**What was covered:** 14 page states × light and dark × desktop 1440×900 and phone 390×844 (`isMobile` + `hasTouch`, so `pointer: coarse` matches), which is **56 audited combinations**. The 14 states are:
- `/`
- `/ask` in three states: setup with `"none"`, ready, and `?run=run_net`
- `/data?dataset=snap_sample` with each of its 5 tabs
- `/data` empty with `"none"`
- `/dashboard`, `/usage`, `/settings`
- `/does-not-exist`

I also ran:
- overflow checks at 1024, 768, 700, 640, 390, 360 and 320 px
- 7 open overlays (dialogs and menus) in both themes
- a stress preview of 100 rows × 12 columns
- a WCAG 1.4.12 text-spacing check
- landing-page CPU and requestAnimationFrame (rAF) counts

Scripts and raw JSON are in `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/a11y/`. Evidence images are in `/home/user/analytics/design-review/shots/a11y/`.

Unless a run says otherwise, axe, text and target runs used `reducedMotion: "reduce"`. That makes the landing page's reveal-on-scroll content visible to axe; the motion section tests both settings.

---

## Scorecard

| Area | Result |
|---|---|
| axe (WCAG 2.0/2.1/2.2 A+AA plus best-practice), 56 combinations | **0 WCAG violations.** 1 best-practice rule (`landmark-unique`, 4 nodes, only on `/ask?run=run_net`) |
| axe on 7 open overlays × 2 themes | 0 new violations. Dialogs, drawer and menus (4/4): focus moves in on open and returns to the trigger on Esc. Disclosures keep focus on their trigger; the inline key editor focuses its field |
| Lowest text contrast found on real pages (axe pass data) | **4.60:1** light, **4.87:1** dark. Nothing below 4.5 |
| Page-level horizontal overflow | **2 of 14 states overflow on phones** (`/ask` setup and ready, +8 px). None at 1024 or 768 |
| Phone touch targets (347 measured) | 218 (63%) below 44 px. 61 below 24 px visually, **0 genuine WCAG 2.5.8 failures** |
| Keyboard focus visible (276 Tab stops, 7 runs) | 276/276 visible. **3 stops fully hidden behind the docked composer** (WCAG 2.4.11) |
| Skip link | First Tab stop on every page tested. Activating it puts the next Tab inside `<main>` (4/4). On `/data?dataset=` focus starts on the dataset heading, so the skip link is bypassed (L4) |
| Text below 12 px | 2–32 elements per page (all 10–11 px). The 11 px phone tab-bar labels appear on every app page |
| DOM size | 159–589 elements per page. 2,767 with a realistic 100×12 preview |
| Console errors/warnings | **0** on all 56 runs, apart from the expected 404 document status on the 404 page |
| Landing animation when idle | Cloud: **0 rAF/s** when untouched. Path stream: **60 rAF/s forever while on screen** (~6% main thread). Cloud with the pointer resting on it: 60 rAF/s (~13%) |
| `prefers-reduced-motion` | Landing: fully honoured (0 animations, 0 rAF/s). App: CSS honoured, but **2 JS smooth scrolls ignore it** |

---

## Findings, ranked

### HIGH

**H1. Every cell of the data preview is a separate Tab stop: 1,203 presses to get past a 100-row table.**
- **What I measured.** `PreviewTab.tsx:46-58` wraps every non-null cell in a `<button>`. With the mock (7 rows × 7 columns) that is already 49 stops on the first tab of `/data?dataset=…` (Tab stops 18–40+ in `keyboard.json` are all cells). The app requests `PREVIEW_ROWS = 100` (`lib/api/snapshots.ts:38`). In the 100×12 stress run, the page had **1,200 cell buttons, 1,224 tabbable elements and 2,767 DOM elements**, and it took **1,203 Tab presses** from the first dataset tab to get out of the table.
- **Impact.** A keyboard or switch user cannot practically reach anything below the preview. On phones the cell buttons are 19.5 px tall (they cover only the text line, not the 41 px row). They pass WCAG 2.5.8 only through its spacing exception.
- **Evidence.** `shots/a11y/focus-cell-data.png` shows the focus ring, which is fine. The stop count comes from `stress.js`.
- **Fix.** Make the table one Tab stop using the ARIA grid pattern (`role="grid"`, roving `tabindex`, arrow keys, Enter opens the inspector). Alternatively, make only truncated or long cells (`truncated === true`) interactive and let a click on the row or cell open the inspector. Make the hit area the whole `td`, not just the text line.

**H2. `/ask` (setup and ready) is 8 px wider than a phone screen, which pushes the tab bar's labels off screen.**
- **What I measured.** `scrollWidth` is 398 against a `clientWidth` of 390. It also overflows at 320 (328), 360 (368), 640 (644) and 700 (704). No other page overflows at any width I tested.
- **Cause.** The dot grid `div.bg-dot-grid … absolute -inset-x-6` at `features/ask/AskView.tsx:932` sits inside `<main>`, whose padding is `px-4` (16 px) below 640 and `sm:px-5` (20 px) at 640–767. The grid's 24 px negative inset sticks out by 8 px and then 4 px. From 768 up, `md:px-6` makes it exact, which is why 768 and 1024 are clean.
- **Visible result in Chromium mobile emulation.** The layout viewport becomes 398×862, so the fixed bottom tab bar's bottom 18 px fall below the visible screen and its labels ("Ask", "Data"…) are cut off. The Settings icon also sits against the edge. Compare `shots/a11y/tabbar-ask-phone-cut-2x.png` with `shots/a11y/tabbar-dashboard-phone-ok-2x.png`, and see the full frame in `shots/a11y/ask-phone-viewport.png`. On iOS Safari, an overflow like this makes the page pan sideways.
- **Fix.** Use `-inset-x-4 sm:-inset-x-5 md:-inset-x-6`, or `inset-x-0`, or add `overflow-x-clip` to the hero `<header>`. Add a 390 px no-overflow assertion for `/ask` to `tests/accessibility.spec.ts`; it currently checks only `/data`.

**H3. In an Ask thread, keyboard focus lands on controls hidden behind the docked composer (WCAG 2.2 SC 2.4.11, AA).**
- **What I measured.** At 1440×900 on `/ask?run=run_net`, Tab stops "Show data", "View source query" and "Verified 3 of 3 checks…" are **100% covered**: a 5×5 grid of `elementFromPoint` samples all hit the composer card. At 1280×720, "Show data" is 100% covered and "Pinned · open Dashboard", "More actions" and "Technical details" are 40% covered.
- **Cause.** The composer dock is `sticky … sm:bottom-0`, 132 px tall (`AskView.tsx:1063`), and the page has no `scroll-padding-bottom`. When the browser scrolls a focused element "into view", the sticky dock still sits on top of it.
- **Evidence.** `shots/a11y/focus-hidden-under-composer-1440.png` shows focus on "Show data", which cannot be seen.
- **Fix.** While a thread is open, give the page's scroll container `scroll-padding-bottom` equal to the dock height (about `9rem`). Or put `scroll-mb-36` on focusable elements inside the thread.

**H4. The 404 page's "Go to Ask" call to action renders as unstyled plain text.**
- **What I measured.** It is a bare `<a href="/ask">` measuring 64×21 px, with no button fill, no underline and no class. See `shots/notfound-desktop.png`. On a phone it is a 21 px tall target.
- **Cause.** `app/not-found.tsx:2,9` is a Server Component that imports `btn` from `components/ui.tsx`, which starts with `"use client"`. On the server, non-component exports of a client module are client references, so `btn.primary` is `undefined`. The built `.next/server/app/_not-found.html` contains `"className":"$undefined"`.
- **Impact.** The page's only way forward looks like plain text. Its only visual cue is ink versus secondary text colour, which is a risk under WCAG 1.4.1.
- **Fix.** Move the class-string constants (`btn`, `btnSm`, `cardCls`, …) into a module without `"use client"` (for example `components/styles.ts`) and re-export them from `ui.tsx`. Or add `"use client"` to `not-found.tsx`. `app/error.tsx` imports the same object but is a client component, so it is fine.

### MEDIUM

**M1. The "How it works" stream on the landing page never stops while it is on screen.**
- **What I measured.** Counting `clearRect` calls per canvas (`perf3.js`), the path canvas redraws at **60 per second for as long as the section is visible**: still 60/s after 10 s of no input. That costs 6.0–7.1% of the main thread at 1×DPR (`Performance.getMetrics` TaskDuration).
- **Cause.** `LandingPath.tsx:162-167`: `frame = visible ? requestAnimationFrame(loop) : 0`.
- **Impact.** For anyone who has not set reduced motion, this is perpetual decorative motion running alongside text, with no pause. That fails **WCAG 2.2.2 Pause, Stop, Hide (Level A)**, which covers animation lasting more than 5 s. It also contradicts the design doc: the landing page is allowed "longer, softer moves", but motion should happen "once". Off screen and in a background tab it correctly drops to 0 and about 1 rAF/s.
- **Fix.** Once `reach` reaches 1, let the motes flow for about 4 s and then draw them still (as the reduced-motion branch already does). Or stop after N trips, or offer a pause control.

**M2. The landing cloud runs a 60 fps loop whenever the mouse simply rests on it.**
- **What I measured.** With the pointer still on the cloud for 2.5 s or more: **60 draws/s and 12.8% main thread**, with 2,600 dots redrawn each frame even though nothing moves. It stops (0/s) when the pointer leaves or the page is wheel-scrolled away, and it is **0 rAF/s when untouched**. Scrolled off screen: 0/s. Footer in view: 0/s.
- **Cause.** `LandingCloud.tsx:177` keeps the loop alive on `|| pointer.on`.
- **Fix.** Record `lastMoveAt` in `onMove` and replace `pointer.on` with `pointer.on && now - lastMoveAt < 250`. Movement and turning already keep the loop alive while anything is actually moving.

**M3. Phone touch targets do not follow the design's own 44 px rule for coarse pointers.**
- **What I measured.** `matchMedia("(pointer: coarse)")` is true in every phone run. Of 347 visible interactive elements across 14 states, **218 (63%) are under 44 px** in their smaller dimension.
  - By smaller dimension: <24 px: 61; 24–31: 48 (mostly 28 px); 32–39: 78 (mostly 32 px); 40–43: 31 (the 40 px tabs); ≥44: 129.
- **Cause.** `docs/design.md` says touch screens get 44 px targets via `coarseTallCls` / `touchAreaCls`. A grep shows those helpers are used only in `features/landing/*` and `ThemeToggle.tsx`; there are 0 uses in ask, data, dashboard, usage or settings.
- **Worst offenders, per page:**
  - **Data, first tab:** the 49 cell buttons at 19.5 px (see H1).
  - **Ask thread:** 6 citation chips at 20×18 px visible (26×24 effective thanks to `after:-inset-[3px]` in `SafeMarkdown.tsx:41`); "Show data" and "View source query" at 28 px; Quick/Deep at 28 px.
  - **Dashboard:** 4 pin-title links at 19 px (`DashboardView.tsx:517`).
  - **Usage:** 27 of 35 targets under 44, mostly 28 px filter chips.
  - **Settings:** 21 of 28, including section links and "Show models" / "Add key" buttons at 28 px.
  - **Notes tab:** delete-note icons at 28×28.
  - **404:** the link at 21 px (H4).
- **WCAG 2.5.8 (AA, 24 px):** no genuine failures once the spacing exception and the `::after` hit areas are counted. The 8 cells my probe flagged sat under the fixed tab bar at scroll position 0; that is an overlap artefact, not a spacing failure.
- **Fix.** Apply `coarseTallCls` inside `btnSm`, `FilterChips`, `RichSelect` and the settings section links, and `touchAreaCls` to `iconBtnCls`. The spacing between these controls already allows it.

**M4. Text below 12 px on every app page.** Counted as visible text elements (light theme; dark is the same):

| Element (source) | Size | Where | Count |
|---|---|---|---|
| Phone bottom tab-bar labels (`AppShell.tsx:330`, `text-2xs`) | 11 px | every app page on phone | 5 per page (65 in total) |
| Chart axis ticks (`ChartPlot.tsx:37,41`, `fontSize={11}`) | 11 px | Ask answers, Dashboard, Usage | 82 |
| Workspace initial "F" (`WorkspaceSwitcher.tsx:177`, `text-[10px]`) | **10 px** | every app page | 1 per page |
| "Ctrl B" `kbd` (`AppShell.tsx:295`) | 11 px | desktop sidebar | 1 |
| History row meta "Done · Quick · 15 min ago" (`AskView.tsx:76`) | 11 px | `/ask` | 6 per list |
| Filter chip counts (`ui.tsx:365`) | 11 px | Ask history, Dashboard | 3–4 |
| RichSelect hint "Applies as soon as you choose." (`RichSelect.tsx:229`) and the "Recommended" tag (`:222`) | 11 px | Settings | 3 |

Sub-12 px elements per page:

| Page | Desktop | Phone |
|---|---|---|
| landing | 0 | 0 |
| ask setup | 2 | 6 |
| ask ready | 12 | 6 |
| ask `run_net` | 32 | 22 |
| data (each tab), data empty | 2 | 6 |
| dashboard | 21 | 19 |
| usage | 15 | 16 |
| settings | 5 | 8 |
| 404 | 2 | 6 |

**Fix.** Make `text-2xs` 12 px, or keep 11 px only for the `kbd`. Use 12 px chart ticks. Use 12 px or larger for the workspace initial.

**M5. Line length: answer prose runs to 108 characters per line.** I counted rendered characters per line with a Range over each character:

| Text | Max chars/line | Font / width | Source |
|---|---|---|---|
| Ask answer paragraph (`run_net`) | **108** | 14 px / 760 px | `SafeMarkdown.tsx:412` inside `AskView.tsx:922 max-w-[760px]` |
| Notes intro ("Tell the assistant…") | **118** | 13 px / 749 px | `NotesTab.tsx:72` |
| Details ("This is the only version…") | **118** | 13 px / 749 px | `VersionsTab.tsx:20` |
| Landing models footnote | 112 | 13 px / 723 px | `LandingView.tsx:562` |
| Data empty connector note | 105 | 12 px / 603 px | `ConnectSource.tsx:371` |
| Landing "Why trust it" items | 93–100 | 15 px / 691 px | LandingView |
| Data/Usage page subtitles, Settings intro | 93–97 | 13–14 px | PageHeader / SettingsView |

**Fix.** Cap prose at about `max-w-[68ch]` (roughly 75 characters), or raise the answer to 15 px (`text-md`). Phone layouts never exceed 90 characters.

**M6. Text-field focus is the weakest focus indicator in the app.**
- Everything else uses a 2 px `#257DE0` outline (222 of 276 stops) or a 2 px ring: the composer uses an inset 2 px ring and table cells use `ring-2`.
- Inputs (`inputBaseCls`, `ui.tsx:117`) instead change a **1 px** border from `#8E8D88` to `#257DE0` (**1.24:1** between the two states) and add a `ring-focus/15` halo that is **1.20:1** against the field.
- It is visible (it passes WCAG 2.4.7) but faint, and fails the AAA bar (2.4.13). See `shots/a11y/focus-input-settings.png` next to `shots/a11y/focus-composer-ask.png`.
- **Fix.** Use `focus:ring-2 focus:ring-focus` (or `ring-focus/60`) instead of the 15% halo.

### LOW

- **L1. `landmark-unique` (axe best-practice, the only rule axe raised).** In a two-turn thread, both answers contain `<section aria-label="Answer verification">` (`AnswerVerification.tsx:34,42`). Seen on `ask-run_net` in all 4 viewport/theme combinations, 1 node each. Fix: append the turn number, or use `aria-labelledby` pointing at the verification summary.
- **L2. Smooth scrolling ignores reduced motion in two places.** With `reducedMotion: "reduce"`, switching turns in the history list fired `scrollIntoView({ behavior: "smooth" })` twice (measured; `AskView.tsx:446`). `ConnectSource.tsx:347` has the same pattern (found by reading the code). The landing page already has a `scrollBehavior()` helper (`LandingView.tsx:114`); reuse it.
- **L3. The blanket reduced-motion rule freezes spinners.** `globals.css:265-272` sets every animation to 0.01 ms × 1 iteration. On the Dashboard the running pin's `animate-spin` spinner and `animate-pulse` dot (both present with motion on) end up as a static ring and dot. A frozen spinner can read as "stuck". Exempt `[data-spinner]` from the rule, or swap it for a slow opacity fade.
- **L4. `/data?dataset=…` moves focus into the page on load.** `DatasetPanel.tsx:111-115` focuses the dataset `<h3>` whenever `reveal` is set, including a fresh load or deep link. The first Tab then goes to "Ask about this data", skipping the skip link and the sidebar (measured: `/data` without the parameter starts on `<body>`). Fix: only move focus when the selection changes within the page.
- **L5. Ask thread Tab order differs from visual order.** At 1280 px and up, history is the left column but comes last in Tab order: thread → composer → history. It is deliberate, and "Jump to question history" is the first stop in `<main>`, so this is acceptable. Mentioned for completeness.
- **L6. Faint control edges in dark theme.**
  - The input border (`--border-strong #716F6A`) against the dark input fill (surface + 5% ink, `#292826`) is **2.93:1**, just under 3:1. Against the outer canvas it is 3.54 and against surface 3.32, so the field is still identifiable.
  - The secondary-button edge `ring-ink/25` is 1.61–1.74:1 in light and 2.13–2.62:1 in dark. WCAG does not require an edge on a labelled button, but the design doc says "the edge must be visible on the page background and on a card".
- **L7. WCAG 1.4.12 text spacing.** With the standard spacing overrides, Usage's run question links (`UsageView.tsx:624`, `line-clamp-2`) clip 1 item on desktop and 3 on phone. They have a `title`, but that does not help touch or keyboard users. Nothing else clipped and no page overflowed beyond H2.
- **L8. `prefersReducedMotion()` is read once.** `LandingCloud.tsx:37` and `LandingPath.tsx:57` read it when the canvas is created, so turning reduced motion on mid-visit only takes effect after a reload.

---

## 1. axe-core results

Tags: `wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa, best-practice`. The rule set therefore includes `target-size`, `color-contrast`, `region`, `heading-order`, `landmark-*`, `aria-*` and others.

| Rule | Impact | Tag | Nodes | Pages | Example selector |
|---|---|---|---|---|---|
| `landmark-unique` | moderate | best-practice | 4 (1 per combination) | `/ask?run=run_net` in desktop/phone × light/dark | `section[aria-label="Answer"] > .mt-4[aria-label="Answer verification"]` |

**No other violations in any of the 56 combinations**, including colour contrast in both themes. This agrees with the existing `tests/accessibility.spec.ts`; the team clearly gates on axe. Overlays tested separately (evidence drawer, answer menu, cell inspector modal, More sources, Manage key, workspace menu, landing phone menu): 0 additional violations.

**Results axe could not decide** (313 nodes over 26 runs). These are not failures:
- 252 nodes (`imgNode`): text sitting over a `<canvas>`/SVG (landing stages, chart labels).
- 53 nodes (`elmPartiallyObscured`): content under the sticky phone header or tab bar.
- 4 `bgGradient` and 4 `shortTextContent`.

I checked the riskiest of these by pixel sampling. Under the landing cloud's hint text ("Move the pointer to turn the dots…"), dots cover only 0.1% (desktop light), 0.2% (dark) and 0.5% (phone) of pixels, at most 17–22% alpha. The hint stays at 5.32:1 (light) and 8.00:1 (dark) against its plain background.

**Margins on the contrast that passed** (axe `passes` data, lowest ratio per run):

| Theme | Lowest ratio | Element |
|---|---|---|
| light | **4.60:1** | 11 px history meta "Done · Quick · 15 min ago", `#676662` on the active-row tint `#E7E6E2` (`AskView.tsx:72,76`) |
| light | 4.91:1 | table header text, `#676662` on panel `#EFEDE8` (Data, Usage; 3–11 per page) |
| dark | **4.87:1** | unselected "Deep" segment, `#B0AEA8` on `#3F3D3A` |
| dark | 5.35:1 | dataset list meta on the selected row |

No text pair measured on a real page is below 4.5:1.

## 2. Horizontal overflow

`document.documentElement.scrollWidth > clientWidth`. The probe reported only elements that stick out past the viewport and are not clipped by an ancestor.

| Width | Pages overflowing | Amount | Element |
|---|---|---|---|
| 1024 | 0 / 14 | – | – |
| 768 | 0 / 14 | – | – |
| 700 | ask-setup, ask-ready | +4 px | `header > div.bg-dot-grid.-inset-x-6` (`AskView.tsx:932`) |
| 640 | ask-setup, ask-ready | +4 px | same |
| **390 (phone)** | **ask-setup, ask-ready** | **+8 px** | same; the fixed `nav[aria-label="Primary Navigation"]` then stretches to 398 px |
| 360 | ask-setup, ask-ready | +8 px | same |
| 320 (WCAG 1.4.10 reflow) | ask-setup, ask-ready | +8 px | same |

Tables scroll inside their own containers, as intended: Data has 1–2 inner horizontal scrollers per tab and Usage has 3, at every width. With a realistic 100×12 preview containing 46-character names and long notes, no page overflowed at 1440 or 390.

## 3. Touch targets (phone 390×844, `hasTouch` + `isMobile`, `pointer: coarse` true)

"Effective" size includes an absolutely positioned `::before` hit area (`touchAreaCls`). The 2.5.8 check applies the spacing exception (a 24 px circle on each undersized target must not intersect another target), ignoring containers that wrap the target.

| Page | Targets | < 44 px | < 24 px (visual) | < 24 px failing spacing | Smallest |
|---|---|---|---|---|---|
| landing | 29 | 6 | 1 | 0 | footer "Ask" 23×44 |
| ask (setup) | 11 | 4 | 0 | 0 | "Open Settings" 107×28 |
| ask (ready) | 16 | 8 | 0 | 0 | Quick 56×28, Deep 53×28 |
| ask `?run=run_net` | 33 | 27 | 6 | 0 | citation chips 20×18 (26×24 with `::after`) |
| data – Your data | 69 | 60 | 49 | 0* | cell buttons 50–252×19.5 |
| data – What Ask can count | 23 | 13 | 0 | 0 | "Show formulas" 85×28 |
| data – Columns | 21 | 11 | 0 | 0 | workspace switcher 143×32 |
| data – Notes | 22 | 13 | 0 | 0 | delete-note icon 28×28 |
| data – Details | 21 | 11 | 0 | 0 | 32 px buttons |
| data – empty | 11 | 1 | 0 | 0 | workspace switcher 143×32 |
| dashboard | 20 | 14 | 4 | 0 | pin-title links 86–153×19 |
| usage | 35 | 27 | 0 | 0 | filter chips 48–97×28 |
| settings | 28 | 21 | 0 | 0 | section links and row buttons ×28 |
| 404 | 8 | 2 | 1 | 0 | "Go to Ask" 64×21 (H4) |
| **Total** | **347** | **218 (63%)** | **61** | **0** | |

\* My probe flagged 8 cells, but they were overlapped by the fixed tab bar at scroll position 0. That is not a spacing failure: rows are 41 px apart.

**Good:** the bottom tab bar items are 78×56, the landing CTAs and menu rows are 44 px, and the theme toggle is 44 px.

## 4. Keyboard

276 Tab stops recorded on `/ask` (ready), `/ask?run=run_net`, `/data?dataset=snap_sample` and `/settings` in light, plus `/ask` and `/data` in dark, plus the landing page.

- **Focus visible on 276/276 stops.** 222 use the global `:focus-visible` 2 px `#257DE0` outline with a 1 px offset (`globals.css:162`). 46 (data cells) use `ring-2 ring-focus`. 4 text areas or inputs use a 2 px inset ring on the composer wrapper. 4 text fields use the weaker border change (M6). No stop lacked an indicator.
- **Focus ring contrast** against the adjacent colour (it needs 3:1):

  | Theme | canvas | surface | panel | popover |
  |---|---|---|---|---|
  | light | 3.82 | 4.13 | 3.53 | 4.13 |
  | dark | 4.30 | 4.04 | 3.71 | 3.28 |

- **Skip link:** the first stop on every page. It becomes visible at 93×20 px at 12,12 (ink on canvas; `shots/a11y/focus-first-stop-ask.png`). After Enter, the next Tab lands inside `<main>` on `/ask`, `/ask?run`, `/settings` and `/` (4/4). On `/data?dataset=` the skip link is skipped entirely because focus starts on the dataset heading (L4).
- **Order:**
  - Sidebar: logo → workspace → 5 nav links → theme (one stop, roving radio) → Collapse.
  - `/ask` ready: "Jump to question history" → question box → Quick/Deep → dataset → Prefer → 3 suggestions → history.
  - Settings: section links → providers row by row → Answers → Time zone → Advanced. Logical, top to bottom.
  - Data: Add data → dataset list → Ask/Delete → tabs (arrow-key tablist) → tabpanel → table picker → **every cell** (H1).
  - Landing: section links → logo → Product → FAQ → theme → Open app → question box → Ask → examples → Scatter → connectors → FAQ disclosures → CTA band → footer. Logical.
- **Obscured focus:** 3 stops at 1440×900 and 4 at 1280×720 on `/ask?run=run_net` (H3).
- **Overlays:** the evidence drawer and cell modal focus "Close" on open; the answer and workspace menus focus their first item; Esc returns focus to the trigger in all 4. "More sources" and the landing phone menu are disclosures, so focus stays on their trigger. "Manage key" opens an inline editor and focuses its field.

Focus screenshots are in `shots/a11y/`:
- `focus-first-stop-ask.png`
- `focus-composer-ask.png` (2 px inset ring)
- `focus-tab-data.png` (tab outline)
- `focus-cell-data.png`
- `focus-input-settings.png` (weak, M6)
- `focus-hidden-under-composer-1440.png` (H3)

## 5. Text size and line length

See M4 and M5 for the tables. The landing page has **no** text below 12 px at either width. The smallest text anywhere is the 10 px workspace initial. Everything else below 12 px is 11 px.

## 6. Semantic token contrast (`globals.css`), computed with the WCAG relative-luminance formula

| Pair | Light | Dark | Needs |
|---|---|---|---|
| secondary `--muted` on canvas / sidebar / panel / surface / bubble / popover | 5.32 / 5.08 / 4.91 / 5.75 / 4.78 / 5.75 | 8.00 / 7.51 / 6.91 / 7.51 / 6.10 / 6.10 | 4.5 |
| body on canvas / panel / surface / bubble | 7.05 / 6.52 / 7.63 / 6.34 | 9.76 / 8.43 / 9.16 / 7.45 | 4.5 |
| secondary on history active tint (7% ink over canvas, the case actually used) | 4.60 | – | 4.5 |
| secondary on 7% ink over **sidebar** (not used with secondary text today) | **4.39 ✗** | 5.04 | 4.5 |
| secondary on segment track (5% / 8%) | 4.81 | 6.55 | 4.5 |
| secondary on hover tint (7% / 10% over surface) | 4.95 | 5.69 | 4.5 |
| ok text on ok-soft badge | 5.18 | 7.59 | 4.5 |
| warn text on warn-soft badge | 5.55 | 7.46 | 4.5 |
| err text on err-soft badge | 5.38 | 6.90 | 4.5 |
| ok / warn / err dots on surface (non-text) | 3.42 / 4.00 / 4.41 | 5.50 / 6.04 / 4.39 | 3 |
| on-accent text on accent (primary button) | 18.88 | 15.28 | 4.5 |
| danger confirm (surface text on err) | 7.31 | 8.76 | 4.5 |
| `--border-strong` (input edge) vs canvas / surface | 3.07 / 3.33 | 3.54 / 3.32 | 3 |
| `--border-strong` vs dark input fill (5% ink) | 3.33 | **2.93 ✗** | 3 |
| `--border-strong` used as **text** (the doc lists "captions") | **3.07–3.33 ✗** | **3.32–3.54 ✗** | 4.5 (not used as text in code today; keep it that way) |
| secondary-button edge `ring-ink/25` vs canvas / surface | 1.61 / 1.74 | 2.62 / 2.13 | 3 (only advisory for labelled buttons) |
| hairline `--border` vs surface / canvas | 1.27 / 1.17 | 1.16 / 1.24 | decorative |
| focus ring vs canvas / surface / panel / popover | 3.82 / 4.13 / 3.53 / 4.13 | 4.30 / 4.04 / 3.71 / 3.28 | 3 |
| input focus state change (border-strong → focus) | **1.24** | **1.22** | 3 (AAA 2.4.13) |
| input focus halo `ring-focus/15` vs field | **1.20** | **1.18** | 3 (AAA) |
| `--focus` blue as link text | 3.82–4.13 ✗ | 4.04–4.30 ✗ | 4.5 (not used as text today; the doc says "links that need colour", so don't) |
| chart series data-1 / 2 / 3 vs surface | 4.13 / 4.05 / 5.44 | 5.81 / 5.27 / 4.66 | 3 |

The doc's claim that `--muted` "clears WCAG AA 4.5:1 on the #E5E4E0 control washes" holds, but only just: **4.52:1**.

## 7. Performance smells users can feel

**DOM elements per page** (light; dark is within ±9):

| Page | Desktop | Phone |
|---|---|---|
| landing | 418 | 412 |
| ask setup | 222 | 205 |
| ask ready | 284 | 263 |
| ask `run_net` | 589 | 560 |
| data – Your data | 374 | 352 |
| data – count | 312 | 287 |
| data – columns | 320 | 307 |
| data – notes | 261 | 255 |
| data – details | 329 | 311 |
| data empty | 220 | 206 |
| dashboard | 409 | 387 |
| usage | 547 | 521 |
| settings | 358 | 345 |
| 404 | 174 | 161 |
| data with a 100×12 preview | 2,767 | 2,751 |

All are small. The only growth risk is the preview (1,200 cell buttons).

**Console:** 0 errors, 0 warnings and 0 uncaught exceptions on all 56 runs. The only entry is "Failed to load resource: 404" on `/does-not-exist`, which is the document's own expected 404 status.

**Landing canvases** (1440×900, 1×DPR; `perf.js`, `perf3.js`):

| Scenario | Cloud draws/s | Path draws/s | rAF/s | Main-thread busy |
|---|---|---|---|---|
| Top of page, idle, pointer away | 0 | 0 | 0 | 0.1% |
| Pointer resting on the cloud (still for 2.5 s) | **60** | 0 | 60 | **12.8%** |
| Wheel-scrolled away from under the pointer | 0 | 0 | – | – |
| "How it works" in view, idle (also after 10 s more) | 0 | **60** | 60 | **6.3%** |
| Footer in view (both canvases off screen) | 0 | 0 | 0 | 0% |
| Path in view, tab in background | – | – | ~1 (browser-throttled) | 0.2% |
| Reduced motion, every scenario above | 0 | 0 | 0 | ≤0.8% |

From the code: the cloud loop (`LandingCloud.tsx:171-178`) stops itself once movement settles, which is good apart from `pointer.on` (M2). The stream (`LandingPath.tsx:162-167`) is gated only on an IntersectionObserver (M1). Neither listens for `visibilitychange`; that is not needed, because rAF is paused in hidden tabs, as the background-tab measurement shows.

## 8. `prefers-reduced-motion`

| Check | `no-preference` | `reduce` |
|---|---|---|
| Landing animations running 300 ms after load | 34 (CSS animations and transitions) | **0** |
| Landing `.reveal` blocks hidden for scroll reveal | 16 hidden | **16 "static"** (all visible) |
| Landing rAF when idle / with pointer / path in view | 0 / 60 / 60 | **0 / 0 / 0** |
| Cloud | gathers on scroll into view | drawn already gathered (`settle()`) |
| Path stream | flows continuously | drawn once, complete; all stages lit |
| Landing in-page links | smooth scroll | `auto` (via `scrollBehavior()`) ✓ |
| Dashboard spinner and pulse | `spin` 1 s infinite, `pulse` 2 s infinite | removed (frozen ring and dot; L3) |
| Ask: switching turns in history | `scrollIntoView` smooth | **still smooth** ✗ (`AskView.tsx:446`; L2) |
| Data: re-import scroll | smooth | smooth ✗ by reading the code (`ConnectSource.tsx:347`) |

Verdict: the landing page honours reduced motion completely. The app honours it for CSS, but two JS smooth scrolls do not.

---

## What is genuinely great (keep it)

- **Clean axe results across the product:** 0 WCAG A/AA/2.2 violations in 56 page × theme × viewport combinations and 14 overlay runs, and 0 console errors or warnings. The existing `tests/accessibility.spec.ts` gate is working.
- **Contrast discipline:** the semantic tokens were plainly tuned against real washes. On real pages the lowest text contrast is 4.60:1 (light) and 4.87:1 (dark), and status badges are 5.18–7.59:1 in both themes.
- **Focus visible everywhere:** a single global 2 px `#257DE0` ring with offset (≥3.28:1 on every surface, in both themes), a proper skip link, roving tabindex on the theme radios and the dataset tabs, and correct focus-in / focus-return on every dialog, drawer and menu tested.
- **Responsive tables:** wide tables scroll inside themselves, so no page overflows at 1024 or 768. Only one decorative div breaks phones (H2).
- **Small, quiet pages:** 159–589 DOM elements, and the landing cloud costs 0 when untouched and off screen.
- **Landing reduced motion is exemplary:** everything is rendered static and complete, with no rAF at all.
- **Phone details done right:** 16 px inputs below 640 px (no iOS zoom), 78×56 tab-bar items, and 44 px landing CTAs and menu rows.

## Artifacts

- Scripts: `common.js`, `probes.js`, `audit.js`, `overflow.js`, `overflow2.js`, `targets.js`, `keyboard.js`, `keyboard2.js`, `stress.js`, `perf.js`, `perf3.js`, `motion.js`, `tokens.js`, `contrast-pass.js`, `interactive.js`, `reflow.js`, `hint.js`, all in `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/a11y/`.
- Raw data: `…/a11y/out/` (`audit.json` holds all 56 axe/text/overflow/target runs; also `keyboard.json`, `overflow.json`, `targets.json`, `tokens.json`, `contrast-pass.json`, `perf.json`, `motion.json`).
- Evidence images: `/home/user/analytics/design-review/shots/a11y/`.
