# Design review 04, round 2: Usage, Settings and the app shell

Scope: `/usage` (`features/usage/*`), `/settings` (`features/settings/*`) and the shell (`components/AppShell.tsx`, `ThemeToggle.tsx`, `Logo.tsx`, `PageHeader.tsx`, `app/not-found.tsx`, `app/error.tsx`).

Method: I checked every round-1 item against the round-2 screenshots, the code at HEAD (`git diff 4488d7c..HEAD`) and, where it can be measured, a Playwright measurement against the running build (mock from the brief).
- Extra captures are in `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/r4b/out/`, called `r4b/out/…` below. Zoomed crops are in `…/r4b/crops/`.
- Scripts are `r4b/u1.js` (cost stress), `u2.js` (tablet widths), `u3.js` (chart, clamp, empty window), `s1.js` (Settings), `s2.js` (shell), `t1.js` (touch targets) and `t2.js` (sticky, focus).
- Touch runs use `hasTouch` (and `isMobile` on phone), so `pointer: coarse` applies, as on a real phone or iPad.

Severity: **High** = looks broken or blocks a task. **Medium** = clearly below a polished product's bar. **Low** = polish.

---

## Summary

| # | Sev | Finding | Type | Where |
|---|-----|---------|------|-------|
| 1 | High | On every touch screen, two-line-clamped questions show slivers of a third line, and one-line questions get a 24px hole under them | Regression (44px touch pass) | `UsageView.tsx:627` |
| 2 | Medium | Usage tables still push **Cost** off-screen from 640px to about 1,047px wide (iPad portrait, iPad landscape, 1024 laptops) | U1 left over | `UsageView.tsx:164,609` |
| 3 | Medium | The Cost tile reads "≥ < $0.01" or "≥ $0.00", and "≥ $12,893.41" truncates to "≥ $12,…" at 1024–1250px | Regression (new formatter) | `UsageView.tsx:98,523` |
| 4 | Medium | Settings "Save" row grows 14px (mouse) or 26px (touch) when it appears, so everything below jumps. The code comment says it doesn't | Regression | `SettingsView.tsx:824-848` |
| 5 | Medium | "Not fully priced" still has four looks ("Unknown", "Partly priced", "≥ $x", the tile hint). A running question with nothing priced yet says "Partly priced" | U2 left over | `UsageView.tsx:190-199,523-524,643-644` |
| 6 | Medium | The step editor's ‹ › × chip controls are 24×24px, 4px apart, on touch: the only controls that missed the 44px pass | New | `SettingsView.tsx:872-877` |
| 7 | Medium | Chart axis and tooltip unchanged: "02:00 PM" ticks, stock "Tokens : 0" tooltip with a blue value | U4 not fixed | `UsageView.tsx:252-255`, `UsageBarChart.tsx:26-32` |
| 8 | Medium | An empty time window is still three grey slabs, including "No questions match these filters" with no filter set | U5 not fixed | `UsageView.tsx:162,563,599` |
| 9 | Medium | The current sidebar page is still only 7% ink against a 4% hover | S3 not fixed | `ui.tsx:80-82` |
| 10 | Medium | "Key unreadable" still offers "Add key" with "this machine's encryption key" copy; the remove confirmation still shows Cancel and Close together | T4 left over | `SettingsView.tsx:504,623,630` |

Round-1 verification: **8 Fixed, 10 Partly fixed, 14 Not fixed, 1 No longer applies** (33 items; the table is at the end).

---

## 1. Regressions and new issues

### High

**N1. Clamped question links show slivers of a hidden third line on every touch device.**
- *See:*
  - `r4b/crops/up6.png`: phone, "…is the refund rate rising compar…", with the tops of "with last quarter?" under it.
  - `r4b/crops/u834-runs.png`: iPad 834, where four of six rows show the sliver.
  - `r4b/crops/u700b.png`: 700px.
  - The same thing is in the provided `usage-phone.png` (y≈2,890 and the dark capture `r4b/out/u-phone-dark.png`).
