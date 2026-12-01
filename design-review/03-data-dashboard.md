# Design review 03: Data and Dashboard

Reviewer scope: `/data` (features/data/*, components/SampleDataButton.tsx, ConnectorLogo.tsx, lib/connectors.ts) and `/dashboard` (features/dashboard/DashboardView.tsx). I compared them against docs/design.md (Data, Dashboard, Control sizing, Buttons) and against the Usage and Settings pages for consistency.

Evidence:
- Every screenshot in my scope under `design-review/shots/` (desktop, laptop, tablet, phone, dark).
- 33 extra captures in **`design-review/extra-03/`**. File names start with `x-`. They cover long dataset names, 8 datasets, the phone tabs, the Add data flow on phone, the batch re-run, the alert form, laptop width and dark states.
- DOM measurements from a Playwright script: touch-target sizes, chart tick labels, gaps in the cards, and whether elements match `:focus-visible`.

Measurements are in CSS px. "file:line" means the source file in `frontend/src`.

Mock-data artefacts I deliberately ignored:
- "First 7 of 4 rows": the mock preview returns the orders rows for every table.
- "Newer data: v2" on a card whose footer also says v2.
- INR/INR in the edit mode's unit and currency fields.

---

## Verdict in one paragraph

These two pages do a lot well. The words are plain, the button vocabulary is disciplined, two-step destructive actions are handled with care, dark mode works properly, and the Add data catalog is well built.

Five problems make them look broken or misleading:
1. A blue focus rectangle appears around the dataset title on every reload or deep link.
2. The plain-language metric sentence leaves parts out of a metric, and approving metrics is the page's main job.
3. The dashboard charts have unevenly spaced axis ticks.
4. Equal-height card rows leave large empty holes on the dashboard.
5. On a phone, the table you approve is cut off sideways.

Beyond those, the Data page has a layout problem: cards nested three deep, a 320px list column that truncates names and leaves 346px empty, and the "needs approval" message said four times. The Dashboard reads more like a pinboard of answer cards than a dashboard.

---

## High severity

### H1. A blue focus rectangle around the dataset title on reloads and deep links
- **What you see:** a 2px blue rectangle tightly around "Payments sample" or "Subscriptions (Google Sheet)". It looks like a debug outline.
- **Screenshots:** `data-sample-desktop`, `data-sample-desktop-dark`, `data-pending-desktop`, `data-phone`, `data-tablet`; `extra-03/x-data-longname-desktop`, `x-data-pending-dark`, `x-data-sample-laptop`.
- **Not shown when** you click a dataset in the list (`extra-03/x-data-noparam-click-desktop`).
- **Measured:** after opening `/data?dataset=snap_sample`, `document.activeElement` is the `H3`, and it matches `:focus-visible` with the outline `solid rgb(37,125,224)`.
- **Cause:**
  - `features/data/DatasetPanel.tsx:111-116` focuses the heading whenever `reveal` is set, which happens for any `?dataset=` URL (`DataView.tsx:28-34`).
  - The heading's `outline-none` (`DatasetPanel.tsx:176`) loses to `app/globals.css:162` `:focus-visible { outline: … }`: same specificity, and the global rule comes later.
  - `DataView.tsx:51` writes `?dataset=` into the address on every selection, so **any reload of the Data page** shows the rectangle.
- **Fix:** the app already has the right convention. Add `data-route-focus=""` to that `<h3>` (`globals.css:168` turns the ring off for route-focus targets). Or use `focus-visible:outline-none`. Keep the programmatic focus; it helps screen readers.

### H2. The "What it counts" sentence leaves out part of compound metrics and hides every filter
- **What you see:**
  - "Net sales" reads "Adds up orders.amount_inr in orders, for matching rows only".
  - Its formula, shown under Show formulas, is `SUM(orders.amount_inr) WHERE status = 'paid' - SUM(refunds.amount_inr)`. The subtraction of refunds is gone from the sentence.
  - Every filtered metric ends in "for matching rows only" and never says which rows.
- **Screenshots:** `data-tab-what-ask-can-count-desktop`; `extra-03/x-data-formulas-desktop` shows the sentence and the formula side by side.
- **Cause:** `features/data/describeMetric.ts:7` splits on `WHERE` and parses only the part before it. Everything after `WHERE`, including `- SUM(refunds…)`, is treated as "a filter" (`:22`). I reproduced it: `describeMetric("SUM(orders.amount_inr) WHERE status = 'paid' - SUM(refunds.amount_inr)", "orders")` returns the simple-sum sentence.
- **Why High:** this tab exists so that someone who doesn't read formulas can check and **approve** what Ask counts (design.md, Data). A sentence that leaves something out is worse than showing the formula. People will approve "Net sales" believing it is a plain sum of paid orders.
- **Fix:**
  - (a) Put the condition into words: "Adds up amount_usd in invoices **where status is paid**".
  - (b) If anything other than a simple condition follows the WHERE (an arithmetic operator, another aggregate), fall back to "A custom calculation…" and show the formula inline for that row.
  - (c) Add these cases to `describeMetric.test.ts`.

### H3. Dashboard chart axes have unevenly spaced ticks
- **What you see:** the bar chart's y-axis reads ₹0, ₹750, ₹1.5K, ₹3K, and the line chart's reads ₹0, ₹10, ₹20, ₹40.
  - The 2.25K and 30 ticks and their gridlines are missing. Measured tick labels: `[["₹0","₹750","₹1.5K","₹3K"],["₹0","₹10","₹20","₹40"]]`.
  - The axis looks like a broken or log scale. In a product whose promise is "Check every number", that is damaging.
- **Screenshots:** `dashboard-desktop`, `dashboard-desktop-dark`, `dashboard-phone`, `dashboard-tablet`.
- **Comparison:** the Usage chart on the same app gets even ticks: 0, 50K, 100K, 150K, 200K (`usage-desktop`).
- **Cause:** `components/ChartPlot.tsx:38-46` sets no `interval` or `tickCount` on `<YAxis>`. In the small 144px plot (`AnswerCharts.tsx:74`, `h-36`), Recharts' default `preserveEnd` drops a tick, and its gridline goes with it.
- **Fix:** for small charts, `tickCount={3}` plus `interval={0}` (0, middle, max), or compute nice ticks and pass `ticks`. This component is shared with Ask, so fix it once.

### H4. Equal-height rows leave large empty holes in dashboard cards
- **What you see:**
  - "Confirmed payouts" has no chart but is stretched to match its neighbour, leaving a **222px empty band** between its badges and the footer.
  - "Refunds by customer" has **147px** of empty space (measured).
  - Opening the alert form on "Net sales" stretches the neighbour further, to about 330px (`extra-03/x-dash-alert-desktop`).
- **Screenshots:** `dashboard-desktop`, `-dark`; `extra-03/x-dash-laptop`, `x-dash-stale-desktop`.
- **Cause:** `DashboardView.tsx:432` uses `grid xl:grid-cols-2`; grid items stretch, and the footer is pushed down with `mt-auto` (`:574`).
- **Fix:** see M7. Give answers without a chart a compact **KPI tile** layout, and let chart cards take the wide slots, so the two shapes never share a row. Quick fix: `items-start` on the grid, with the footer kept directly under the content.

### H5. On a phone, the table you approve is cut off, and 3 of 5 tabs are hidden
- **"What Ask can count":** the `DataTable` default `min-w-[560px]` (`DataTable.tsx:26`) forces sideways scrolling in a 318px column. Sentences are cut mid-word: "Adds up amount_usd in inv…" (`extra-03/x-data-phone-tabs-count`, `x-data-many-phone`). The person approving on a phone cannot read what they approve without swiping each row.
- **Preview ("Your data"):** 839px of table in a 314px box. The `scrollY` branch (`DataTable.tsx:82-90`) bypasses `HScroll`, so there is no edge fade and no visible scrollbar. The only hint is a clipped "amou" header (`data-phone`).
- **Tabs:** measured hidden tabs at 390px: **Columns, Notes, Details**. There is no "more" cue, and the right fade is barely visible on white (`data-phone`, `x-data-phone-tabs-details` shows the strip scrolled).
- **Fix:**
  - Below 640px, render metrics as stacked rows: name and unit on line one, the sentence on line two.
  - Route the `scrollY` table through `HScroll` (or add the same fades).
  - On phones, shorten the tab labels ("Data", "Counts", "Columns", "Notes", "Details") or use a select for the section.

---

## Medium severity

### M1. The Data page layout: cards three deep, a wasted list column, cramped phone tables
- **Structure:** a page card (`DataView.tsx:101`) wraps a master/detail grid. The list rows are bordered boxes inside it. The detail adds a full-width amber banner and a bordered table. Edit mode adds a grey "Add a metric" panel with its own inputs (`extra-03/x-data-edit-defs-desktop`). That is card-in-card-in-card.
- **Desktop:** the list column is 320px with two items, leaving **346px empty under the list** (measured) beside a divider that runs the panel's full height (`data-landing-desktop`, `data-sample-desktop`).
- **Phone:** 16px page padding plus 20px card padding leaves 318px for tables (`data-phone`).
- **Fix:**
  - Drop the outer card.
  - Make the list a sticky left rail of plain navigation rows (`navActiveCls` plus a heavier label, as design.md describes for selected rows) with no borders.
  - Let the detail be a single card, or plain page content.
  - Move "Add data" to the page header (see M12).
  - On phone, let tables run edge to edge inside the page padding.

### M2. Status pills truncate the dataset names
- **Desktop:** a ~120px "Needs approval" pill shares a 320px row with the name. The name gets 124px of its 195px (measured): "Subscriptions (G…". With 8 datasets, **5 of 8 names are truncated** (`extra-03/x-data-longname-desktop`). The meta line is truncated too ("… 41 mi…").
- **Phone:** "Subscriptions (…" (`data-phone`).
- **Source:** `DatasetList.tsx:106-118`.
- **Fix:**
  - Let the name use the full width and wrap to two lines (`line-clamp-2`), and add a `title`.
  - Move status to the meta line as a dot and a word.
  - Show only the exception ("Needs approval"); approved is the normal state, and a green pill on every row is noise.

### M3. "Needs approval" is said four times, the amber banner is the heaviest element, and Approve comes before the list
- **For a pending dataset you see:**
  - the list pill;
  - the header pill next to the trash icon;
  - a full-width amber banner (`#F9DCA4`, 66px, `ui.tsx:209`);
  - the tab intro "Check the list, then approve it";
  - and then the button.
- **Screenshots:** `data-landing-desktop`, `data-pending-desktop`, `extra-03/x-data-pending-dark` (in dark the banner is a dark-brown slab).
- On the definitions tab the banner has no action (`DatasetPanel.tsx:266-280`). It only repeats the copy, and it outweighs the H1 and the primary button.
- "Approve definitions" sits **above** the list it approves.
- **Fix:**
  - Put "Approve definitions" in the header's action slot, where "Ask about this data" sits once approved (`DatasetPanel.tsx:183-196`). The slot then always holds "the next step".
  - Hide the banner on the definitions tab. On other tabs, use a quieter notice: a neutral panel with an amber dot, or a lighter warn tint.
  - Repeat the approval after the list: "Looks right? Approve these 3."

### M4. The headline figure has no label, is guessed from prose, and is repeated
- **"Refunds by customer"** shows **₹3,000** large. That is C003's refund, not a refunds total. It is picked by a regex as the first bold figure in the answer prose (`lib/text.ts:39`, `headlineFigure`).
- **"Confirmed payouts"** shows ₹2,600, and the next line says "Confirmed payouts total ₹2,600."
- **Screenshots:** `dashboard-desktop`, `dashboard-phone`.
- The API already sends `pin.headline_value`, but it is used only as the alert placeholder (`DashboardView.tsx:665`).
- **Fix:**
  - Render the headline from `headline_value` with a caption, using Usage's KPI pattern: a small label above the number (`usage-desktop`).
  - Drop the summary sentence when it only restates the number.
  - For "who / which" answers, lead with the chart or table, not a single figure.

### M5. Too many solid buttons, and the batch Re-run has inverted hierarchy
- Each card whose dataset has newer data gets a **solid** "Re-run on new data" (`DashboardView.tsx:613`).
- With 4 stale pins there are **five solid buttons** on screen: the header's "Ask a question" plus 4 card buttons. Meanwhile the batch "Re-run all" in the amber notice is only **secondary** (`:361`) (`extra-03/x-dash-stale-desktop`).
- design.md: "At most one [primary] per view or form."
- **Fix:**
  - While the batch notice is shown, make "Re-run all" primary and the card buttons secondary.
  - Otherwise keep the card buttons secondary and let the amber "Newer data" badge carry the signal.
  - Clarify scope with "Re-run these 4", since the batch call re-runs every pin.

### M6. A triggered alert is too quiet and drops the currency
- "Alert: above 2,000" is one red pill in a row of grey schedule pills. The ₹2,600 figure it refers to looks unchanged (`dashboard-desktop`, `dashboard-phone`).
- The threshold is formatted without the currency ("2,000" next to "₹2,600"): `formatNumber`, `DashboardView.tsx:37`, `:567`.
- **Fix:** mark it beside the headline, for example "₹2,600 · above your ₹2,000 alert" in the err colour. Format the threshold with the headline's currency.

### M7. The page doesn't read as a dashboard
- Four answers fill a 1440×900 screen: 2 columns of 574×482 cards.
- Each card stacks title → question (often a near-copy of the title) → figure → chart → sentence → pills → footer (`dashboard-desktop`).
- No headline strip, no consistent tile size, nothing scannable at a glance. The Usage page next door has a better KPI pattern (`usage-desktop`).
- **Fix:**
  - A compact KPI tile for headline-only pins: label, value, "updated 2 d ago", status. Put them 3–4 to a row.
  - Chart pins in wider cards.
  - Show the question only on hover, or when it adds information.

### M8. Touch targets below 44px on phones
- **Measured with `(pointer: coarse)` true:**
  - delete-dataset icon 32×32 (`DatasetPanel.tsx:203-213`);
  - delete-note icon 28×28 (`NotesTab.tsx:133`);
  - Re-run and More 32px tall (`DashboardView.tsx:611-629`);
  - "Ask about this data" 32px;
  - search 32px;
  - filter and category chips 28px (`components/ui.tsx:356`, no `coarseTallCls`).
- **Preview cells:** the clickable button inside each cell is only 20px tall in a 40px row, so tapping the cell padding does nothing (`PreviewTab.tsx:54`).
- design.md requires `coarseTallCls` / `touchAreaCls` (44px) on touch screens.
- **Fix:**
  - Apply `touchAreaCls` to the icon buttons and `coarseTallCls` to buttons and chips.
  - Make the cell button fill the cell (move `cellCls` padding onto the button).

### M9. Preview table: unlabelled table picker, left-aligned numbers, no overflow cue
- **Table picker:** a 384px select showing just "fees", with no visible label (`DatasetPanel.tsx:326-336`, `ariaLabel` only). A newcomer can't tell what it switches.
- **Numbers:** `amount_inr` is left-aligned in the preview (`data-sample-desktop`), while the Columns and Versions tabs right-align numbers. The column types are already in `table_details`.
- **Overflow:** headers are mono and cells are sans. The long `source_key` value is clipped flush at the right border with no fade (`data-sample-desktop`, `x-data-sample-laptop`).
- **Fix:**
  - For ≤5 tables, use a visible "Table" label or segmented tabs with row counts.
  - Right-align and use tabular figures for decimal and integer columns.
  - Add the HScroll fades (see H5).

### M10. The Columns tab uses analyst jargon and wraps the Type column badly
- **Headers:** "Nulls / Distinct / Duplicates / Min / Max" (`ProfileTab.tsx:61-68`) are for analysts. design.md says the page is "written for someone who has never heard of a snapshot".
- **Type column:** "string · leading zeros kept" wraps over three lines in mono 12px and triples a row's height (`data-tab-columns-desktop`, `ProfileTab.tsx:74`).
- **Text columns:** Min and Max on text ("failed" / "pending") mean nothing to these readers.
- **Fade:** the right-edge HScroll fade is `from-surface` (`HScroll.tsx:8`), so it smears white over the grey header row.
- **Fix:**
  - Rename: "Empty", "Different values", "Repeated", "Smallest / earliest", "Largest / latest".
  - Put the type on one line, with the note on a second line in secondary text.
  - Hide min and max for text columns.
  - Fade only the body, or match the header's colour.

### M11. Add-source forms: full width, technical words, a step a CSV never needs
- **Screenshots:** `data-upload-desktop`, `data-gsheets-desktop`, `extra-03/x-data-phone-upload`.
- **Width:** inputs run the full 1110px; Settings caps fields at about 460px.
- **Dataset name field:** mono font with "Becomes the table name." (`FileSource.tsx:265`).
- **Copy:** "Each upload becomes an isolated, read-only snapshot" (`lib/connectors.ts:302`).
- **Pills:** "No credentials" and "Shared link, no key" are shown as pills (design.md: pills mean status) (`ConnectSource.tsx:214-216`).
- **Steps:** a single CSV still shows a "Choose tables" step.
- **Dead gap:** an empty 18px status line (`StepProgress.tsx:44`) plus spacing leaves about 70px between the steps and the form.
- **Drop zone:** no icon, no file types, no visible button. It says only "One file per import" (`FileSource.tsx:194-205`).
- **Button:** "Read file" is an unusual verb.
- **Fix:**
  - Cap the form at about 560–640px.
  - Use the sans font for names, with the help text "You'll see this name in Ask".
  - Copy: "Each upload is saved as its own read-only copy".
  - Hide the access pill for files.
  - For single-table files, steps: "Choose a file → Check → Approve".
  - Drop zone: an upload icon, "CSV, Excel, JSON… up to N MB", and a secondary "Choose file" button.
  - Button label: "Continue".

### M12. Page actions are placed differently on each page, and Add data moves content around
- **Dashboard** puts its main action in the page header (`DashboardView.tsx:304-311`).
- **Data** puts "Add data" as a secondary button inside the Datasets card (`DataView.tsx:111-115`). Clicking it **removes the button** and opens a new card **above**, pushing the datasets about 270px down (`extra-03/x-data-add-with-data-desktop`).
- **Phone:** the "Close" ghost button wraps under the description, with its 12px internal padding showing as a misaligned indent (`extra-03/x-data-phone-add`).
- **Fix:**
  - Use the `PageHeader` `action` slot for "Add data", matching Dashboard.
  - Open the catalog in place under the header, or in a sheet or dialog, and let the same button toggle to "Close".

### M13. The panel uses three names for the assistant, and identifiers read as typos
- One panel says "Ask can count", "Ledgerline suggests…", and "Tell the assistant…" (`NotesTab.tsx:72`).
- The sentences embed raw snake_case ("amount_usd in invoices") in body text.
- The Unit column mixes currency codes and nouns ("USD", "customers", "cancellations").
- "What Ask can count" itself works as a label once you know "Ask" is the question page. The layout supports it: the sentence column is the widest.
- **Fix:**
  - Pick one actor name (Ask) and use it in all copy.
  - Render column and table names as small mono chips inside the sentence, so they read as names.
  - Head the column "Measured in".

### M14. The Dashboard empty state is a grey slab
- A 1160×200 grey `EmptyState` with a 14px sans title (`dashboard-empty-desktop`, `extra-03/x-dash-empty-phone`, `x-dash-empty-dark`).
- It doesn't show what a pinned card gives you: re-runs on new data, schedules, alerts.
- design.md assigns the serif to "primary empty-state … headings".
- **Fix:** a serif title, a ghost preview of a pinned card, and three one-line benefits, keeping the "Ask a question" primary.

---

## Low severity (polish)

- **L1. Detail heading size off the scale.** The heading is `text-[17px]` (`DatasetPanel.tsx:176`), off the type scale. Use `text-lg`.
- **L2. Header actions jump with long names.** Long names push the header actions from top-right to a new line (`extra-03/x-data-longname-desktop` vs `data-sample-desktop`). Give the title `flex-1 min-w-0`, clamp it to 2 lines, and keep the actions `shrink-0` at top-right.
- **L3. Connector catalog details.**
  - Order and grouping: under "All", 21 tiles come in mixed order (Airtable sits between Azure Blob and PostgreSQL), 10 are database variants, and there are no group headings (`data-moresources-desktop`).
  - Logos: the MySQL wordmark is illegible at 22px and the PostgreSQL elephant is a hairline.
  - Dark mode: white logo tiles make a checkerboard (`extra-03/x-data-catalog-dark`).
  - Phone: the placeholder is cut ("…Postgres or S"), and the phone catalog is a 2,600px single column (`extra-03/x-data-phone-more`).
  - Fix: group by category when "All" is selected, use compact list rows on phones, and shorten the placeholder to "Search sources".
- **L4. Details tab.**
  - "Consistency: Point In Time": `point_in_time` is missing from the map at `DiagnosticsTab.tsx:9-13`, so it is title-cased.
  - "Delimiter ," shows a lone comma; show "Comma (,)".
  - "Took 0.0 s".
  - Import warnings are plain bullets (`:100`), but a duplicate row matters; use a warn notice.
  - The table header "Open" sits over a column of buttons.
  - Screenshot: `data-tab-details-desktop`.
- **L5. Dashboard filter bar too heavy for 4 pins.** Search, 3 chips that all read "4", and 2 selects. At 1280 the selects wrap to a second line, left-aligned (`extra-03/x-dash-laptop`). Show filters from about 6 pins, hide counts when they're all equal, and right-align the selects.
- **L6. Chart frame and date labels.** In dashboard cards the chart has its own bordered frame (`AnswerCharts.tsx:58`), nesting a card in a card. X labels are ISO ("2026-10-01"), while Usage uses "Nov 25". Drop the frame in `small` mode and format dates.
- **L7. Failed card.** It says so twice (red pill plus red sentence) and gives no reason or next step (`dashboard-desktop`). Use one inline notice with "Try again" and "See what went wrong".
- **L8. Version jargon.** "Newer data: v2" is jargon. Use "Newer data available", with the version in a tooltip.
- **L9. Cell dialog.** The title is 13px mono, and "Row 7 · fees" is a preview index, not a record (`data-cell-modal-desktop`). Show the row's first-column value ("order 00107").
- **L10. Nested scroll on phone.** The dataset list on phone scrolls inside a 320px box and cuts a row in half with no fade (`extra-03/x-data-many-phone`).

---

## Consistency with the rest of the app

- **Page header:** consistent. Both pages use `PageHeader`: serif H1 at 32px weight 360, and grey 14px sub-copy, matching Usage and Settings.
- **Buttons and controls:** consistent. The `btn` / `btnSm` tokens are used everywhere.
  - Every control in the Dashboard filter row is 28px (measured: search, chips, selects).
  - Busy buttons keep their fill and show a spinner ("Re-run" on Fees by day), as design.md asks.
  - Delete flows are two-step with solid red plus Cancel (`extra-03/x-data-delete-desktop`, `x-dash-unpin-desktop`).
- **Radii:** consistent. Cards are 6px, controls 3px, pills full. Clickable tiles (connector tiles, dataset rows) use 3px, in line with "rectangle = action".
- **Borders vs shadows:** consistent; hairlines throughout, no card shadows.
- **Spacing:** the Data cards use `p-5 sm:p-6`, the Dashboard cards `p-5`, Usage and Settings `p-6`. Minor, but pick one.
- **Where they differ:**
  - Page action placement (M12).
  - Empty state typography (M14).
  - Pills used for non-status information: "No credentials", and the dashboard's schedule chips. The schedule chips are borderline; they describe a state.
  - Date formats in charts (L6).
  - The Data list's own bordered selected-row style versus the app's `navActiveCls` selected-row rule.

## Phone and tablet

- **Phone Data:** stacking is sensible (list, then detail). The problems are the overflow in H5, the cramped card-in-card padding in M1, the 32/28px targets in M8, and the nested-scroll list in L10.
- **Phone Dashboard:** stacks cleanly (`dashboard-phone`). Filters fold behind "Filters · n" (`extra-03/x-dash-phone-filters`), and "Ask a question" is hidden because the tab bar covers it. The footer always wraps the same way, so cards align. Good. Fix the button heights (M8).
- **Tablet (834):** both pages use a single column under a collapsed rail.
  - Data reads well: names are no longer truncated (`data-tablet`).
  - Dashboard cards at about 730px wide are tall; two columns would fit from `md` (`dashboard-tablet`).

## Dark mode

Parity is good (`data-sample-desktop-dark`, `dashboard-desktop-dark`, `extra-03/x-data-pending-dark`, `x-data-catalog-dark`, `x-dash-empty-dark`):
- Tokens invert cleanly.
- Status pills stay legible: amber `#FBB315` on `#442800`, red `#F7A7A7` on `#601314`.
- Primaries invert to near-white.
- Charts use the lifted `data-1` blue.

Weak spots:
- The amber approval banner becomes a heavy brown slab (M3).
- White brand-logo tiles checkerboard the catalog (L3).
- Cards (`#1F1E1C` on `#191816`) are barely separated from the page. That is acceptable under the hairline-only design, but it makes the nesting in M1 even less legible.

---

## What's genuinely great (keep it)

1. **Plain-language information architecture.**
   - Tabs: "Your data / What Ask can count / Columns / Notes / Details".
   - Metric sentences such as "Counts each different customer_id in customers", with formulas one click away behind "Show formulas" (`data-tab-what-ask-can-count-desktop`).
   - The Notes tab explains itself and shows a realistic example in its placeholder ("Revenue means paid orders only"), plus "2 of 20 notes used" (`data-tab-notes-desktop`).
2. **Smart default tab.** An approved dataset opens on "Your data"; a pending one opens where it gets approved (`DatasetPanel.tsx:42-44`).
3. **The Add data catalog** (`data-empty-desktop`, `data-moresources-desktop`):
   - The three main ways in come first, as the design intends.
   - "More sources (21)" is folded, with search, category chips with counts and one-line descriptions.
   - Real brand marks on self-contained tiles that work in both themes.
   - The phone empty state stacks cleanly (`data-empty-phone`).
4. **The header action slot.** An approved dataset gets exactly one solid button, "Ask about this data", which is the point of the page (`DatasetPanel.tsx:188-191`). Extend the same idea to the pending state (M3).
5. **The cell inspector** (`data-cell-modal-desktop`) pretty-prints JSON, copies the formatted value, and only says "copied" once the clipboard write succeeds (`PreviewTab.tsx:126-140`). Focus returns to the cell.
6. **Edit mode** warns "Editing creates a new draft" and explains the consequence before you save (`extra-03/x-data-edit-defs-desktop`).
7. **Dashboard card states:**
   - One status vocabulary: Updating (pulsing), Re-run failed, Dataset removed, Newer data.
   - Stale answers sort to the top (`DashboardView.tsx:192`).
   - A source line on every card ("Payments sample v2 · pinned 2 d ago").
   - Re-runs on new data are clearly distinguished from scheduled ones ("Re-runs daily · next in 8 h" vs "Re-runs on new data").
   - Inline rename, alert form with helper text, and inline unpin confirm, all without dialogs (`extra-03/x-dash-alert-desktop`, `x-dash-unpin-desktop`, `x-dash-menu-desktop`).
8. **Batch re-run.** It appears only when more than one pin is stale and states the consequence plainly ("They still show figures from an older dataset version.") (`extra-03/x-dash-stale-desktop`, `x-dash-stale-phone`). Only its button weight needs fixing (M5).
9. **Shared table component.** One `DataTable` for every table: panel header, 40px rows, hairlines, right-aligned numbers in Columns and Versions. That matches Usage.
