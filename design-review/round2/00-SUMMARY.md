# Design review, round 2: summary

The same six reviewers re-checked the current build (fix commits `3f9dbe7` … `99ca417`) against their round-1 reports. Each one checked every round-1 finding again, looked for regressions caused by the fixes, and listed new issues. Their full reports are next to this file (`01`–`06`). Screenshots are in `shots/`, `shots/ask-extra/`, `shots/a11y/` and `extra-03/`.

I checked the top claims myself before writing this summary. Section 3 says how.

---

## 1. Before and after

### Open findings by area

| Area | Round 1 (High / Med / Low) | Round 2 (High / Med / Low) |
|---|---|---|
| 01 Landing | 3 / 9 / 11 | **0** / 4 / 22 |
| 02 Ask | 4 / 11 / 4 | **1** / 13 / 10 |
| 03 Data and Dashboard | 5 / 14 / 10 | **1** / 15 / 19 |
| 04 Usage, Settings, shell | 3 / 9 / 21 | **1** / 9 / 24 |
| 05 Accessibility and responsive | 4 / 6 / 8 | **1** / 6 / 10 |
| 06 Design system and commits | 2 / 6 / 4 | **0** / 3 / 11 |
| **Total** | **21 / 55 / 58** | **4 / 50 / 96** |

Read the totals with care:
- **High findings fell from 21 to 4.** Nothing that looked broken in round 1 still looks broken.
- **Medium findings barely moved (55 → 50).** Some round-1 Mediums were fixed, but the fixes brought new Mediums of their own, and several areas were untouched.
- **Low findings went up (58 → 96).** Most of the new Lows are reviewers looking closer once the loud problems had gone. Some are small side effects of the fixes.
- **There is some double counting.** The stacked-table sort-button bug is in both 05 and 06.

### What happened to the 134 round-1 findings

| Area | Fixed | Partly fixed | Not fixed | No longer applies |
|---|---|---|---|---|
| Landing | 7 | 6 | 9 | 1 |
| Ask | 3 | 9 | 7 | 0 |
| Data and Dashboard | 8 | 5 | 16 | 0 |
| Usage, Settings, shell | 8 | 10 | 14 | 1 |
| Accessibility | 7 | 3 | 7 | 1 (marked acceptable) |
| Design system | 5 | 6 | 0 | 1 |
| **Total** | **38** | **39** | **53** | **4** |

Most of the "not fixed" items are in three places the fix rounds never reached: the Dashboard layout and controls, the Ask charts, wide tables and evidence sheet, and the Usage chart and empty states.

---

## 2. Measured wins

| Measure | Round 1 | Round 2 |
|---|---|---|
| Phone targets under 44px (390×844, touch) | 218 of 347 (63%) | **5 of 290 (1.7%)**. All 5 are on the landing page, and all pass WCAG 2.5.8 |
| Phone targets under 24px | 61 | **1** (citation chips aside) |
| Pages with horizontal overflow, 320–1024px | 2 of 14 | **0 of 14 at every width** |
| Tab presses to get past the Data preview | 1,203 (100×12 table) | **4–5** (one Tab stop, arrow keys inside) |
| Focus hidden behind the docked Ask box | 3 stops at 1440, 4 at 1280 | **0 and 0** |
| axe WCAG A/AA violations, 56 page × theme × size combinations | 0 | **0** |
| Text sizes rendered on app pages | 11, including 10px and 25.6px | **9, all on the type scale** |
| Arbitrary `text-[…]` sizes in the code | 41 | 19 (the landing page keeps its own) |
| Landing redraws while idle | 60 per second, for ever | **0** (stops 3.25s after scrolling) |
| Answer prose line length | 108 characters | 80–85 |
| Console errors | 0 | 0 |

The reviewers also confirmed these fixes:
- **Ask.** The answer opens with its sentence, the trust badge is read first, there is one place to type a clarification, and failures give the right next step.
- **Data.** The page is flat. Metric sentences name their rows. The blue focus box on deep links is gone.
- **Usage and Settings.** Money uses real currency formatting, step order follows the role, the field widths line up, and the provider picker is a proper select.
- **Landing.** The worked answer is checked and arithmetically right, and the ₹3,000 figure is solid at every width.
- **Design system.** There are real danger and muted variants, one figure style, one wordmark and one chart theme hook. Touch sizes are built into `ui.tsx`, and `docs/design.md` matches the code again.

---

## 3. Regressions caused by the fixes (all confirmed)

I reproduced each of these before listing it.