- *Second symptom:* a one-line question gets about 24px of empty space under it before "When" (`r4b/crops/up5.png`). Rows in the stacked list then have uneven rhythm.
- *Measured:* the question link has `line-height: 19.5px`, so two lines are 39px. `min-height` on touch is 44px (`coarseTallCls`). The `-webkit-line-clamp` box is 44px tall, so 5px of line 3 shows through (`scrollHeight` 59–137 vs height 44). Mouse users don't see it, because `pointer: fine` keeps the old height.
- *Cause:* `UsageView.tsx:627` adds `coarseTallCls` to the same element that carries `line-clamp-2`.
- *Fix:* keep the clamp and the 44px on different elements. Either:
  - render `<Link className="flex min-h-11 items-center …"><span className="line-clamp-2">…</span></Link>`, or
  - drop the min-height and make the link a stretched target (`relative` cell, `after:absolute after:inset-0` on the link).

  Grep for other `line-clamp-*` elements that got `coarseTallCls` in 83f118c.

### Medium

**N2. The Cost tile breaks at both ends of the scale.**
- *Tiny totals:* with `summary.cost_usd = 0.004` and one question not fully priced, the tile reads **"≥ < $0.01"**. With 0 it reads **"≥ $0.00"** (`r4b/out/u-tile-tiny.png`; measured strings `tile-tiny-inc` and `tile-zero-inc` in `u1.js`).
  - This is exactly the state of a new user's first day, a failed first question.
  - Cause: `UsageView.tsx:523` prefixes "≥ " to whatever `formatCost` returns, and `formatCost` now returns "< $0.01" for sub-cent values.
- *Large totals at mid widths:* "≥ $12,893.41" truncates to **"≥ $12,…"** whenever the five tiles are narrower than 152px (`r4b/out/u-tiles-1024.png`).
  - Measured `scrollWidth`/`clientWidth`: 152/107 at 1024 and 152/139 at 1180. It fits from about 1,250px with the sidebar open.
  - Cause: `Stat` truncates the 26px figure (`UsageView.tsx:98`), and `lg:grid-cols-5` starts at 1024 with the 216px sidebar open.
  - Grouped figures and the "≥" prefix are wider than round 1's, so this is new.
- *Fix:*
  - Build the tile string from the parts. When `incomplete > 0`, show "At least $0.004", or show "< $0.01" with the hint "1 question not fully priced". Never put "≥" next to "<".
  - Show "$0.00 so far" when nothing is priced.
  - For width, switch the strip to 5 columns at `xl`, or 3+2 from `md`. Or let the Cost figure step down to `text-2xl` with `@container`, instead of truncating a money value.

**N3. The Save row still moves the page.**
- The new comment says the row "keeps its height either way, so nothing below it moves" (`SettingsView.tsx:824-825`). Measured, it doesn't (`s1.js` → `saveRest`/`saveDirty`/`touchSave`):
  - At rest: 35px.
  - Dirty, mouse: 49px. The Time zone card moves down **14px** on the first keystroke in the spending limit.
  - Dirty, touch: 61px. Content below moves down **26px**.
  - After a successful save the row collapses back, so the page jumps again while the toast appears.
- *Cause:* `min-h-[32px]` sits on a border-box row that also has `border-t` and `pt-4` (`:827`). Content gets only 15px, which fits the hint text but not a 32px or 44px button.
- *Fix:* put the min-height on an inner wrapper: `<div class="flex min-h-8 [@media(pointer:coarse)]:min-h-11 items-center gap-3">`. Or set the row to `min-h-[49px] [@media(pointer:coarse)]:min-h-[61px]`.
- See also N8 for the at-rest copy.

**N4. "Not fully priced" still has four treatments, and one is wrong for running questions.**
- Stress capture `r4b/out/u-stress-desktop.png`, zoom `r4b/crops/u-costcol.png`. For the same state, the page shows:
  - By model: grey "Unknown" (`:190-196`).
  - Question row with ≥ 1¢ priced: grey "≥ $1,234.50" / "≥ $0.41".
  - Question row with < 1¢ priced: grey "**Partly priced**", which hides the known amount (`:643-644`).
  - Tile: ink "≥ $2.82" with "2 questions not fully priced".
