# What is still pending (after round 2, the button fix and Batch A)

This list is every open item from the six round-2 reports, minus what was fixed since. Each item names the report and finding ID, so details, screenshots and file references can be found in `01`–`06`. Severity is the reviewer's: **High** = looks broken or blocks a task, **Med** = clearly below a polished product, **Low** = polish.

I re-checked a sample in the current code before writing this, including: the two smooth scrolls that ignore reduced motion, "1 rows", the check icon on "0 of 1 checks passed", Pin on non-answers, 11px text, the faint text-field focus ring, the client-only 404, the Add model menu rows and the theme radios. All are still open.

---

## Already closed since the round-2 review

**Button and placeholder fix** (`895d5af`):
- Buttons, chips and filter selects have no outline. Placeholders have their own lighter colour, use the interface font, and are written as hints.
- This also covered part of Data M11 (the code-font "orders" placeholder) and part of Settings T9 (the number field's spin arrows).

**Batch A** (`4541d99`, all regressions from the earlier fixes):

| Item | Report |
|---|---|
| Stacked tables: invisible sort buttons, no sorting on phones, labels read twice | 05 N1, N7 · 06 N1 |
| Usage question links: third-line sliver on touch, uneven gaps | 04 N1 · 06 N8 (first half) |
| Phone edit mode: Remove over the currency field, cut units, unlabelled new metric, faded Restore, empty header | 03 R1, R2 · 05 N4 |
| Answer lead: whole paragraph, and lost after a heading; orphan word | 02 R1, R2, R8 (orphan only) |
| Cost tile "≥ < $0.01" and truncation; "Partly priced" on running questions | 04 N2, N4 (part) |
| Settings Save row jump | 04 N3 |
| Focus under the preview header and the phone tab bar | 05 N2, N3 |
| 24px step-editor chips; dashboard title offset | 04 N5 · 03 R7 |
| Landing: faded answer, working wraps at 1024, wide working on tablet, "Works with" cut at 728–758px, subtitle 17px | 01 R1–R4, N1 (mostly) · 05 N5 · 06 N3 (subtitle) |

Of the round-2 Highs, only one is still open: Ask's wide tables.

---

## 1. Ask (`/ask`)

| # | Sev | What is wrong | Report |
|---|---|---|---|
| A1 | **High** | Wide answer tables still look broken: a 9-column table wraps names onto 4 lines and splits dates at the hyphen. Two-column tables stretch to 760px, so label and amount sit about 600px apart | 02 #4, R8 |
| A2 | Med | Answer charts are unchanged: raw ISO dates ("2026-10-01") on the x-axis, ₹2.25K ticks, a missing day, a line drawn for 4 daily points, stacked "Show data"/"View source query" links, lowercase "fee date", "₹25.00" | 02 #9 |
| A3 | Med | The evidence sheet (the source panel behind each [1]) is unchanged from round 1 | 02 #11 |
| A4 | Med | An unrecognised failure ("this data can't answer that") is still a red card with **Retry question**, which can't help | 02 #2 |
| A5 | Med | Under a working or failed answer, the docked box is still the *new-question* box, so it starts an unrelated conversation. On phones that box is 228px tall with the dataset name cut off | 02 #3, #8 |
| A6 | Med | In short threads the docked box floats in the middle of the page (now on phones too), including the clarification reply | 02 R3 |
| A7 | Med | The clarification reply box doesn't grow as you type: a two-sentence reply is hidden in one line. It isn't focused when the question arrives | 02 R4 |
| A8 | Med | Composer controls: an upload icon on the dataset picker, "Prefer Balanced" with no explanation for touch users, "Enter to send" on touch tablets | 02 #12 |
| A9 | Med | An answer is still 6–7 stacked bands, with three routes to the same evidence | 02 #10 |
| A10 | Med | "Answered" and "Not enough data" outcomes have no badge; history dots don't follow the outcome | 02 #5 |
| A11 | Med | Prose lines run 87–91 characters (the 68ch cap measures wider than 68 real characters) | 02 #7 · 05 M5 |
| A12 | Med | Progress steps are named "Analyze / Reconcile / Review" | 02 #13 |
| A13 | Med | Limitations are a 12px uppercase box under the checks, easy to miss | 02 #14 |
| A14 | Med | In multi-question threads the History row is pushed off-screen; on phones it sits under the sticky header | 02 #15 |
| A15 | Low | "✓ 0 of 1 checks passed": a check icon for zero passes. **Pin to Dashboard** is offered for non-answers ("not enough data", small talk) | 02 R5 |
| A16 | Low | A setup failure has an amber card but a red "Failed" pill and a red history dot. A budget failure suggests Quick mode but only offers **Open Settings** | 02 R6 |
| A17 | Low | History rail: the filter chips overflow with two-digit counts, and the list stops at a fixed height, leaving 84px empty | 02 R7 |
| A18 | Low | History list: a green dot on every Done item, 68px rows, "Running 0", counts that ignore the search, "New question" on the start screen | 02 #17 |
| A19 | Low | "1 rows" (no singular); uncited sources mixed with numbered ones | 02 #18 |
| A20 | Low | Every turn's checks region has the same label, "Answer checks" (duplicate landmark) | 05 L1 |
| A21 | Low | Switching turns in the history smooth-scrolls even with reduced motion on | 05 L2 |

## 2. Dashboard

| # | Sev | What is wrong | Report |
|---|---|---|---|
| D1 | Med | Gaps between cards: a short card leaves 222px of bare canvas under it (330px with the alert form open), because a grid row is as tall as its tallest card | 03 R3 / H4 |
| D2 | Med | It still doesn't read as a dashboard: the same card anatomy, two columns, four answers per screen, no row of key figures | 03 M7 |
| D3 | Med | With stale pins there are 5 solid buttons on one screen, while "Re-run all" is a secondary button | 03 M5 |
| D4 | Med | Alerts have no currency ("Alert: above 2,000" next to "₹2,600"), the alert form's Value field has none either, and a triggered alert is too quiet | 03 M6 |
| D5 | Med | Each card says its number twice within about 40px | 03 M4 |
| D6 | Med | The empty state is a grey slab | 03 M14 |
| D7 | Low | The filter bar is heavy for 4 pins ("4 · 4 · 4"), and at 1280 the selects wrap to a second line | 03 L5 |
| D8 | Low | A chart frame inside the card; ISO dates on the axis; awkward tick values (₹750, ₹2.25K) | 03 L6, R13 |
| D9 | Low | A failed card says "failed" twice in red and gives no reason or next step | 03 L7 |
| D10 | Low | "Newer data: v2" is jargon | 03 L8 |
| D11 | Low | Under reduced motion, the running pin shows a frozen spinner | 05 L3 |

## 3. Data

| # | Sev | What is wrong | Report |
|---|---|---|---|
| T1 | Med | "Import new version" opens a form whose only way out is off-screen. Its "Change source" opens the whole catalogue, and focus lands there instead of the first field | 03 R4 |
| T2 | Med | At 1024–1180px the "What Ask can count" table scrolls sideways and hides the Unit column, because stacking keys off the screen width, not the card's | 03 R5 |
| T3 | Med | Metric sentences don't mark values as values: "where country is IN" reads as the word "in", "where status is " dangles for an empty value, dates are compared as numbers, a lower-case "and" or an OR falls back to "for matching rows only" | 03 R6 |
| T4 | Med | Preview on phones: no edge fade on the sideways-scrolling grid. The table picker has no visible label, and amounts are left-aligned | 03 H5, M9 |
| T5 | Med | Columns tab: Nulls / Distinct / Duplicates / Min / Max headers, Min and Max on text columns, a white fade over the grey header | 03 M10 |
| T6 | Med | Add-source forms: inputs 1,110px wide, "isolated, read-only snapshot" jargon, a "No credentials" pill, 4 steps for one CSV, "Read file" | 03 M11 |
| T7 | Med | Three names for the assistant ("Stitch suggests", "Tell the assistant", "Ask can count"); snake_case column names in sentences; "Unit" heading over "USD / customers" | 03 M13 |
| T8 | Low | The dataset filter chips wrap in the narrower list column | 03 R8 |
| T9 | Low | A pending dataset's header holds only the delete icon | 03 R9 |
| T10 | Low | "Add data" turns into "Close": the button jumps 22px, and is announced as "Close, expanded" | 03 R10 |
| T11 | Low | Preview copy: "First 3 of 3 rows", an arrow-key hint shown on phones, an extra Tab stop on the tab panel. Empty cells are announced as "null" | 03 R11 · 05 N8 |
| T12 | Low | The Versions table isn't stacked on phones (Status and Open are off-screen) | 03 R12 |
| T13 | Low | Long dataset names push the header actions under the title | 03 L2 |
| T14 | Low | Catalogue order (Airtable between Azure and PostgreSQL); the MySQL mark is unreadable; the phone search placeholder is cut | 03 L3, R14 |
| T15 | Low | Details tab: "Point In Time", "Delimiter ,", "Took 0.0 s", a plain bullet warning, "Open" heading over "Viewing" | 03 L4 |
| T16 | Low | The cell dialog's title is 13px mono "fee_id"; "Row 1 · fees" | 03 L9 |
| T17 | Low | On phones the dataset list scrolls inside a 320px box and cuts a row | 03 L10 |
| T18 | Low | Opening `/data?dataset=…` focuses the dataset title, so the first Tab skips the skip link and sidebar | 05 L4 |
| T19 | Low | "Import new version" smooth-scrolls even with reduced motion on | 05 L2 |
| T20 | Low | Notes and Details intros run 127–130 characters per line | 05 M5 |

## 4. Usage

| # | Sev | What is wrong | Report |
|---|---|---|---|
| U1 | Med | Between 640px and about 1,047px wide (iPad and 1024 laptops) the tables push the **Cost** column off-screen, on the page about cost | 04 U1 |
| U2 | Med | The chart's 24-hour ticks read "02:00 PM … 12:00 AM" with no date; the tooltip is Recharts' default ("Tokens : 0" in bar blue) | 04 U4 |
| U3 | Med | An empty time window shows three grey slabs, including "No questions match these filters" when no filter is set | 04 U5 |
| U4 | Low | "Updated 11:52:52 AM" shows seconds and has a pulsing dot | 04 U6 |
| U5 | Low | Copy: "Of finished runs", "30 in view", "From the price table" | 04 U7 |
| U6 | Low | The Tokens tile repeats itself ("639K / 639,000 total") | 04 U8 |
| U7 | Low | Below 1024px the Cost tile sits alone on its own row | 04 U9 |
| U8 | Low | The tool-calls card uses a third disclosure style | 04 U10 |
| U9 | Low | Raw snake_case tool names as a fallback; "Avg time" in ms while latency is in s | 04 U11 |
| U10 | Low | Row details: the status cell is 1px off, "31 unfinished" wraps, "Nov 23, 2026" shows the current year | 04 U12 |
| U11 | Low | The empty state is a grey slab inside a white card | 04 U13 |
| U12 | Low | Day buckets follow the browser's time zone, not the business time zone set in Settings | 04 U14 |
| U13 | Low | On phones each question is a six-field form block (about 205px each, a 3,635px page) | 04 N9 |
| U14 | Low | "Not fully priced" is still shown three ways: "≥ $x", "Unknown" and the tile's hint | 04 N4 (rest) |

## 5. Settings and the app shell

| # | Sev | What is wrong | Report |
|---|---|---|---|
| S1 | Med | The current page in the sidebar is only 7% ink against a 4% hover, too faint to spot | 04 S3 |
| S2 | Med | "Key unreadable" offers "Add key" with "this machine's encryption key" copy. The remove dialog shows Cancel and Close together | 04 T4 |
| S3 | Low | The bottom of the sidebar is busy, and its right edges don't line up (207 vs 199) | 04 S4 |
| S4 | Low | The collapsed sidebar's theme button uses a native tooltip, unlike the other rail tooltips | 04 S8 |
| S5 | Low | On wide screens the left edge jumps between Ask (uncapped) and the other pages (centred at 1,480px): 400px at 2560 | 04 N6 · 06 11 |
| S6 | Low | The 404 page's tab title is just "Stitch" (a client component can't set its own title) | 04 N7 |
| S7 | Low | Settings says how saving works three times within 250px | 04 N8 |
| S8 | Low | The favicon turns to specks at 16px | 04 N10 |
| S9 | Low | The phone top-bar logo isn't a link; the error page says "runs" | 04 N11 |
| S10 | Low | A step with no other model to add shows no "Add model" and no explanation; empty steps have no "Automatic" placeholder | 04 N12, T1 |
| S11 | Low | "Show models (2)" → "Hide models" changes width; section links aren't sticky and show no current section | 04 T3, T5 |
| S12 | Low | Time zone shows raw "Asia/Kolkata"; the spending limit has no "$" in the field | 04 T8, T9 |

