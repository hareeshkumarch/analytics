# Design review, round 2. Report 03: Data and Dashboard

Scope: `/data` (features/data/*, components/SampleDataButton.tsx, components/ConnectorLogo.tsx, lib/connectors.ts) and `/dashboard` (features/dashboard/DashboardView.tsx), plus the shared pieces they lean on (components/ChartPlot.tsx, AnswerCharts.tsx, DataTable/`table-stack` in app/globals.css).

Baseline: round-1 report `design-review/03-data-dashboard.md` (5 High, 14 Medium, 10 Low) and its captures in `design-review/shots/` and `design-review/extra-03/`.

Evidence for this round:
- The current screenshots in `design-review/round2/shots/` (data-*, dashboard-*).
- 30 extra captures in **`design-review/round2/extra-03/`**. File names start with `r2-`. They cover the header toggle, re-import, 8 datasets with long names, the phone stacked tables in view and edit mode, a metric added on a phone, 1100px width, the dark catalog, and the dashboard with stale pins, 8 pins, the alert form and a tablet card.
- DOM measurements from Playwright scripts (Chromium, 1x, the corrected mock, `(pointer: coarse)` true on phone and tablet): focus state, Tab order, arrow-key moves, element boxes, tick label positions, gaps between cards, contrast.
- The code at HEAD (`git diff 4488d7c..HEAD`).

All file:line references are to `frontend/src` unless a path says otherwise.

---

## Verdict

The Data page is much better.
- The page is flat now. The datasets are plain navigation rows, their names wrap, the status is a dot and a word, and "Needs approval" is said once.
- The blue rectangle on deep links is gone.
- Metric sentences now name their rows.
- The preview is a real one-Tab-stop grid, and its keyboard model works end to end (measured below).
- On a phone every control I measured is 44px. The definitions and columns tables stack cleanly when you read them.

The Dashboard got only the mechanical fixes:
- Even chart ticks.
- Cards no longer stretched.
- A sentence under the figure.

The equal-height hole has moved **out of** the card and into the grid: 222px of bare canvas at 1440, 330px with the alert form open. Everything else from round 1 on the Dashboard is untouched: the button hierarchy, the alert format, the KPI layout, the empty state, the failed card and the jargon.

The main regression is in the new phone stacking. In **edit mode** on a phone, the "Remove" button sits on top of the currency field. A metric you add renders as an unlabelled 2×2 grid.

---

## Scorecard

| | High | Medium | Low |
|---|---|---|---|
| Round 1 (open at the time) | 5 | 14 | 10 |
| Round 2: round-1 items still open, at today's severity | 0 | 11 | 10 |
| Round 2: new issues (regressions and newly visible) | 1 | 4 | 9 |
| **Round 2 total open** | **1** | **15** | **19** |

Verification tally of the 29 round-1 items: **8 Fixed**, **5 Partly fixed**, **16 Not fixed**, 0 No longer applies. The compound-formula case in H2 is moot for the backend, but the code still handles it badly; see N2.

**Impression in one line:** the Data page now looks like a calm, deliberate product. The Dashboard still reads like a pinboard, and its holes have only moved. The new phone table pattern needs its edit mode finished before it ships.

---

## Regressions and new issues (ranked)

### R1. High: phone edit mode on "What Ask can count": Remove overlaps the currency field, and unit values are cut
- **What you see:** under Edit definitions on a phone, each metric block shows a Unit field and a Currency field side by side.
  - The ghost "Remove" button is drawn over the right edge of the Currency field.
  - Remove floats 18px above the fields, at the top of its cell.
  - The unit values are cut to "custom" and "cancel".
  - It looks broken, and it is the screen where someone edits what Ask is allowed to count.
- **Screenshots:** `round2/extra-03/r2-crop-edit-phone.png` (full page: `r2-p-defs-edit-phone.png`).
- **Measured at 390px:**
  - The Unit/Currency cell spans x 52–187, but the Currency input runs to x 218.
  - The Remove cell starts at x 203, so they overlap by 15px horizontally.
  - Vertically, Remove spans y 1009–1053 and the inputs y 1027–1071.
- **Cause:**
  - `features/data/DefinitionsTab.tsx:271-300` gives two fixed `!w-20` inputs plus a gap: 166px in a 135px half-column of the `.table-stack` grid (`app/globals.css:163-205`, two columns).
  - The actions cell (`DefinitionsTab.tsx:305-322`) has no `data-label`, so it becomes the second grid column, top-aligned.
  - The stacked layout was built for the read-only table only.
- **Fix:**
  - In edit mode, mark the unit cell `data-stack-wide`.
  - Let its inputs be `flex-1` (or `w-full`) under 640px.
  - Move Remove/Restore into the lead row, as a trailing ghost button beside the name input, and `data-stack-hide` the actions cell on phones.
  - Add an edit-mode phone screenshot test next to `tests/preview-keyboard.spec.ts`.

### R2. Medium: a metric added in edit mode shows as an unlabelled 2×2 grid on phones
- **What you see:**
  - Top-left: "Paid invoices New".
  - Top-right: the sentence "Counts the rows in customers", squeezed into 135px.
  - Bottom-left: "count".
  - Bottom-right: "Discard".
  - There are no column labels, unlike every other block in the same table.
- **Screenshot:** `r2-p-new-row-phone.png`, `r2-p-defs-added-phone.png`.
- **Cause:** the pending-add rows (`DefinitionsTab.tsx:326-347`) never got `data-stack-lead`, `data-label` or `data-stack-wide`.
- **Fix:** give them the same attributes as the rows above. Better, render existing and new rows with one row component so the two can't drift apart again.

### R3. Medium (round-1 H4, partly fixed): the empty band moved from inside the card to between cards
- **What you see:** cards no longer stretch, but a two-column CSS grid still makes each row as tall as its tallest card. The short card now leaves a band of bare canvas under it, and the next row starts below the tall neighbour. The grid looks unfinished.
- **Measured gaps:**

  | Case | Gap |
  |---|---|
  | Under "Confirmed payouts" at 1440 | 222px (the same number round 1 measured *inside* the card) |
  | Same at 1280 | 226px |
  | Alert form open on the neighbour | 330px |
  | 8 pins | 222px, 147px and 48px |

- **Screenshots:**
  - `round2/shots/dashboard-desktop.png` and `-dark`;
  - `r2-dash-desktop.png`, `r2-dash-alert-desktop.png`, `r2-dash-8-desktop.png`.
  - Compare round 1: `extra-03/x-dash-alert-desktop.png`.
- **Cause:** `features/dashboard/DashboardView.tsx:432` `grid items-start gap-3 xl:grid-cols-2`. Removing `mt-auto` (`:577`) fixed the inside of the card, not the grid.
- **Fix:**
  - Either: let headline-only answers be compact KPI tiles (label, value, freshness, status) in their own row of 3–4, and give chart answers full-width or two-up cards of matching shape (round-1 M7).
  - Or, the minimum: two independent column stacks (`columns-2` / a flex column per side) so a short card doesn't reserve a tall row.

### R4. Medium: re-import opens a form whose only way out is off-screen
- **What you see:**
  - "Import new version" opens the source form above the datasets and smooth-scrolls to it (page `scrollY` 107). That pushes the page header, and its new "Close" toggle, out of view.
  - The only button in view is "Change source". It does not cancel: it opens the whole catalog (`ConnectSource.tsx:353-356` → `DataView.tsx:98-101` sets `adding` to true).
  - Focus lands on "Change source", not on the first field. `ConnectSource.tsx:345` calls `querySelector("form input…, …, button")`, which returns the first match in **document order**, so the "input first" intent in that selector list never applies.
- **Screenshot:** `r2-d-reimport-desktop.png`.
- **Fix:**
  - Give the source form its own "Cancel" (secondary, beside the primary) whenever it was opened from a dataset. Keep "Change source" only when the person came from the catalog.
  - Focus the first field with `querySelector("form input:not([type=hidden]), form textarea") ?? querySelector("button")`.

### R5. Medium: at 1024–1180px the "Unit" column of the table you approve is off-screen
- **What you see:** at 1100px (small laptop), the two-column Data layout leaves a 516px card.
  - The definitions table keeps its `sm:min-w-[560px]` and scrolls sideways (464 of 560px visible).
  - The Unit column is hidden behind a faint white fade that smears over the grey header.
  - Stacking doesn't apply, because it keys off the viewport (<640px), not the card.
- **Screenshot:** `r2-d-1100-defs.png`.
- **Cause:** `DefinitionsTab.tsx:232` (`minWidth="sm:min-w-[560px]"`); `globals.css:163` (`@media (max-width: 639.98px)`).
- **Fix:**
  - Drop the min-width on this three-column table; it fits at 460px.
  - Or make `table-stack` a container query (`@container (max-width: 560px)` on the DataTable wrapper), so the card's width decides. That also fixes the Columns tab at that width.

### R6. Medium: metric sentences name their rows, but values aren't marked as values
These were read as a non-technical person would. The sentences were run through the shipped `describeMetric` (`dm-test.js` in my scratch folder).

| Formula | Sentence today | Problem |
|---|---|---|
| `COUNT(*) WHERE country = 'IN'` | "Counts the rows in customers, where country is IN" | The value reads as the word "in" |
| `… WHERE plan = 'pro'` | "…, where plan is pro" | "pro" reads as an adjective |
| `… WHERE status = ''` | "…, where status is " | The sentence dangles |
| `… WHERE order_date >= '2026-10-01'` | "…, where order_date is at least 2026-10-01" | A date compared as a number |
| `… WHERE status = 'paid' and currency = 'INR'` (lower-case `and`), `<>`, `OR` | "…, for matching rows only" | No hint where the formula is |

The test now **asserts** the round-1 H2 sentence for a compound formula: `describeMetric.test.ts:47` expects "Adds up amount in orders, for matching rows only" for `SUM(amount) WHERE status = 'paid' - SUM(refunds.amount)`. The backend doesn't emit that shape today, so the risk is low. But that output is exactly the misleading sentence round 1 flagged; it should say "A custom calculation on orders".

- **Screenshot:** `round2/shots/data-tab-what-ask-can-count-desktop.png` ("Adds up amount_inr in payouts, where status is confirmed" reads well; the cases above are where it doesn't).
- **Cause:** `features/data/describeMetric.ts:24`, `:52-53`, `literal()` at `:57-62`.
- **Fix:**
  - Put values in quotes or render them as small chips: where status is “paid”.
  - Dates: "on or after 1 Oct 2026".
  - Empty string: "is empty".
  - Make the AND split case-insensitive.
  - Return "A custom calculation…" when anything but conditions follows `WHERE`.
  - For any fallback row, show the formula inline in that row instead of relying on "Show formulas".

### R7. Low: touch screens: the 44px title link drops the title about 10px below its status badge
- **What you see:** on phone and tablet the card title sits visibly lower than the "Newer data" / "Updating" / "Re-run failed" pill beside it. The card also gains about 12px of top air.
- **Measured:** title text centre 298 vs badge centre 289 (phone); 233 vs 224 (tablet).
- **Screenshots:** `r2-tablet-card1.png`; `round2/shots/dashboard-phone.png`, `dashboard-tablet.png`.
- **Cause:** `DashboardView.tsx:517` grows the link to `min-h-11 inline-flex items-center`, while the row is `items-start` (`:486`).
- **Fix:** use the shared `touchAreaCls` (an invisible hit area, `ui.tsx`) on the link instead of growing its box, or switch the row to `items-center` on coarse pointers.

### R8. Low: the dataset status chips wrap in the narrower list column
- **What you see:** with 6 or more datasets, the chips read "All 8 · Needs approval 4" on one line and "Approved 4" alone on the next.
- **Screenshot:** `r2-d-many-desktop.png`.
- **Cause:** the column went from 320 to 280px (`DataView.tsx:128`); the chips are at `DatasetList.tsx:71-80`.
- **Fix:** shorter labels ("All · To approve · Approved"), the `fill` variant of `FilterChips`, or a select.

### R9. Low: on a pending dataset, the header holds only the delete icon
- **What you see:** with the status pill gone and no "Ask about this data", the destructive action is the only header action.
  - On a phone it wraps onto its own 44px row under the title (`r2-p-defs-phone.png`).
  - On desktop the slot looks empty (`round2/shots/data-pending-desktop.png`).
- **Cause:** `DatasetPanel.tsx:182-207`.
- **Fix:** round-1 M3's proposal. Put the next step in that slot: "Approve definitions" on the definitions tab, "Check the list" elsewhere. Then the slot always holds the next step, and the trash never stands alone.

### R10. Low: the header toggle's label change shifts it, and reads oddly to screen readers
- **Shift:** "Add data" (84px) becomes "Close" (62px). The right-aligned button's left edge jumps 22px under the pointer.
- **Screen readers:** the button announces as "Close, expanded" (`aria-expanded` is true while its name says Close), and there is no `aria-controls`.
- **Cause:** `DataView.tsx:81-92`.
- **Fix:** give the button a min-width. Keep the name stable ("Add data", with `aria-expanded` and a chevron), or drop `aria-expanded` when the label is "Close". Add `aria-controls` pointing at the sources section.

### R11. Low: preview copy and Tab order
- **Copy:** "First 3 of 3 rows · select any cell to see its full value; the arrow keys move between cells" (`PreviewTab.tsx:143-144`).
  - "First 3 of 3" should read "All 3 rows".
  - The arrow-key hint shows on phones, where it doesn't apply, and makes the line wrap to two lines.
  - Show the hint only for fine pointers, or move it to `aria-describedby` on the grid.
- **Tab order:** the tab panel itself is a Tab stop (`DatasetPanel.tsx:313`, `tabIndex={0}`) even though it always contains controls. It is stop 15 of 17 before the first cell.
- **Semantics:** the grid has no `role="grid"`, so assistive tech isn't told about the arrow-key model. This is optional, since browse-mode table reading works.

### R12. Low: the Versions table on phones isn't stacked
- **What you see:** under Details on a phone, Status and Open are off-screen (314 of 618px). "fees, orders…" is cut in mono. It sits right next to stacked tables on the same page.
- **Screenshot:** `round2/extra-03/r2-p-details-phone.png`.
- **Fix:** add `stack` with `data-label`s in `VersionsTab.tsx`.

### R13. Low: chart ticks are even now, but their values are awkward
- **What you see:** "₹0 ₹750 ₹1.5K ₹2.25K ₹3K", five labels 27px apart in a 144px plot.
- **Cause:** `components/ChartPlot.tsx:35-44` (default `tickCount` 5, plus `interval={0}`).
- **Fix:** for `small` charts, use `tickCount={4}` with rounded steps (₹0 ₹1K ₹2K ₹3K), or compute nice ticks.

### R14. Low: dark logo tiles: the checkerboard is fixed, a few marks are now faint
- **What you see:** white tiles now take the panel colour, so the checkerboard is gone.
  - The MySQL wordmark is #4479A1 on #262522 (3.3:1) and about 6px tall: unreadable.
  - The PostgreSQL elephant is a 3.2:1 hairline.
- **Screenshots:** `r2-d-catalog-dark.png`, `r2-crop-dark-logos.png`.
- **Cause:** `components/ConnectorLogo.tsx` `LogoTile`, brightness rule.
- **Fix:** for marks under about 4.5:1 on the dark tile, lift the mark to its brand's light variant, or keep a white tile but inset it in a 1px `border` ring so it doesn't glare.

---

## Verification of round-1 findings

| # | Round-1 finding | Status | Evidence |
|---|---|---|---|
| H1 | Focus rectangle on the dataset title after a deep link or reload | **Fixed** | After `/data?dataset=snap_sample`, `activeElement` is the H3, `:focus-visible` is true, and the outline is `none`. The `data-route-focus` attribute is at `DatasetPanel.tsx:176`. The programmatic focus is kept, which helps screen readers. No rectangle in any round-2 shot. |
| H2 | "What it counts" hides filters and the compound part | **Fixed** (residual R6) | Sentences now say "…, where status is paid / confirmed" (`round2/shots/data-tab-what-ask-can-count-desktop.png`, `data-pending-desktop.png`). There are new tests for IN, IS NULL, quotes and compound AND (`describeMetric.test.ts:14-43`). The backend no longer produces compound formulas, but the fallback still says the round-1 sentence (R6). |
| H3 | Uneven chart axis ticks | **Fixed** | Measured y labels: ₹0/750/1.5K/2.25K/3K at y 483/455/428/400/373 and ₹0/10/20/30/40 at 944/916/889/861/834, so 27–28px steps on desktop, phone and tablet. Cause: `interval={0}` at `ChartPlot.tsx:42`. Tick values could be rounder (R13). |
| H4 | Stretched cards with empty holes | **Partly fixed** (now Medium, R3) | The empty band inside the card is gone, but a 222px (1440), 226px (1280) or 330px (alert open) gap of canvas now sits between cards. |
| H5 | Phone: table cut off sideways, tabs hidden | **Partly fixed** (now Medium) | **Definitions and Columns:** stacked; measured 314/314px, no sideways scroll (`r2-p-defs-phone.png`, `r2-p-columns-phone.png`). **Preview:** still 541px in a 314px box with **no edge fade** (0 fade elements; the `scrollY` branch at `DataTable.tsx:91-100` still bypasses `HScroll`). Only a clipped header hints at more columns (`round2/shots/data-phone.png`). Per design.md the preview stays a scrolling grid, but it still needs the cue. **Tabs:** at 390px "Columns" is cut and "Notes" and "Details" are hidden, with the same faint right fade. Labels unchanged. |
| M1 | Cards three deep, wasted list column, cramped phone tables | **Fixed** (phone note) | No outer card (`DataView.tsx:112`). The list is plain nav rows with `navActiveCls` and a semibold active label (`DatasetList.tsx:96-100`). One detail card. The 346px empty boxed area and the full-height divider are gone. **Phone note:** 16px page padding plus 20px card padding still leave 314px for tables. **Not done:** the list is not a sticky rail; on long tabs (Details) it scrolls away. |
| M2 | Status pills truncate names | **Fixed** (residual Low) | Names wrap to 2 lines with `line-clamp-2` and a `title`. In my 8-dataset run only the 80-character name is clamped, and all others are whole (`r2-d-many-desktop.png`). Status is a dot and a word, shown only for exceptions. **Residual:** the meta line still truncates in 4 of 8 rows ("1,843 rows …", "Nov 25, …"). |
| M3 | "Needs approval" said 4×, heavy amber banner, Approve above the list | **Partly fixed** (now Low, R9) | Now said twice at most: the list, plus either the tab intro or the quiet neutral `info` notice, which is hidden on the definitions tab (`DatasetPanel.tsx:260-272`; dark: `r2-d-pending-preview-dark.png`, the brown slab is gone). **Not done:** "Approve definitions" is still **above** the list (`DefinitionsTab.tsx:158-168`) with no "Looks right? Approve these 3" after it, and the header slot is empty on pending datasets (R9). |
| M4 | Headline figure unlabelled, guessed, repeated | **Partly fixed** (Medium) | The answer's first sentence now sits under the figure (`DashboardView.tsx:543-548`), so "₹3,000" on Refunds by customer is explained by "C003 refunded the most: ₹3,000." **Still:** every card says its number twice in about 40px ("₹2,600 / Confirmed payouts total ₹2,600."). The figure is still regex-picked (`lib/text.ts` `headlineFigure`), while alerts compare `pin.headline_value` (`:668`, `:685`), so the number shown and the number checked can differ. **Fix:** show `headline_value` with a short caption, or set the sentence's bold figure at figure size in place; use one value for display and alert. |
| M5 | Too many solid buttons; batch Re-run inverted | **Not fixed** | With 4 stale pins: **5 solid buttons** (measured: "Ask a question" plus 4× "Re-run on new data"). "Re-run all" is still secondary (`DashboardView.tsx:361`, `:616`; `r2-dash-stale-desktop.png`). |
| M6 | Triggered alert too quiet, threshold without currency | **Not fixed** | "Alert: above 2,000" next to "₹2,600"; "Alert when below 2,500" (`DashboardView.tsx:567-572`, `formatNumber` at `:37`). The alert form's Value field has no currency either (`r2-dash-alert-desktop.png`). |
| M7 | Doesn't read as a dashboard | **Not fixed** | The same card anatomy and 2-column layout; four answers per screen; no KPI strip (`round2/shots/dashboard-desktop.png`). |
| M8 | Touch targets below 44px | **Fixed** | With `(pointer: coarse)`: **0** controls under 44px across Your data, What Ask can count, Columns, Notes, Details, the catalog, the upload form, the dashboard, its folded filters and its menu (menu items 44px; "Auto re-run" 66px). Preview cells: the button fills the cell, 121×40 in a 121×41 cell on desktop and 82×44 on a phone (`PreviewTab.tsx:72-83`). The shared tokens (`coarseTallCls`, `coarseSquareCls`, `iconBtnDangerCls` in `ui.tsx`) make this systematic. |
| M9 | Unlabelled table picker, left-aligned numbers, no overflow cue | **Not fixed** | The picker still has no visible label. It is now 32px instead of 28px; row counts appear only inside the open menu. `amount_inr` is still left-aligned in the preview (25/35/40; `round2/shots/data-sample-desktop.png`). There is no fade on the preview (see H5). |
| M10 | Columns tab jargon, Type wraps, header fade | **Not fixed** | Headers are still Nulls / Distinct / Duplicates / Min / Max (`ProfileTab.tsx:63-68`); Min and Max still show on text columns. The fade still smears white over the grey header when the table scrolls (visible on the definitions table at 1100px, `r2-d-1100-defs.png`). The wrap is less visible only because the panel got wider. |
| M11 | Add-source forms: full width, jargon, extra step | **Not fixed** | Inputs still run 1110px wide. "Each upload becomes an isolated, read-only snapshot" (`lib/connectors.ts:302`). The "No credentials" pill, the 4 steps for one CSV, and "Read file" are unchanged. Mono "orders" with "Becomes the table name." (`FileSource.tsx:111`). The drop zone still says only "One file per import" (`:206`). The dead gap under the steps is unchanged (`round2/shots/data-upload-desktop.png`). |
| M12 | Page action placement; Add data moves content | **Fixed** (caveats R4, R10) | "Add data" is in the `PageHeader` action slot and toggles to "Close" (`DataView.tsx:81-92`). The catalog opens right under the header. Focus behaves: after a click, focus stays on the toggle; the next Tab goes straight to "Upload a file"; Enter on "Close" keeps focus on the same button, now labelled "Add data". On a phone the button is left-aligned with the text, so the indent problem is gone (`r2-crop-add-phone.png`). |
| M13 | Three names for the assistant; snake_case; Unit column | **Not fixed** | "Stitch suggests…" (`DefinitionsTab.tsx:122`), "Tell the assistant…" (`NotesTab.tsx:72`), "Ask can count". Raw `amount_usd` / `customer_id` in sentences. The column is still headed "Unit" over "USD / customers / cancellations". |
| M14 | Dashboard empty state is a grey slab | **Not fixed** | Identical (`round2/shots/dashboard-empty-desktop.png`). |
| L1 | Heading size off-scale | **Fixed** | `text-lg` (17px token) at `DatasetPanel.tsx:176`. |
| L2 | Header actions jump with long names | **Not fixed** | With the 80-character name the actions drop under the title (h3 690px wide; trash at y 240 vs title y 185; `r2-d-many-desktop.png`). |
| L3 | Catalog order, logos, dark checkerboard, phone placeholder | **Partly fixed** | Dark checkerboard fixed (`r2-d-catalog-dark.png`). **Not done:** order (Airtable still between Azure Blob and PostgreSQL) and grouping; MySQL legibility (R14). The phone placeholder needs 292px and has 154px, so it is still cut. The phone catalog is still a single long column (2,619px page). |
| L4 | Details tab facts | **Not fixed** | "Point In Time", "Delimiter ,", "Took 0.0 s", plain bullet warning, "Open" header over "Viewing" (`round2/shots/data-tab-details-desktop.png`). |
| L5 | Filter bar too heavy for 4 pins | **Not fixed** | Still shown at 4 pins with "4 · 4 · 4" counts. At 1280 the selects wrap to a second, left-aligned line (`r2-crop-dash-laptop.png`). |
| L6 | Chart frame inside card; ISO dates | **Not fixed** | `AnswerCharts.tsx:58` frame in `small` mode; x labels "2026-10-01". |
| L7 | Failed card says it twice, no next step | **Not fixed** | Red "Re-run failed" pill plus red sentence, no reason (`DashboardView.tsx:527-530`, `:550`). |
| L8 | "Newer data: v2" jargon | **Not fixed** | `DashboardView.tsx:536-538`. |
| L9 | Cell dialog title and "Row N" | **Not fixed** | 13px mono "fee_id", "Row 1 · fees" (`round2/shots/data-cell-modal-desktop.png`). |
| L10 | Nested scroll list on phone | **Not fixed** | The list scrolls inside a 320px box, 592px of content, and cuts a row (`r2-crop-many-phone.png`; `DatasetList.tsx:86`). |

---

## Keyboard check of the preview grid (verified, works)

Path from page load, with no mouse:
1. Tab from the skip link goes through: nav (6), theme, Collapse, **Add data**, the two dataset rows, Ask about this data, Delete, the **Your data** tab, the tab panel, the table picker, and then the **first cell** (stop 17).
2. Only **1 of 18** cells has `tabindex=0`.

Arrow keys, measured with the focused cell after each key:

| Key | Focused cell |
|---|---|
| → | 0:1 |
| → | 0:2 |
| ↓ | 1:2 |
| End | 1:5 |
| ↓ | 2:5 |
| Ctrl+Home | 0:0 |
| PageDown | 2:0 (clamped) |
| Ctrl+End | 2:5 |

- **Enter** opens the cell dialog. **Escape** closes it and returns focus to the same cell.
- **Tab** leaves the grid. **Shift+Tab** comes back to the last cell used (0:1), not the first.
- Switching the table to "orders" resets the Tab stop to 0:0.
- On a phone, → on an off-screen cell scrolls the region (scrollLeft 0 → 227).
- **Focus ring:** a 2px inset ring inside the cell, fully visible at the table edges (`r2-crop-grid-focus.png`).

The only gaps are in R11.

---

## What's genuinely good now (keep it)

1. **The flattened Data page** (`round2/shots/data-sample-desktop.png`, `-dark`).
   - One card for the open dataset; the datasets list is quiet nav rows with a heavier active label.
   - The page header carries the page action, as on Dashboard.
   - The dark version is especially calm: the brown approval slab is gone.
2. **Names and status in the list.** Wrapping names with a `title`, and status as an amber dot and word only when something needs attention. With 8 datasets every name is readable, where round 1 truncated 5 of 8.
3. **Approval said once, quietly.** The `info` notice with one "Check the list" action shows only off the definitions tab. The definitions tab opens by default for pending data.
4. **Metric sentences that name their rows.** "Adds up amount_inr in payouts, where status is confirmed"; "Counts the rows in orders where order_id is filled in and status is paid". Quoted values containing AND and commas stay whole. The tests cover the shapes.
5. **A real one-stop data grid** with the full key set and correct focus return (section above). The cell is the button, so a tap anywhere in the cell works.
6. **Phone tables that read top to bottom.** The stacked definitions block (name; "What it counts" label and sentence; "Unit") is exactly how someone approves on a phone (`r2-p-defs-phone.png`). The Columns tab gets the same treatment.
7. **Systematic 44px touch sizing.** Built into the shared tokens rather than patched per call site; 0 misses measured.
8. **Header toggle focus handling** (M12 row): focus stays put, Tab enters the catalog next, and closing returns cleanly.
9. **Charts on cards** now have even ticks. The figure is never left alone without a sentence, and cards no longer stretch internally.
10. **Type tokens.** Dataset title `text-lg`, dashboard figure `figureCls`, page titles `pageTitleCls`: the sizes now come from one scale.

---

## Fix order I'd suggest

1. **R1 + R2:** the stacked edit mode on phones, a small, contained change in `DefinitionsTab.tsx`.
2. **R3 / M7:** the dashboard layout, with KPI tiles for headline-only answers and independent column stacks. Fix **M5** (one primary) and **M6** (currency on the threshold) in the same pass.
3. **H5 residue:** a fade or edge cue on the preview, and short tab labels or a section select on phones. Also **R5** (a container-query stack).
4. **R6:** quote values in metric sentences, and show the formula inline on fallback.
5. **R4:** a Cancel on re-import, plus the focus selector fix.
6. The copy batch left from round 1 (M10, M11, M13, L4, L8, L9).