- A *running* question with nothing priced yet also reads "Partly priced". It is unpriced so far, not partly priced, and it will change in a minute.
- Text in a right-aligned money column ("Partly priced") also breaks the column's scan line.
- *Fix:*
  - Use one marker: the figure (or "< $0.01") followed by a small superscript "+" or "≥" glyph, with the tooltip "Some model calls had no declared price".
  - Use "Unknown" only for "no price at all". For running or queued questions show "—" with the hint "Still running".
  - Explain the marker once, in the Cost column header's tooltip or the page description.

**N5. The step-editor chip controls are 24px targets on touch.**
- *Measured* on phone (`t1.js`): every ‹, › and × inside a model chip is 24×24px. The gap between › and the destructive × is 4px (`gap-0.5` + `ml-0.5`).
- These are the only sub-44px controls left on Usage and Settings, apart from the inline "Get a key from OpenAI" text link (15px tall).
- *Cause:* `CHIP_ICON_BASE` (`SettingsView.tsx:872`) uses a fixed `h-6 w-6` and doesn't use `coarseSquareCls`.
- *Fix:* on coarse pointers, render each chip as a row with a 44px "More" button that opens Move earlier / Move later / Remove. Drag already exists for mouse. Or grow the buttons to 44×44 and add 8px between them.

### Low

**N6. Ask is uncapped, other pages are centred at 1,480px, so the left edge jumps between pages on wide screens.**
- *Measured* (`s2.js` → `wide`):

  | Viewport | Ask content starts at | Usage and Data start at |
  |---|---|---|
  | 1920 | x=248 | x=328 |
  | 2560 | x=248 | x=648 |

- See `r4b/out/sh-wide-_ask_run_run_net.png` vs `sh-wide-_usage.png`. Switching from Ask to Usage at 2560 throws the page title 400px to the right. A server-down notice on Ask would also stretch 2,280px wide.
- *Cause:* `AppShell.tsx:303`, `mx-auto` plus a cap on every page but `/ask`.
- *Fix:* anchor the capped pages to the left (`max-w-[1480px]` without `mx-auto`) so every page starts at the same x beside the sidebar. Or give Ask's centre column the same left edge rule.

**N7. The 404 page can't set its own title any more.**
- `not-found.tsx` became `"use client"` to fix the button classes, and a client file can't export `metadata`. The tab still reads just "Stitch" (`s2.js` → `nf.title`).
- *Fix:* keep `not-found.tsx` a Server Component that exports `metadata = { title: "Page not found" }` and renders a small client `NotFoundBody`. Or move the class strings into a non-client module, as suggested in round 1.

**N8. Settings now says how saving works three times within 250px.**
- "Changes here wait for Save." under "Limits and models" (`:686`).
- "Change the limit or a step's models to save them here." in the footer row at rest (`:848`).
- "Both apply as soon as you choose." above the divider (`:674`).
- The at-rest footer is a ruled row that holds only a hint (`settings-desktop.png` y≈1,225).
- *Fix:* drop the at-rest footer text (the subheading already says it) and keep the reserved height (N3). Show "Unsaved changes · Discard · Save" only when dirty.

**N9. The stacked Questions list on phone is long and form-like.**
- Each question becomes six label/value pairs (When, Mode, Status, Model calls, Tokens, Cost) in a 2-column grid, about 205px per question, and the page is 3,635px tall (`usage-phone.png`).
- Cost, the reason for the page, sits in the bottom-right cell of each block.
- *Fix:* for this table, use the compact pattern from round 1:
  - Line 1: the question.
  - Line 2: "12 min ago · Deep · ● Completed".
  - Right: the cost, in ink.

  Keep the label grid for By model, where the numbers are the content.