## 6. Landing page

| # | Sev | What is wrong | Report |
|---|---|---|---|
| L1 | Med | "Why trust it", Connectors and FAQ are three identical heading-left/list-right sections in a row | 01 M4 |
| L2 | Low | The ✓ marks the note about excluded rows, not the check; stage headings change colour instead of the whole stage fading | 01 N1 (rest), M8 |
| L3 | Low | The figure's button sits in the drawing's bottom-right corner; while scattered, the caption still states the answer | 01 M3, N3 |
| L4 | Low | The theme control is a monitor icon cycling through three states | 01 M1 |
| L5 | Low | Copy repeats itself ("every" ×10; read-only, "your machine" and "matched to rows" each said 3–4 times); "Costs you can see"; "definitions first" | 01 M6, N8 |
| L6 | Low | The "Works with" count is given three ways ("and 18 more", "24 sources", "See all 24") | 01 N7 |
| L7 | Low | Title widows; four different column grids; "and 18 more" lands on 12 names; a lone example chip on phones | 01 L1–L4 |
| L8 | Low | Typing in the hero box keeps showing "₹3,000 — Net sales"; trust rows run about 95 characters per line | 01 L5, L6 |
| L9 | Low | On phones the path reads as a jittery dotted line, and the menu has no dimmed backdrop | 01 L7, L8 |
| L10 | Low | A thin footer that repeats "Runs on your machine" | 01 L9 |
| L11 | Low | The figure looks like a dot-matrix display, and its dot spacing changes per example | 01 N2 |
| L12 | Low | The top bar's insets are uneven (25px vs 13px); the Connectors heading and paragraph are both sticky; the header strip shows as a pale slab over the grey band | 01 N5, N6, R5 |
| L13 | Low | Resizing reseeds the whole cloud; a resting finger keeps it redrawing 60 times a second; reduced motion is read once, so turning it on needs a reload | 01 Motion · 05 N6, L8 |
| L14 | Low | The hero question field is 40px tall on phones, and the footer links are 23–39px wide | 05 N9 |
| L15 | Low | A code comment still says moving the pointer turns the cloud | 01 N4 |

