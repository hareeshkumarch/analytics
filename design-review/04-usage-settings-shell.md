# Design review 04: Usage, Settings and the app shell

Reviewer scope: `/usage`, `/settings`, and the app shell (sidebar, collapsed rail, phone top bar and bottom tab bar, workspace switcher, theme control, 404 and error pages). I checked every finding against a screenshot and the source. Where a provided screenshot didn't show the state, I took my own. They are in
`/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/r4/out/` (called `r4/out/…` below). Those shots used a usage mock that honours `bucket`/`since`, so the 24h/30d/90d windows render the way the real API would.

Severity: **High** = looks broken or blocks a task. **Medium** = clearly below a polished product's bar. **Low** = polish.

---

## Summary: top findings, ranked

| # | Sev | Finding | Where |
|---|-----|---------|-------|
| 1 | High | The 404 page's only way out, "Go to Ask", renders as plain unstyled text: no button, no underline | `app/not-found.tsx:2,9` |
| 2 | High | On phones, the bottom tab bar's labels are cut off and the Ask start page pans sideways by 8px | `features/ask/AskView.tsx:932`, `components/AppShell.tsx:187,319` |
| 3 | High | Usage tables hide their numbers on phone and tablet. Cost and latency sit off-screen, and "≥ $0.0060" wraps into a clipped "$0.0" | `UsageView.tsx:161,606,638` |
| 4 | Medium | Cost formatting is inconsistent: no thousands separators ($12893.41), a 4-decimal "≥ $0.0060" in a 2-decimal column, and "Unknown" vs "≥" for the same situation | `UsageView.tsx:80-84,190-196,639-645` |
| 5 | Medium | "Choose models for each step" lists the steps alphabetically by internal id, so "Writing the answer" comes first and "Planning" fourth | `SettingsView.tsx:200` |
| 6 | Medium | In By model, the metric and provider chip groups merge into one row of 7–9 chips with two selected and no separation | `UsageView.tsx:135-153` |
| 7 | Medium | Chart axis and tooltip look unfinished: "02:00 PM", no day marker at midnight, uneven tick spacing, and the stock Recharts tooltip ("Tokens : 191,700" in blue) | `UsageView.tsx:249-253`, `UsageBarChart.tsx:29-35` |
| 8 | Medium | An empty time window shows three grey boxes with three different phrasings, including "No questions match these filters" when no filter is set | `UsageView.tsx:559-560,159,595-604` |
| 9 | Medium | Answers card mixes two save behaviours, and a grey disabled Save is always on show | `SettingsView.tsx:650-670,815-837` |
| 10 | Medium | Provider rows: the action column is ragged ("Show models" jumps 27px), and on phone the rows wrap inconsistently | `SettingsView.tsx:569-620` |
| 11 | Medium | "Remove key" is meant to be red but renders in ink (class conflict); "Key unreadable" offers "Add key" next to encryption jargon | `SettingsView.tsx:492,617,622-625`, `ui.tsx:39-40` |
| 12 | Medium | The current sidebar page is hard to tell from a hovered row in light mode | `ui.tsx:72-74` |

The Low items are listed per area further down.

---

## 1. App shell

### High

**S1. The 404 call to action is unstyled text.**
- *See:* `notfound-desktop.png`. "Go to Ask" sits under the paragraph as plain 14px ink text with no fill, border or underline. It doesn't look clickable, and it's the only way out of the page.
- *Verified:* the server HTML is `<a href="/ask">Go to Ask</a>` with no `class` at all (curl of `/does-not-exist`). Playwright confirms: `class=null`, transparent background, 0 padding.
- *Cause:* `app/not-found.tsx` is a Server Component. It imports `btn` from `components/ui.tsx`, which is a `"use client"` module. In a Server Component, a non-component export from a client module isn't the real object, so `btn.primary` comes back `undefined` (`not-found.tsx:2,9`). `app/error.tsx` is a client component, so its buttons are fine. Nothing else in `app/` is affected.
- *Fix:* move the class strings (`btn`, `btnSm`, `cx`, the `*Cls` constants) into a plain module with no `"use client"` (for example `components/classes.ts`) and re-export them from `ui.tsx`. Or add `"use client"` to `not-found.tsx`. While you're in there, give the 404 a secondary "Go back" next to the primary.