**N10. The favicon turns to specks at 16px.**
- `app/icon.svg` uses the same 2.15/4.2 dash pattern at every size. In a 16px browser tab the seven stitches render as uneven dots (`r4b/crops/fav.png`).
- At 24px in the sidebar and 28px in the phone bar the mark reads well (`r4b/crops/logo24.png`, `logo28.png`).
- *Fix:* add a small-size variant with five longer stitches or a solid S, served as `icon.svg` for 16/32, and keep the dashed mark for the UI.

**N11. Small shell inconsistencies.**
- The phone top bar's logo and wordmark are not a link, while the desktop logo links to Ask (`AppShell.tsx:188-190` vs `:226-237`).
- The error page says "Your data and runs are safe". Everywhere else the product says "questions" (`error.tsx:14`).
- `Logo.tsx:3-6`: the LogoMark doc comment now sits above `Wordmark`.

**N12. A step with nothing left to add has no affordance or explanation.**
- "Writing the answer" shows `gpt-5.1` and no "+ Add model", because `AddModelPopover` returns `null` when it has no options (`SettingsView.tsx:~102`). See `r4b/out/s-answers-steps.png`.
- Fix: keep a disabled "+ Add model" with a tooltip "No other connected model can do this step", or a muted line under the well.

---

## 2. Round-1 findings: verification

### App shell

| ID | Round 1 | Status | Evidence |
|---|---|---|---|
| S1 | 404 CTA unstyled | **Fixed** | `"use client"` + `PageHeader` (`not-found.tsx:1-15`). The button is ink-filled, 89×32 on desktop and 44px on phone (`r4b/out/sh-404-phone.png`). The title cost is N7. |
| S2 | Phone tab bar clipped, Ask pans 8px | **Fixed** | `overflow-x-clip` on the shell root (`AppShell.tsx:186`). At 390px, `scrollWidth` is 390 on /ask, /ask?run, /usage, /settings, /data and /dashboard. The tab bar is 787–844, each target 78×56. Sticky header and sidebar still work after scrolling (`t2.js`). |
| S3 | Current sidebar page too faint | **Not fixed** | `navActiveCls` is still `ink/[0.07]` vs hover `ink/[0.04]` (`ui.tsx:80-82`). Measured: sidebar rgb 242, current ≈226, hover ≈233, a 7-level step. Weights are 540 vs 450 (`r4b/out/sh-sidebar-hover.png`). Same fix as round 1: about 11% current and 3% hover in light mode, or a `bg-surface` + `ring-ink/10` tile. |
| S4 | Sidebar bottom busy, right edges 207 vs 199 | **Not fixed** | Measured: theme segment right edge 207, `Ctrl B` key 199 (`AppShell.tsx:287`, `ThemeToggle.tsx:50`). |
| S5 | 404 and error pages off the grid, heavier title, generic doc title | **Partly fixed** | Both pages use `PageHeader`: h1 at x=248, 32px/360, like every page (`notfound-desktop.png`, `r4b/out/sh-error-desktop.png`). The 404 tab title is still "Stitch" (N7). |
| S6 | Workspace switcher issues | **No longer applies** | Removed on purpose (8b29b21). |
| S7 | Wordmark weight differs phone vs desktop | **Fixed** | One `Wordmark` at weight 450 (`Logo.tsx:7-9`): 19px in the sidebar, 22px in the phone bar. Different sizes for two bar heights is fine. |
| S8 | Rail tooltips mixed | **Partly fixed** | The workspace tile is gone. The collapsed theme button still uses a native `title` (`ThemeToggle.tsx:40`), not `RailTip`. |
| S9 | 640–767 top nav vs doc | **Fixed** | The doc now describes it (`docs/design.md:75`). At 700px the links are 44px tall on touch and the active state is clear (`r4b/crops/u700a.png`, `s700.png`). Header is 111px. |

### Usage