## 7. Accessibility across the app

| # | Sev | What is wrong | Report |
|---|---|---|---|
| X1 | Med | 11px text remains: chart ticks, phone tab-bar labels, history meta, filter-chip counts, the "Ctrl B" key | 05 M4 |
| X2 | Med | Text fields have the weakest focus indicator (1.24:1, against a 2px blue ring everywhere else) | 05 M6 |
| X3 | Med | Long lines: Settings intro 100 characters, Data and Usage subtitles 96–97, landing footnotes 101–114 | 05 M5 |
| X4 | Low | Dark mode field borders are 2.93:1 against their fill | 05 L6 |
| X5 | Low | With extra text spacing (WCAG 1.4.12), one clamped Usage question still clips on desktop | 05 L7 |
| X6 | Low | Tests don't guard the new patterns: axe runs without the WCAG 2.2 rules, and the overflow check only covers `/data` | 05 Tests |

## 8. Design system and code

| # | Sev | What is wrong | Report |
|---|---|---|---|
| C1 | Med | The same control is built several times: 3 segmented controls, 3 menu-row builds, 4 icon-button sizes, 2 disclosure styles (plus the landing FAQ's "+") | 06 #6 |
| C2 | Med | Controls built outside `ui.tsx` miss the 44px touch size: the "Add model" menu rows (30px), the theme radios (28px), the collapsed sidebar on a touch tablet (35×32) | 06 N2 |
| C3 | Low | The type scale's 17–32px steps have no line height of their own | 06 N3 (rest) |
| C4 | Low | Three call sites still restyle shared buttons with `cx`, which only works by luck of Tailwind's CSS order | 06 N4 |
| C5 | Low | The 404 bug's cause is still there: shared class strings live in a client-only module, so a server component that uses them gets no classes | 06 N5 |
| C6 | Low | PostgreSQL, MySQL and Gemini marks are faint on dark tiles (3.2–3.9:1) | 06 N6 |
| C7 | Low | Docs drift: the skeleton radius, `rounded` vs `rounded-sm`, the dark data colours are undocumented | 06 N7, #4 |
| C8 | Low | The stacked-table labels hard-code 12px and a shortened font list | 06 N8 (rest) |
| C9 | Low | The Ask rail and the app shell depend on each other's padding | 06 N9 |
| C10 | Low | Dead code: `ProviderStatus`/`ModelStatus`, the unused `inputBaseCls` export, an orphaned comment in `Logo.tsx`, a duplicated composer focus shadow | 06 #9 |
| C11 | Low | Radius exceptions (pill meters, 4px card-like boxes) and 18 different ink opacities | 06 #10 |
| C12 | Low | No named page widths; Settings is a 920px column in a 1,480px container | 06 #11 |
| C13 | Low | Icons: connector glyphs at stroke 2.0 beside 1.75, text glyphs ‹ › × in the model chips, one-off sizes | 06 #12 |

---

## Totals

| Area | High | Med | Low |
|---|---|---|---|
| Ask | 1 | 13 | 7 |
| Dashboard | 0 | 6 | 5 |
| Data | 0 | 7 | 13 |
| Usage | 0 | 3 | 11 |
| Settings and shell | 0 | 2 | 10 |
| Landing | 0 | 1 | 14 |
| Accessibility | 0 | 3 | 3 |
| Design system and code | 0 | 2 | 11 |
| **Total** | **1** | **37** | **74** |

Round 2 found 4 High / 50 Med / 96 Low. Some of the 112 rows here group two or three findings.

---

## Suggested order

**Batch B: the biggest visible gaps.**
1. Ask tables, charts and the evidence sheet, on one shared formatter for dates, ticks and tooltips. That also fixes the Dashboard and Usage charts (A1–A3, D8, U2).
2. Dashboard layout without gaps, one primary button, currency on alerts, a real empty state (D1, D3–D6).
3. Usage: Cost visible at tablet widths, one empty state (U1, U3).
4. Ask's docked box: the right box for working and failed answers, pinned to the bottom, a reply box that grows and is focused; failure tones and actions (A4–A7, A15, A16).

**Batch C: consistency and accessibility.**
- One segmented control, one menu row, one icon-button scale, one disclosure, all with touch sizes (C1, C2).
- A clearer current page in the sidebar; a 2px focus ring on fields; 12px as the smallest text; line-length caps (S1, X1–X3).
- `twMerge` in `cx`; class strings in a server-safe module, so the 404 can set its title; line heights on the type scale (C3–C5, S6).
- Reduced motion everywhere; unique landmark labels; deep-link focus; tests for the new patterns (A20, A21, T18, T19, D11, X6).

**Batch D: copy and polish.**
- Data copy: one name for the assistant, metric sentences that quote values, plain Columns and Details labels, a lighter add-source flow (T3, T5–T7, T15).
- Settings and Usage copy (S2, S7, S12, U4–U6, U9).
- Landing copy and Lows (L1–L15), the remaining Data and Usage Lows, docs drift and dead code (C6–C13).