**S2. The bottom tab bar is clipped on phones, on the app's first screen.**
- *See:* `ask-ready-phone.png` (the tab bar shows icons only, with the labels cut off at the bottom edge) and `r4/out/phone-vp-ask.png` (same thing at a true 390×844 viewport). Compare `r4/out/phone-vp-usage.png`, where the labels show.
- *Verified:* on `/ask` at 390px, `document.scrollWidth` is 398 and the layout viewport is 398×862. The page is 8px too wide, so mobile Chrome widens the layout viewport. The `fixed bottom-0` tab bar then sits partly below the visible screen, and the page pans sideways.
- *Cause:* the Ask hero's dot grid is `absolute -inset-x-6` (`features/ask/AskView.tsx:932`) and spills 8px past the screen edge. Nothing in the shell clips sideways overflow (`AppShell.tsx:187` root and `:305` main).
- *Fix:* clip the decoration (`overflow-x-clip` on the hero wrapper, or `inset-x-0`). Also add `overflow-x: clip` to the shell's root flex container (`AppShell.tsx:187`), so no future page decoration can push the tab bar off-screen. The tab bar itself is well built (S-strengths).

### Medium

**S3. The current sidebar page is too faint.**
- *See:* `usage-desktop.png` and `r4/out/sidebar-hover.png` (hovering Data while on Usage).
- *Measured:* sidebar background `#F2F1EC` (242). Hover tint is 233. Current page is 225. The current row is only 8 levels darker than a hovered row, and its weight goes from 450 to 540, which is barely visible at 14px. When the pointer rests on another row, the two look almost alike.
- *Source:* `ui.tsx:72` (`navActiveCls bg-ink/[0.07]`) and `:74` (`navIdleCls hover:bg-ink/[0.04]`).
- *Fix:* keep the no-accent-bar rule, but raise the current tint to about 10–11% in light mode, or put the current row on `bg-surface` with the 1px `ring-ink/10` edge the segmented control uses. Drop the hover to about 3%. Dark mode (current row 60 on 31) is already fine.

### Low