| ID | Round 1 | Status | Evidence |
|---|---|---|---|
| U1 | Tables hide numbers on phone and tablet | **Partly fixed** | Phone is fixed: both tables stack below 640px (`usage-phone.png`), long model ids wrap inside 286px, no overflow. "≥" values no longer wrap (`whitespace-nowrap`, `:643`). **640px–about 1,047px is unchanged** (`u2.js`): Questions loses **Cost** at 767, 834 and 1024; at 640–700 it loses Tokens *and* Cost, and By model loses Cost and Avg latency. The Question column is about 110px at 834 (`r4b/crops/u834-runs.png`). The doc's "no figure sits off-screen" (`design.md:80`) only holds below 640. **Fix:** drop the share-bar column below `xl` (fold the bar under the model name, as on phone), let Mode and Status share one cell ("Deep · ● Completed") below `xl`, and keep the stacked layout up to `md` (`max-md:` instead of `max-sm:` in `globals.css:166`). |
| U2 | Cost formatting inconsistent | **Partly fixed** | Grouping and two decimals are fixed: "$12,345.68", "≥ $12,893.41", "≥ $1,234.50", "< $0.01", "$0.00" (`u1.js`). New bugs are in N2, and the four treatments are still there (N4). |
| U3 | Metric and provider chips merge | **Fixed** | Provider is a 170px dense `RichSelect`, 28px tall like the chips. It matches the Questions filter selects and drops under the chips on phone (`usage-desktop.png`, `r4b/crops/up2.png`). |
| U4 | Chart ticks and tooltip unfinished | **Not fixed** | 24h ticks still read "02:00 PM … 12:00 AM" with no date. The tooltip is still "01:00 AM / Tokens : 0" with the value in bar blue (`r4b/out/u-chart-tooltip.png`). Only its frame colours now come from `useChartTheme`. The 30d ticks happen to be even at 1440 ("Nov 4, 6, 8…"), but the first bar is unlabelled and spacing still depends on `minTickGap`. |
| U5 | Empty window: three grey slabs | **Not fixed** | `r4b/out/u-window-empty.png`: "No questions in this time window." / "No model calls in this window" / "No questions match these filters" with no filter set, plus the tool-calls card. |
| U6 | "Updated 11:52:52 AM" + pulsing dot | **Not fixed** | `:481-482`. Still seconds and `animate-pulse`. |
| U7 | Copy: runs vs questions, "in view", "From the price table" | **Partly fixed** | The tile hint now says "2 questions not fully priced". "Of finished runs" (`:518`), "30 in view" (`:592`) and "From the price table" (`:524`) remain. |
| U8 | Tokens tile repeats itself | **Not fixed** | "639K / 639,000 total" (`:520`). |
| U9 | Stat-strip orphan below `lg` | **Not fixed** | Cost spans a full row alone at 390–1023 (`:514`). This also feeds N2's truncation. |
| U10 | Tool-calls card; three disclosure styles | **Not fixed** | Usage still has a left chevron, and Settings' "Choose models…" and Advanced still have right chevrons. |
| U11 | Raw snake_case fallback; ms vs s | **Not fixed** | `TOOL_LABELS[t.tool] ?? t.tool` (`:234`). "Avg time" is in ms (`:242`) while latency is in s. |
| U12 | Row details | **Not fixed** | The status cell is still 1px high (1342 vs 1343). "31 unfinished" still wraps to two lines (`r4b/crops/u-modelcost.png`, `:187`). "Nov 23, 2026" still shows this year. |
| U13 | Empty state is a grey slab inside a white card | **Not fixed** | `usage-empty-desktop.png`. |
| U14 | Day buckets in the browser's zone | **Not fixed** | `tz_offset_minutes` from the browser (`:366`). |

### Settings

