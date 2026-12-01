# Ledgerline frontend — design review summary

> The product has since been renamed from Ledgerline to **Stitch**. These reports keep the old name because they describe the app as it was reviewed.

Reviewed at commit `7ad264e` (Plain Data page and Ask box for non-technical users), 1 Dec 2026.

**How it was done:** a production build ran against a mocked API. The mock used realistic payments data from `fixtures/inr_acceptance`. 64 screenshots cover every page in light and dark, at 1440 / 1280 / 834 / 390 px, in empty, setup, loaded, failed and partial states. Six reviewers worked in parallel, each with one focus, and each checked every finding against both a screenshot and the source code:

| # | Report | Focus |
|---|---|---|
| 01 | [01-landing.md](01-landing.md) | Landing page |
| 02 | [02-ask.md](02-ask.md) | Ask (the core screen) |
| 03 | [03-data-dashboard.md](03-data-dashboard.md) | Data + Dashboard |
| 04 | [04-usage-settings-shell.md](04-usage-settings-shell.md) | Usage, Settings, sidebar/tab bar, 404 |
| 05 | [05-a11y-responsive.md](05-a11y-responsive.md) | Measured accessibility: axe, overflow, touch targets, keyboard, contrast, CPU |
| 06 | [06-system-and-commits.md](06-system-and-commits.md) | Design-system consistency + the last 7 UI commits |

Screenshots: `shots/` (base set), `shots/ask-extra/`, `shots/a11y/`, `extra-03/`.

**Corrections to the reports.** Two things the reviewers saw come from my mock data, not from the app:
- The Data preview line "First 7 of 4 rows", with order rows under the `fees` table.
- The "Net sales" formula containing `- SUM(refunds)`. The backend only builds single-column metrics. Report 03's point that filtered metrics say "for matching rows only" without naming the rows is still valid.

---

## Verdict

The foundations are good. Tokens, dark mode, plain-language copy, an accessibility baseline with zero axe violations, and a real shared component library put this above most products at this stage. What makes it feel "not up to the mark" is a handful of rendering bugs that look careless, plus three recurring layout habits: guessed headline numbers, cards stretched to equal height, and card-in-card nesting. All of these are cheap to fix.

---

## Looks broken — fix first

**Status:** all nine items below are fixed on this branch, in the commit after this review. Each fix was verified in the running build with computed styles and positions, and `after/` holds the new screenshots to compare with `shots/`.

The "Found by" column shows how many reviewers found each problem independently.

| # | Problem | Where you see it | Cause | Found by |
|---|---|---|---|---|
| 1 | **Red "danger" text renders black**: "Delete answer…", "Remove key", plus quiet links that render too dark and text sizes that don't apply. | `ask-answer-menu-desktop`, `settings-managekey-desktop` | `cx()` only joins strings, so when `text-err` and `text-ink` meet, whichever Tailwind emits later wins (`.text-ink` sits after `.text-err` in the built CSS). `ActionMenu.tsx:111`, `SettingsView.tsx:492`, `SettingsView.tsx:529`, `DefinitionsTab.tsx:212` | 02, 04, 06 |
| 2 | **The 404 page's only button is plain text.** | `notfound-desktop` | `not-found.tsx` is a server component importing `btn` from the `"use client"` `ui.tsx`, so `btn.primary` is `undefined` and the served HTML is `<a href="/ask">`. | 04, 05, 06 |
| 3 | **A blue focus box surrounds the dataset title** on every Data page load or deep link. | `data-sample-desktop(-dark)`, `data-phone`, `data-tablet` | The heading is focused on purpose. Its `outline-none` (`DatasetPanel.tsx:176`) loses to the global `:focus-visible` rule. Add `data-route-focus`, which already exists in `globals.css:168`. | 03, 05, 06 |
| 4 | **`/ask` is 8px wider than a phone screen**, so the page pans sideways and the bottom tab bar's labels are pushed off. | `ask-ready-phone`, `shots/a11y/tabbar-ask-phone-cut-2x.png` | The decorative dot grid is `-inset-x-6` inside `px-4` (`AskView.tsx:932`). Clip it, and add `overflow-x: clip` on the shell root (`AppShell.tsx:187`). | 04, 05 |
| 5 | **Dashboard charts have uneven axis ticks**: ₹0 / ₹750 / ₹1.5K / ₹3K, and ₹0 / ₹10 / ₹20 / ₹40, so the scale looks broken. | `dashboard-desktop` | The compact chart's Y axis sets no tick count (`ChartPlot.tsx:38-46`), so Recharts drops ticks. | 03, 02 |
| 6 | **Dashboard cards have big empty holes**: 222px in "Confirmed payouts", up to about 330px when a neighbour's alert form is open. | `dashboard-desktop` | Cards in a row stretch to equal height. Use `items-start`, or a compact KPI card for pins without a chart. | 03 |
| 7 | **The landing hero's ₹3,000 dot figure breaks up at 1440px and wider**; it is crisp at 1280 and on phones. | `landing-firstscreen-desktop` | The dot count is capped at 2600 but the figure is sampled on a fixed 3px grid (`LandingCloud.tsx:56`, `:82-99`). | 01 |
| 8 | **The landing "Works with" row is cut in half at the fold** at 1440×900, 1366×768 and 1024×768. | `landing-firstscreen-desktop` | The drawing's height formula leaves no room for it (`LandingCloud.tsx:378`). | 01 |
| 9 | **Page content shows above the sticky landing top bar.** | `landing-full-desktop-part02` | The bar floats 12px down with a transparent strip above it (`LandingView.tsx:307`). | 01 |