- **S4. The bottom of the sidebar is busy and its right edges don't line up.**
  - "Theme" plus a framed 3-icon segment, then "Collapse" plus a framed "Ctrl B" key: two outlined boxes stacked in the corner.
  - The segment ends at x=207 but the key ends at x=199 (measured), because the Collapse button has `px-2` (`AppShell.tsx:287-297`) and the theme row doesn't (`ThemeToggle.tsx:50`).
  - Fix: show the shortcut hint only on hover or focus (it's already in the tooltip and the aria-label), or align both rows to the same right inset.
- **S5. The 404 and error pages sit off the page grid.**
  - `mx-auto max-w-lg py-16` puts the heading at x=572, while every other page title sits at x=248 (`notfound-desktop.png`). The text is left-aligned inside a centred box, so it is neither aligned nor centred.
  - The headings use weight 450 with `tracking-[-0.02em]` (`not-found.tsx:7`, `error.tsx:12`), while `PageHeader` uses 360 (`PageHeader.tsx:13`). The 404 looks heavier than every other page.
  - The 404's document title is just "Ledgerline".
  - Fix: render the page through `PageHeader` at the normal grid position, and export `metadata = { title: "Page not found · Ledgerline" }`.
- **S6. Workspace switcher.**
  - An expanded trigger truncates long names with no tooltip; `title` is set only when collapsed (`WorkspaceSwitcher.tsx:165`). See `r4/out/ws-long.png`.
  - On phone the menu is as wide as the trigger area, so the full name is never readable (`r4/out/ws-menu-phone.png`).
  - Menu items are about 30px tall (`py-1.5`, `:211-212`) and the phone trigger is 32px tall (`:169`); neither uses `coarseTallCls`. The design doc asks for 44px touch targets.
  - The create dialog asks for a "Slug (optional)" (`:290`), which is jargon for this audience. Use "Short ID (optional)" or hide it under "More options".
  - "Creating…" shows no `<Spinner/>` (`:312`), unlike every other busy button.
- **S7. The wordmark weight differs between phone and desktop.** The phone top bar uses `text-[20px] font-semibold` (`AppShell.tsx:191`); the desktop sidebar uses `text-[19px] font-medium` (`:238`). Compare `ask-ready-phone.png` with any desktop shot. Pick one.
- **S8. Collapsed rail tooltips are mixed.** Nav items get the styled `RailTip` (`r4/out/rail-tooltip.png`, good). The workspace "F" tile and the theme button only have native `title` tooltips (`WorkspaceSwitcher.tsx:165`, `ThemeToggle.tsx:40`), which are slower, styled by the OS, and absent on touch. Use `RailTip` for all rail controls.
- **S9. 640–767px gets a top text nav, not the bottom tab bar the design doc specifies for < 768px.** See `AppShell.tsx:199` (`hidden sm:block`) and `:321` (`sm:hidden`); screenshot `r4/out/w700-settings.png`. It works well, so update the doc or the breakpoint so they agree.

---

## 2. Usage

### High

**U1. On phone and tablet the tables hide the numbers this page exists to show.**
- *Phone (`usage-phone.png`, crops in `r4/out`):*
  - By model shows only the model name and a share bar. Calls, Tokens, Cost and Avg latency are all scrolled off to the right; the only cue is a faint fade on the header.
  - Questions shows only When and a 2-line-clamped Question. Mode is cut ("Dee", "Qui"), and Status and Cost are invisible.
- *Tablet 834 (`r4/out/usage-tablet.png`):*
  - By model loses "Avg latency".
  - Questions loses Cost, which is the key column on a cost page.
  - The failed row's "≥ $0.0060" wraps, leaving a clipped "$0.0" on a second line (zoom: `r4/out/../tab-runs.png`).
- *Source:* all three tables are `min-w-[720px]` inside an `HScroll` (`UsageView.tsx:161,225,606`, `DataTable.tsx:93-96`). The 28% share-bar column (`:163`) takes space even on phone. The cost `<td>` has no `whitespace-nowrap` (`:638`).
- *Fix:*
  - Below `sm`, render By model and Questions as stacked list rows. By model: name and provider on the left, cost and tokens on the right, the share bar as a 2px line under the row. Questions: question on two lines, then "12 min ago · Deep · ● Completed · $0.09".
  - On tablet, drop the share-bar column below `lg` (or move the bar under the model name) so all columns fit in 636px.
  - Add `whitespace-nowrap` to every numeric `td`.

### Medium

**U2. Cost formatting is inconsistent and breaks at real scale.**
- *See:* `usage-desktop.png` and `r4/out/usage-stress-desktop.png`.
- `formatCost` uses `toFixed` (`UsageView.tsx:80-84`). The result:
  - Big totals have no grouping: "≥ $12893.41" in the stat tile and "$12345.68" in By model, right next to "48,120,000" tokens that are grouped.
  - Sub-cent values show 4 decimals with a trailing zero ("≥ $0.0060") in a column of 2-decimal values, so the decimals no longer line up.
- One situation, three treatments:
  - By model: grey "Unknown" (`:190-196`).
  - Run rows: grey "≥ $x" (`:639-645`).
  - Stat tile: ink "≥ $2.82" with the hint "2 runs not fully priced" (`:520-521`).
- *Fix:*
  - Format with `Intl.NumberFormat(undefined,{style:"currency",currency:"USD"})`, with 2 decimals and "< $0.01" for sub-cent values.
  - Use one marker for "partly priced" everywhere, for example "≥ $0.41" plus a small "partly priced" tooltip. Reserve "Unknown" for "no price at all", and say so in the column legend.
  - Spell "≥" out in the tile hint ("At least $2.82: 2 questions had no price").

**U3. In By model, two independent filter groups read as one row.**
- *See:* `usage-desktop.png`: "Tokens Cost Calls All providers Anthropic Groq OpenAI" is one continuous run with two outlined chips. With more providers it becomes 9 chips (`r4/out/usage-stress-desktop.png`).
- *Source:* two `FilterChips` in one `flex gap-2` (`UsageView.tsx:135-153`).
- *Fix:* turn the provider filter into a dense `RichSelect` ("All providers ▾"), matching the status and mode selects in the Questions card. Or at least put a 1px vertical divider and 16px between the groups and give each a visible lead-in ("Show" / "Provider").
- It also doesn't help that this metric switch and the chart's look identical but are independent. This is intended in the design doc, but the By model description line is the only hint.

**U4. The chart's axis and tooltip need finishing.**
- *24h (`r4/out/usage-chart-24h.png`):*
  - Ticks read "02:00 PM", "04:00 PM": `hour:"2-digit"` (`UsageView.tsx:251`) adds a leading zero and ":00".
  - Midnight shows "12:00 AM" with no date, so you can't tell which bars are yesterday.
  - Fix: `hour:"numeric"` ("2 PM"), and label the midnight tick with the date ("Dec 1").
- *30d/90d/all (`r4/out/usage-chart-30d.png`, `-90d.png`, `-all.png`):*
  - Tick spacing is uneven ("Sep 6, 11, 16, 21, 26, Oct 1, Oct 5…", "Aug 29, Sep 5, Sep 11…"), and the first bar has no label. Recharts' `minTickGap` (`UsageBarChart.tsx:29`) is picking ticks.
  - Fix: pass explicit `ticks` (every Monday for 30d, the 1st and 15th for 90d/all), and consider weekly buckets for 90d/all. At 90 bars the chart reads as a barcode.
- *Tooltip (`r4/out/usage-chart-tooltip.png`):*
  - It's the stock Recharts tooltip: "Tokens : 191,700" with a space before the colon, the value in bar-blue, and a hairline border instead of the system's popover edge (`UsageBarChart.tsx:31-35`).
  - Fix: a custom `content` using `popoverCls`, a bold value in ink, and the date as a muted title. Show cost and questions for that bucket too.
- *Empty buckets:* an empty day (Nov 26 in `usage-desktop.png`) is just a gap. That's correct, and the doc asks for gap-filling, but a 1px baseline stub would make "zero" read as data rather than missing data.

**U5. An empty time window is a wall of grey with mixed copy.**
- *See:* `r4/out/usage-window-empty.png` (workspace has runs, window has none):
  - Three stacked grey panels: "No questions in this time window." (with full stop), "No model calls in this window" (no full stop), and "No questions match these filters", even though no filter is set.
  - The collapsed "Technical details" card still shows.
  - The chart message uses `text-base text-secondary` (`:560`), while the other two use the `EmptyState` medium-ink title.
- *Source:* `UsageView.tsx:559-560,159,595-604`.
- *Fix:* when `matched_count===0` and no filters are set, show one `EmptyState` under the stat strip: "No questions in the last 24 hours", with a secondary button "Show last 7 days". Hide the By model, tools and Questions cards. Make the Questions copy conditional on `filtersActive`.

### Low

- **U6. The "Updated" stamp is noisy.**
  - "Updated 11:52:52 AM" shows seconds that change every 15s, beside a green dot that pulses forever (`UsageView.tsx:477-480`).
  - It's bottom-aligned with the 2-line description (`PageHeader items-end`), so it floats mid-air on the right.
  - Fix: "Updated just now" / "Updated 2 min ago", a static dot, and align it with the title row or put it next to the time-window chips.
- **U7. Copy is inconsistent.**
  - The page says "questions", but the stat hints say "Of finished runs" and "2 runs not fully priced" (`:515,521`).
  - The Questions card header says "30 in view" while the footer says "Showing 6 of 30 questions" (`:589,655`); "in view" contradicts it. Use "30 questions".
  - The cost hint for an empty or fully priced window is "From the price table", which means nothing to this audience (`:521`).
- **U8. The Tokens tile repeats itself:** "639K" over "639,000 total" (`:517`). Use the hint for something useful, such as "≈ 21K per question" or the change versus the previous window.
- **U9. The stat strip leaves an orphan on tablet.** It is 5 tiles at `lg` but 2 columns below, so Cost spans a full row alone (`r4/out/usage-tablet.png`, `:511`). Use `md:grid-cols-3` (3+2), or 5 across from `md` with smaller values.
- **U10. "Technical details: tool calls" is a whole card for one collapsed line** (58px tall, `:217`). It's also a third disclosure style:
  - here: chevron on the left;
  - Settings "Choose models for each step": chevron at the far right (`SettingsView.tsx:715`);
  - Advanced: chevron at the far right of the card header (`IncidentControls.tsx:223`).
  - Fix: fold it into the By model card's footer as a `textBtnCls` link, and pick one disclosure pattern app-wide.
- **U11. Tool table.**
  - Unknown tool ids fall back to raw snake_case (`TOOL_LABELS[t.tool] ?? t.tool`, `:231`). Use `humanize()` as the fallback.
  - "Avg time" is shown in ms while model latency is shown in s (`:239` vs `:199`). See `r4/out/usage-tools-open.png`.
  - Zero cells could be muted so non-zero failures stand out.
- **U12. Row details.**
  - The status cell sits 1–2px lower than its neighbours because it's an inline-flex box on the baseline (measured line top 831 vs 830; `:631`).
  - "31 unfinished" wraps onto two lines in a narrow Calls column (`r4/out/usage-stress-desktop.png`, `:183`); add `whitespace-nowrap`.
  - Dates older than 7 days include the current year ("Nov 22, 2026", `lib/workspace.ts:146`). Drop the year when it's this year.
- **U13. The empty-state card is a grey slab.** `EmptyState` (`bg-panel`) is wrapped in a white `cardCls` with `overflow-hidden` (`:528-537`), so the card has no white at all (`usage-empty-desktop.png`). Use the EmptyState directly with a white surface, or drop the card wrapper. The five "0 / —" tiles above add little; collapse them or grey them out until there's data.
- **U14. Day buckets use the browser's time zone** (`tz_offset_minutes` from the browser, `:363`), while Settings defines a workspace Time zone "used for dates". A user in UTC looking at an Asia/Kolkata workspace sees different day boundaries from the ones Ask uses. Use the workspace zone, or label the axis with the zone used.

---

## 3. Settings

### Medium

**T1. The steps appear in a meaningless order.**
- *See:* `r4/out/settings-expanded-light.png`. "Choose models for each step" lists Writing the answer, Analysis, Review, Planning, Cross-checks, Suggestions.
- *Cause:* `routeRoles` is sorted alphabetically by internal id (`answer_composer`, `data_specialist`, `evidence_reviewer`, `planner`…) at `SettingsView.tsx:200`.
- *Fix:* sort by pipeline order, the same order the design doc lists: Planning → Analysis → Cross-checks → Review → Writing the answer → Suggestions. Number them ("1 Planning") so "in order, left to right" has a visible frame.
- *Related:* steps with no route (Review, Cross-checks, Suggestions) show an empty well with only "+ Add model" and no word on what happens now. Add placeholder text in the well, such as "Automatic: picked by Balanced". The ‹ › × controls inside the chips are text glyphs at 24px, and they fade to 30% when disabled (`:769,781,791`). Use the icon set.

**T2. The Answers card has two save behaviours and an always-disabled Save.**
- *See:* `settings-desktop.png`. "Prefer" and "If a model fails" apply instantly ("Applies as soon as you choose." under each), but further down the same card a flat grey "Save" (`btn.primary` disabled) says "Saves the spending limit and the models for each step."
- At rest, the grey block reads as a broken form.
- After changing Prefer, users see a disabled Save and can't tell whether their change was kept. The only confirmation is a toast.
- *Source:* `SettingsView.tsx:650-670` and `:815-837`.
- *Fix:* split the card visually. Put "How answers are made" (the two instant selects) on top. Put a "Limits and models" sub-panel (spending limit plus the step editor) below a divider, with its own heading.
- Show Save / Discard only when dirty, as a slim sticky bar at the bottom of the viewport ("Unsaved changes · Discard · Save"). Or keep it in place but replace the disabled button with the hint text alone.
- The dirty state is already good (`r4/out/settings-dirty-pause.png`). Keep that.

**T3. The provider rows' action column is ragged.**
- *See:* `settings-desktop.png`. "Show models (2)" starts at x=903 in the OpenAI and Anthropic rows, but at x=930 in Gemini and Groq (measured). The key button is 95px ("Manage key") or 70px ("Add key"), so everything to its left shifts. Rows without models (xAI, Kimi, NVIDIA) have nothing in that slot.
- "Show models" turning into "Hide models" also changes the button's width (`:607`).
- *Phone (`settings-phone.png`):* rows with models drop their actions to a second line; xAI and Kimi keep "Add key" inline; NVIDIA NIM wraps "Add key" because its name is longer. Three row shapes in one list.
- *Source:* `SettingsView.tsx:569-620` (`flex-wrap` plus an `ml-auto` cluster).
- *Fix:*
  - Give the key button a fixed `min-w-[104px]` and the models toggle a fixed-width slot (render an invisible placeholder when there are no models).
  - Use "Models (2) ▾" with a rotating chevron instead of swapping the label.
  - Below `sm`, use one layout for every row: line 1 is logo, name and status; line 2 is the actions, right-aligned.
  - Optionally drop the inner bordered list on phone. Card inside card inside page padding leaves rows only about 290px wide.

**T4. Destructive and error states are under-signalled.**
- **"Remove key" renders ink, not red.** `cx(btn.ghost, "text-err")` (`SettingsView.tsx:492`) loses to the `text-ink` already inside `btn.ghost` (`ui.tsx:39-40`); computed colour is `rgb(17,17,17)` in light mode (`settings-managekey-desktop.png`).
  - The same conflict silently drops `text-body` from the section links (`SettingsView.tsx:529`, computed ink).
  - Fix: add a `btn.ghostDanger` variant to `ui.tsx` rather than overriding at the call site, as the file's own rules say.
- **"Key unreadable" (Groq) still offers "Add key"** (`:617` keys off `configured`, not `key_status`), with the line "The saved key can't be read with this machine's encryption key. Add it again." (`:622-625`).
  - For a non-technical user, "encryption key" is a second, different kind of key.
  - Fix: label the button "Replace key" (or "Re-enter key"), and use the copy "Ledgerline can no longer read the saved key. Paste it again to reconnect Groq." Sorting rows that need attention to the top would also help.
- **The confirm-remove state shows "Cancel" and "Close" side by side** (`r4/out/settings-remove-confirm.png`, `:481-499`). Hide Close while the confirmation is open.

### Low

- **T5. Section links.**
  - The four jump links look like a tab bar with nothing selected: ink, borderless, `btnSm.ghost` (`:524-534`).
  - They scroll away with the page (about 1,500px tall), so they're only useful at the top.
  - Meanwhile the 920px column leaves a 240px empty gutter on the right at 1440 (`settings-desktop.png`), and the right edge jumps between Usage (full width) and Settings.
  - Fix: from `xl`, move the links into a sticky left-hand mini table of contents that highlights the section in view. Or keep them on top but make them sticky with a current-section underline.
- **T6. The three field widths don't line up.** Prefer / If a model fails are 425px, the spending limit 420px, and Time zone 384px (measured: right edges at 698, 693, 657). The 5px step between Prefer and the limit is visible. Use one width, the half-column.
- **T7. Repetition and noise.**
  - "Applies as soon as you choose." appears twice side by side, and again in the Time zone description.
  - The Prefer trigger carries an uppercase "RECOMMENDED" tag after selection (`RichSelect.tsx:221-223`); keep it in the dropdown only.
  - "Time zone" label directly under the "Time zone" heading (`BusinessTimezone.tsx:39`).
- **T8. Time zone shows the raw IANA id "Asia/Kolkata"** (`BusinessTimezone.tsx:14`). For this audience: "India: Kolkata (GMT+5:30)".
- **T9. The spending limit is a bare `type=number` field reading "5.00".** Add a "$" prefix inside the field. An empty field reads "No limit", which is good.
- **T10. Provider logos.**
  - The brand tiles change treatment per provider: a light tile for Anthropic and Gemini, near-black for OpenAI, NVIDIA and xAI (`ConnectorLogo.tsx:134-142`).
  - In dark mode the Anthropic and Gemini tiles become bright patches, and NVIDIA's dark tile disappears into the card (`settings-desktop-dark.png`).
  - NVIDIA's eye mark is illegible at 16px.
  - Acceptable for brand marks, but a 1px `ring-ink/10` that shows in dark mode, plus a slightly larger glyph, would even it out.

---

## 4. Dark mode and phone

- **Dark parity is good** across Usage and Settings (`usage-desktop-dark.png`, `settings-desktop-dark.png`, `r4/out/settings-expanded-dark.png`): tokens map cleanly, bar colour lifts to `#519CED`, status pills keep contrast, and focus rings are visible.
  - "Remove key" stays ink in dark mode too (T4).
  - The error line "Failed: see the run for details" is a soft pink that still reads clearly.
- **Phone:**
  - The tab bar has 78×56 targets, an active icon tile and an 11px label, and the top bar has a compact theme button with a 44px touch area. Both are good.
  - Fix the tables (U1), the provider row shapes (T3) and the clipped tab bar on Ask (S2).
  - The workspace trigger and its menu items are below 44px on touch (S6).

---

## What is genuinely good (keep it)

**Shell**
- **Clean left edge.** The logo mark, workspace initial tile, nav icons and "Theme" label all start at x=16 (measured), so the sidebar reads as one column.
- **Accessibility basics are done right.**
  - A skip link comes first in tab order.
  - Focus moves to the new page's `<h1>` after navigation (`AppShell.tsx:52-69`).
  - Tab order is logical: logo → workspace → 5 nav items → theme → collapse → page.
  - Every stop shows the 2px `#257DE0` focus ring (walked with the keyboard; `r4/out/focus-ask.png`, `focus-i8.png`).
- **The theme control is a real radiogroup** with arrow-key support (`ThemeToggle.tsx:24-31`).
- **The collapsed rail is tidy.** Icons are centred, the active state survives, and tooltips are styled (`RailTip`). The workspace menu opens at a usable 224px width from the rail (`r4/out/rail-ws-menu.png`). The shortcut label is platform-aware (⌘ B / Ctrl B) and doesn't fire inside text fields (`AppShell.tsx:151-162`).
- **The phone tab bar is right:** 5 equal 78×56 targets, a safe-area inset, a translucent blurred background, and an icon tile plus heavier label for the current page.

**Usage**
- **A clear stat strip.** Five hairline-divided tiles, tabular numbers, short hints. The "≥" honesty marker for partly priced cost, and "2 unfinished" under Calls, are rare and valuable touches.
- **Gap-filled timelines and URL state.** Empty days and hours are kept as gaps (`fillBucketGaps`), and window, metric, status, mode, search and provider all live in the URL.
- **A solid questions table.** Server-side sort with a clear active column, right-aligned numbers, a 2-line clamp with the full question in `title`, a failed-row note, and honest pagination ("Showing 6 of 30 questions", "Show 24 more").
- **Good phone adaptation of the controls.** The time-window chips become a select, and the stats reflow to 2 columns.

**Settings**
- **Plain language throughout.** Step names (Planning, Cross-checks, Writing the answer), "If a model fails" with sublabels, "Spending limit per question", and the providers intro ("One provider is enough to start").
- **The inline key editor is well designed.** It opens in the provider's own row, focuses the field, and offers a "Get a key from OpenAI" deep link, reassurance about storage, a show/hide toggle, and a "Check saved key" that is disabled with an explanation while a new key is typed.
- **Remove is properly two-step.** The red "Confirm remove" comes with focus moved to Cancel.
- **Unsaved-change handling.** Save, "Discard changes" and "Unsaved changes" appear when edited, and there's a `beforeunload` guard.
- **Advanced is safe by design.** It opens by itself while something is paused, asks why before pausing, and resumes in one click.
- **The zero-provider state is handled** with a clear amber notice (`settings-none-desktop.png`).

---

## Extra captures referenced

All are in `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/r4/out/`:

- **Usage:**
  - `usage-chart-24h.png`, `usage-chart-30d.png`, `usage-chart-90d.png`, `usage-chart-all.png`, `usage-chart-tooltip.png`
  - `usage-tools-open.png`, `usage-stress-desktop.png`, `usage-tablet.png`, `usage-window-empty.png`
- **Settings:**
  - `settings-expanded-light.png`, `settings-expanded-dark.png`, `settings-dirty-pause.png`
  - `settings-groq-editor.png`, `settings-remove-confirm.png`
- **Shell:**
  - `sidebar-hover.png`, `focus-ask.png`, `focus-i8.png`, `dark-sidebar.png`
  - `rail-tooltip.png`, `rail-ws-menu.png`, `rail-bottom.png`
  - `ws-long.png`, `ws-long-phone.png`, `ws-menu-phone.png`
  - `phone-vp-ask.png`, `phone-vp-usage.png`, `phone-vp-settings.png`, `w700-settings.png`