| ID | Round 1 | Status | Evidence |
|---|---|---|---|
| T1 | Steps in alphabetical order | **Fixed** | Planning → Analysis → Cross-checks → Review → Writing the answer → Suggestions (`ROLE_ORDER`, `:32-33`; `r4b/out/s-answers-steps.png`). Still open, Low: empty wells have no "Automatic" placeholder, ‹ › × are text glyphs that fade to 30% when disabled, and N12. |
| T2 | Two save behaviours; always-disabled Save | **Partly fixed** | The card is split ("Both apply as soon as you choose." / divider / "Limits and models" + "Changes here wait for Save."). Save and Discard appear only when dirty (`r4b/out/s-answers-dirty.png`). The row jump is N3 and the copy redundancy is N8. |
| T3 | Ragged provider action column | **Partly fixed** | Desktop is fixed: every key button is 96px with its right edge at x=1126, and every "Show models" ends at 1026 (`s1.js` → `rows`). "Show models (2)" → "Hide models" still shrinks 124→97px, so its left edge jumps 27px. **Phone:** still three row shapes (`settings-phone.png`, `s1.js` → `phoneRows`): rows with models put actions on line 2, xAI and Kimi keep "Add key" on line 1, and NVIDIA NIM drops "Add key" alone to line 2. At 700px every row is one line and aligned (`r4b/crops/s700.png`). |
| T4 | Remove key not red; Key unreadable; Cancel + Close | **Partly fixed** | "Remove key" is now `btn.ghostDanger`, computed rgb(164,37,40) = `--err` (`settings-managekey-desktop.png`). Section links are `ghostMuted`, computed `--body`. Groq still says "Add key" beside "Key unreadable", with "…this machine's encryption key. Add it again." (`:623,630`). Confirm-remove still shows **Cancel** and **Close** side by side (`r4b/out/s-remove-confirm.png`, `:504`). |
| T5 | Section links: tab-like, scroll away, right gutter | **Partly fixed** | Now quiet body-colour text links. Still not sticky, with no current-section state, and still a 240px empty gutter right of the 920px column at 1440. |
| T6 | Field widths 425 / 420 / 384 | **Fixed** | Prefer, If a model fails, Spending limit and Time zone are all 425px; Prefer, limit and zone share the right edge x=698 (`s1.js` → `fields`). |
| T7 | Repetition; RECOMMENDED tag | **Partly fixed** | The uppercase tag is gone from the trigger ("Balanced", `RichSelect.tsx` diff). In the list it is now plain muted text. The two "Applies as soon as you choose." became one line. Still there: the "Time zone" label under the "Time zone" heading (`BusinessTimezone.tsx:39`), "Applies as soon as you choose." in the time-zone description, and the new redundancy in N8. |
| T8 | Raw IANA "Asia/Kolkata" | **Not fixed** | `BusinessTimezone.tsx:14` (only `_`→space). |
| T9 | Bare number field "5.00" | **Not fixed** | No "$" adornment (`:689-704`). The label still carries "(US$)". |
| T10 | Logo tiles inconsistent; dark patches | **Fixed** | In dark mode every tile is dark with a faint ring. Anthropic and Gemini no longer glare (`r4b/crops/dlogos.png`). NVIDIA's eye is still tiny at 16px (cosmetic). |

---

## 3. Checks the brief asked for

- **Cost formatting stress** (`r4b/out/u-stress-desktop.png`, `u-stress-phone.png`):
  - Large values format correctly: "$12,345.68", "≥ $12,893.41", "48,120,000".
  - Tiny values format correctly: "< $0.01" in both tables.
  - "$0.00" for a free completed question.
  - Failures are N2 (tile) and N4 (markers).
- **Provider dropdown vs metric chips:** good (U3).
- **Stacked tables on phone:** the structure works and long ids wrap. N1 (clamp) and N9 (density) remain.
- **Settings provider rows:** desktop aligned. Phone has three shapes (T3).
- **Step order:** fixed (T1).
- **Split Answers card, Save/Discard only when dirty:** done. It jumps (N3).
- **Matching field widths:** fixed (T6).
- **RECOMMENDED tag:** removed (T7).
- **Sidebar top without the switcher:** balanced.
  - The logo row is a 40px band (mark 24px at x=16, wordmark 19px at x=48), then 12px, then the first nav row at y=68 (`s2.js` → `sidebar`).
  - The mark, nav icons and "Theme" share x=16, so the rail reads as one column. It looks calmer than round 1 (`r4b/crops/sb-top.png` vs `sb-top-r1.png`).
  - The only imbalance is at the bottom (S4).