## Misleading content — trust problems (this product's promise is "check every number")

| # | Problem | Where | Found by |
|---|---|---|---|
| 10 | **The big headline number is guessed** from the first bold figure in the text by a regex (`lib/text.ts:39`). It has no label, and ₹3,000 appears three times. For "Which customers refunded the most…" it shows one customer's ₹3,000, which answers neither part of the question. The same happens on Dashboard cards, although the API already sends `headline_value`. | `ask-answer-desktop`, `ask-partial-desktop`, `dashboard-desktop` | 02, 03 |
| 11 | **Failed answers hide the real reason.** The backend says why ("no marketing channel column…"); the UI shows an alarm-red "The run didn't finish / Try again" with the reason folded under Details, and offers a Retry that can never succeed. | `ask-failed-desktop` (`askTypes.ts:160-172`, `AskThreadTurn.tsx:290-309`) | 02 |
| 12 | **Metric sentences hide their conditions.** Every filtered metric reads "…for matching rows only" without saying which rows, on the screen where the user is asked to approve them (`describeMetric.ts:7,22`). | `data-pending-desktop`, `data-tab-what-ask-can-count-desktop` | 03 |
| 13 | **The trust badge sits too low.** "Verified" is below the chart and off-screen at 1280×720. `answered` and `insufficient_data` outcomes get no badge at all (`AnswerVerification.tsx:10-14,26`). | `ask-answer-laptop-viewport` | 02 |
| 14 | **While a clarification is pending, the docked box under the thread is still the new-question box**, so there are two text fields and typing in the familiar one starts an unrelated conversation (`AskView.tsx:1069-1099`). | `shots/ask-extra/x-clarify-desktop.png` | 02 |

## Below a polished product's bar

**Layout and density**
- **Ask: three-column float.** The thread centres in the leftover space, so the gap to history is 40px at 1280, 96px at 1440 and 256px at 1920. Prose runs about 108 characters per line; cap it at about 68ch. (02, 05)
- **Data: card inside a split inside a card.** There are 346px of empty space under two datasets, and names lose to status pills ("Subscriptions (G…"). "Needs approval" is said four times: two pills, a heavy amber banner and the tab intro. (03)
- **Settings:** the provider rows' buttons don't line up ("Show models" at x=903 vs 930). Instant-apply selects sit beside an always-visible disabled Save. Steps in "Choose models for each step" are sorted by internal id, so "Writing the answer" comes before "Planning". (04)
- **Usage:** metric chips and provider chips run together as one row of 7–9 toggles. Costs lack thousands separators, sub-cent values get 4 decimals, and partly priced cost appears three ways. The chart uses the stock tooltip, and 24h ticks give no date. (04)
- **Landing below the fold:** one formula repeated six times (caps label, light serif title, ruled list). About 25 horizontal rules, filler stats ("1 machine", "0 writes"), and a stock module set that reads as a template. The page never actually shows a number being checked. (01)