| # | Sev | What is wrong | Where | How I confirmed it |
|---|---|---|---|---|
| 1 | **High** | On phones, stacked tables hide their header but its sort buttons stay in the Tab order. Focus goes to 4 invisible buttons (WCAG 2.4.7), and phone users can't sort at all | `globals.css:166` (`.table-stack thead`), `DataTable.tsx:63`, Usage tables | Tabbed through `/usage` at 390px: focus landed on When (65×44), Model calls, Tokens and Cost inside the clipped header, twice, once per table |
| 2 | **High** | On every touch screen, two-line clamped question links show the top of a hidden third line, and one-line questions get a 24px gap below them | `UsageView.tsx:627`: `coarseTallCls` (44px) on the same element as `line-clamp-2` (39px) | Zoomed crop of phone and iPad captures |
| 3 | **High** | On a phone in edit mode, "Remove" sits on top of the currency field and units are cut off ("custome"). A metric you add appears as an unlabelled 2×2 grid | `DefinitionsTab.tsx`, stacked edit row | `extra-03/r2-crop-edit-phone.png` |
| 4 | Medium | The answer's lead style covers the whole first paragraph, not just the first sentence: a long first paragraph becomes a 5-line block of 17px ink. Answers that start with a heading lose the lead completely | `globals.css:209` (`.answer-lead`) | `shots/ask-extra/r2-longlead-desktop.png`, `r2-heading-desktop.png` |
| 5 | Medium | The Cost tile reads "≥ < $0.01" or "≥ $0.00", and "≥ $12,893.41" is cut to "≥ $12,…" at 1024–1250px | `UsageView.tsx:98,523` | Report 04 measurement |
| 6 | Medium | The Settings "Save" row pushes everything below it down by 14px (mouse) or 26px (touch) when it appears | `SettingsView.tsx:824-848` | Report 04 measurement |
| 7 | Medium | Landing "How it works": the answer is drawn at 30% opacity until the animation reaches it, so a reader who stops scrolling keeps a faded answer (1.96:1 contrast). At 1024px the working wraps ("4 / rows") | `LandingPath.tsx:351` | `r2landing` 1024px capture, `shots/a11y/landing-how-dimmed-answer-70pct.png` |
| 8 | Medium | The fold fix for "Works with" holds at the six tested screen sizes, but browser windows 728–758px tall still cut the row | `LandingCloud.tsx` clamp | Report 01 measurement |
| 9 | Medium | Pressing ArrowUp in the Data preview puts the focused cell under the sticky header row: fully hidden on 5 of 40 steps (WCAG 2.4.11) | `DataTable.tsx:96` (no `scroll-padding`) | `shots/a11y/preview-focus-under-sticky-header.png` |
| 10 | Medium | The step editor's ‹ › × chips are 24×24px and 4px apart on touch screens. They are the only controls the 44px pass missed | `SettingsView.tsx:872-877` | Report 04 measurement |
| 11 | Medium | The empty Dashboard band moved out of the cards and into the grid: 222px of bare canvas at 1440px, 330px with the alert form open | Dashboard grid | Report 03 screenshots |
| 12 | Low | Overriding Tailwind's `lg` size changed the landing subtitle from 18/28px to 17/27.6px. The new text sizes have no line heights of their own | `tailwind.config.ts` | Report 06 |
| 13 | Low | The 44px title link on touch screens drops the dashboard card title about 10px below its status badge | Dashboard card header | Report 03 |
| 14 | Low | Screen readers hear stacked column names twice ("Calls, Calls 142") | `globals.css:196` (`::before` label) | Report 05, accessibility tree |

---

## 4. Still open from round 1 (most important first)

**Ask**
- Wide answer tables still look broken. This is the only High left from round 1.
- Charts are unchanged: tick labels, a 3-row footer, "Show data".
- The evidence sheet is unchanged.
- An unrecognised failure still shows a red card with Retry, when it should say "this data can't answer that".
- Under a working or failed answer, the docked box is still the new-question box. In short threads it floats in the middle of the page.

**Dashboard**
- There are 5 solid buttons on one screen.
- The alert threshold has no currency.
- The KPI layout, the empty state and the failed card are unchanged.

**Usage**
- Tables push Cost off-screen between 640px and about 1,047px wide (iPad and 1024px laptops).
- The chart's ticks and tooltip are unchanged ("02:00 PM", "Tokens : 0").
- An empty time window still shows three grey slabs.
- "Not fully priced" still has four different looks.

**Shell and Settings**
- The current page in the sidebar is shown with only 7% ink, against 4% on hover.
- "Key unreadable" offers "Add key", and the remove dialog shows both Cancel and Close.

**Accessibility**
- 11px text remains: chart ticks, phone tab-bar labels, history meta.
- Text fields have the weakest focus indicator (1.24:1).
- On phones, the fixed tab bar covers controls that focus moves to: 6 stops at 390px, 17 at 320px.
- A removed metric fades its whole row to 50%, including the Restore button (3.54:1).
- Data intros run up to 130 characters per line.
- Two smooth scrolls ignore reduced motion.

**Design system**
- Some primitives are still built several times: 3 segmented controls, 3 menu-row builds and 2 disclosure styles.
- Controls built outside `ui.tsx` don't get the 44px touch size.
- The cause of the 404 bug is still there: `not-found.tsx` became a client component instead of the shared classes moving out of the `"use client"` module.
- Postgres and MySQL marks are faint on the dark tiles.

---

## 5. Suggested order of work

**Batch A: fix my own regressions.** These are small and contained, and each one is a measurable bug.
1. Stacked tables on phones: show a "Sort by" row (or a select) instead of the clipped header, and take the hidden buttons out of the Tab order. Also stop the column names being read twice.
2. Usage question link: put the clamp and the 44px height on separate elements.
3. Phone edit mode on "What Ask can count": move Remove onto its own line, give the units room, and label the fields of an added metric.
4. Apply the answer lead to the first sentence only, and keep it when the answer starts with a heading.
5. Cost tile wording and truncation. Settings Save row with no jump.
6. Scroll padding for the preview grid (header) and the phone tab bar (bottom). 44px step chips.
7. Landing: never leave the answer faded, keep the working on one line at 1024px, protect the "Works with" row at 728–758px window heights, and restore the subtitle size.

**Batch B: the big round-1 items that are still open.**
1. Ask: wide tables, charts and the evidence sheet, sharing one table formatter.
2. Dashboard: layout without gaps, one primary button, currency on the alert threshold.
3. Usage: Cost visible at middle widths, chart ticks and tooltip, one empty state.

**Batch C: polish across the system.**
- 12px as the smallest text size.
- A 2px focus ring on text fields.
- Line-length caps on the Data and Settings intros.
- A clearer active state in the sidebar.
- Merge the duplicated primitives.
- Smooth scrolls that respect reduced motion.
- Unique landmark labels on the Ask page.