- **New Stitch logo and Wordmark:** see Strengths. The 16px favicon is N10.
- **Phone top bar and tab bar:** the top bar is 55px with the logo, wordmark and one 32px theme button that has a 44px touch area (`::before` −6px). The tab bar is right (S2).
- **404 and error on the page grid:** yes (S5). The error page was triggered by malformed usage data: buttons are 32px with a mouse and 44px on phone, and the title is "Usage · Stitch" (`r4b/out/sh-error-*.png`).
- **Dark mode:** parity holds on Usage, Settings, the sidebar and stacked phone rows (`usage-desktop-dark.png`, `settings-desktop-dark.png`, `r4b/out/u-phone-dark.png`). "Remove key" is red in dark too.
- **44px touch on phone:** met everywhere on Usage, Settings and the 404 except the chip controls (N5) and one inline text link (`t1.js`).
- **Ask no longer capped:** affects the shell on wide screens (N6). No overflow at any width tested.
- **Tablet 640–767 header nav:** works with 44px links. This range is where the Usage tables are worst (U1).

---

## 4. What is genuinely good now (keep it)

**Shell**
- **No sideways overflow on any phone page.** `overflow-x-clip` on the shell root is a safety net that doesn't break `position: sticky` (`t2.js`: sidebar `top:0` after scrolling 700px, phone header `top:0`).
- **The new top of the sidebar is quieter and better proportioned.**
  - The removed switcher frees the strongest-contrast box from the top-left.
  - The ink "S" tile is now the single anchor, and the nav starts 44px higher.
  - Keyboard order stays logical: Skip → Stitch home → 5 pages → theme radiogroup → Collapse → page. Focus lands on the new page's `<h1>` after navigation.
- **The logo reads at UI sizes.** The dashed S reads as an S at 24 and 28px. It inverts cleanly in dark mode (`r4b/crops/logo24d.png`), and the serif wordmark is one weight everywhere.
- **404 and error pages now look like pages of this app:** same title position, size and weight as every other page, with a real primary button.

**Usage**
- **Money is formatted properly.** `Intl.NumberFormat` with grouping, fixed two decimals and "< $0.01" make the Cost column line up at the decimal from $0.00 to $12,345.68.
- **The provider filter is a single dense select** that matches the Questions filters, ending the nine-chip run-on.
- **Phone tables stack.** No figure is hidden on a phone. Long model ids wrap inside the block, and the share bar is dropped there.

**Settings**
- **Desktop provider list is a clean grid:** fixed 96px key buttons, one right edge (x=1126), and "Show models" right-aligned at x=1026.
- **One field width (425px) for every single field,** sharing a right edge.
- **Steps run in pipeline order,** matching the doc.
- **Destructive styling is right.** "Remove key" is a proper red ghost; Confirm is solid red with focus on Cancel.
- **The Answers card states its two save modes,** and Save/Discard appear only when there is something to save.
- **Dark provider tiles are even.** They are dark with a faint ring, so no bright patches.

---

## 5. Scorecard (my area)

| | High | Medium | Low |
|---|---|---|---|
| Round 1 open | 3 | 9 | 21 |
| Round 2 open | 1 (N1) | 9 (N2–N5, U1 rest, U4, U5, S3, T4 rest) | 24 |

**Round 2 Low items:**
- **Shell:** S4, S8 (theme `title`), N6, N7, N10, N11.
- **Usage:** U6, U7 rest, U8, U9, U10, U11, U12, U13, U14, N9.
- **Settings:** T1 leftovers, T3 rest, T5 rest, T7 rest, T8, T9, N8, N12.

**Overall:** the loud problems are gone. The 404, phone overflow, money formatting, step order, field widths, red "Remove key" and the provider select are done well, and the shell feels calmer without the switcher. But the 44px touch pass and the new cost formatter each introduced a visible glitch (clamped-text slivers on touch, "≥ < $0.01"). The Save row's "no jump" promise isn't kept, and the mid-width tablet/laptop range still hides Cost on the cost page. About half of round 1's Low list and four Mediums are untouched.