**Phones and tablets**
- **Tables hide the numbers on phone and tablet.** Usage tables are `min-w-[720px]`, so on a phone you see only names. The approval table on Data clips "What it counts" mid-word. On tablet the Usage cost column is off-screen. (03, 04)
- **Touch targets:** 63% of phone targets are under 44px, against `docs/design.md`'s own rule. The coarse-pointer helpers are used only on the landing page and the theme switch. The docked composer is about 195px tall in three rows on a phone. (02, 03, 05)
- **Keyboard trap:** every Data preview cell is a `<button>`, so 100 rows × 12 columns means about 1,200 Tab stops to get past (`PreviewTab.tsx:46-58`). Keyboard focus can also land behind the docked Ask composer (WCAG 2.4.11). (05)

**System consistency** (06)
- 270 bracketed one-off values. 17 rendered font sizes. The headline number appears at 32 / 26 / 25.6px on three pages. Three versions of the wordmark. Segmented controls built three times, menu rows four times, icon buttons in four sizes.
- White logo tiles in dark mode are the brightest thing on screen (`settings-desktop-dark`, landing part03 dark).
- `docs/design.md` disagrees with the code in about ten places. Examples: the landing bar is "between hairlines, not a box" in the doc but a box in the code; the fonts don't match; the phone bar breakpoint is 640 in code vs 768 in the doc.
- Dead code: `.reveal-rule`, `--shadow`, `shadow-card`, `pattern-dot`, `rounded-2xl`, and an `"px-2" : "px-2"` ternary.

**Motion and CPU** (01, 05)
- The landing cloud redraws at 60fps while the pointer simply rests on it (`LandingCloud.tsx:177`).
- The "How it works" stream redraws forever while on screen, using about 6% of the main thread, with no pause control (`LandingPath.tsx:162-167`).

## Recent commits

- **Direction is good.** The last two commits (plain-language Data page and Settings) are real improvements for non-technical users. `bb38b9c` (sharper controls) was the biggest step forward, but it introduced the class-override bug (#1).
- **Churn is high.** Settings was restructured three times in about 36 hours. The landing top bar went through three designs in three commits (corner marks added, then deleted). The Ask history placement moved three times.
- **One link broke in between.** `68310d1` left a link to a deleted Settings anchor, fixed one commit later.

Per-commit verdicts are in report 06.

## What's great — keep it

- **Accessibility baseline:** 0 axe WCAG A/AA violations across 56 page/theme/viewport combinations; one consistent 2px focus ring (≥3.28:1 everywhere); working skip link; correct focus handling in every dialog, drawer and menu; 0 console errors.
- **Colour system:** a warm neutral token set with contrast reasoning written next to the values (status badges 5.18–7.59:1), and dark mode that genuinely matches light, re-tuned chart colours included.
- **Plain language:** "What Ask can count", metric sentences with formulas folded away, setup steps that show only what can work yet, Quick/Deep explained with its time limit.
- **Citations:** numbered `[1]` chips that open a focus-trapped evidence sheet with rows and Copy SQL; answer tables auto right-align numbers with tabular numerals.
- **Landing headline and hero:** Newsreader upright plus italic on one line, scaling cleanly down to 320px. The hero question box is the app's real composer, and the hero figures are real checked numbers from the sample data.
- **Shared library and controls:** `ui.tsx` is used for real (118 button uses), with thought-through disabled, busy and two-step-delete states, a 4px spacing grid, hairlines instead of shadows, and only 5 radii in use.
- **Usage honesty:** "≥ $2.82" for partly priced cost, empty days kept as gaps, filters in the URL.
- **Dashboard card states:** Updating, Re-run failed and Newer data, with stale cards sorted first.
- **Reduced motion:** fully honoured on the landing page; its first screen settles by about 0.7s.

## Suggested order

1. **About an hour of one-line fixes** for #1–#5 and #9: twMerge or real danger variants, a non-client `styles.ts`, `data-route-focus`, the dot-grid clip, a Y-axis tick count, and the top bar's background strip.
2. **Truth on screen** (#10–#13): use `headline_value` with a label or no big number; show the server's failure reason calmly; name the rows in metric sentences; move the Verified badge to the meta line.
3. **Layout habits:** no equal-height dashboard cards, flatten the Data page nesting, pin the Ask thread next to history, cap line length.
4. **Phones:** stacked rows instead of wide tables, and apply the existing coarse-pointer helpers app-wide.
5. **System clean-up:** collapse the one-off sizes into a type scale, de-duplicate the segmented controls and menus, fix the dark logo tiles, bring `docs/design.md` back in line with the code, delete the dead CSS.
6. **Landing:** fix the figure density and the fold, then break up the repeated section formula and add a strip that shows a number being checked.
