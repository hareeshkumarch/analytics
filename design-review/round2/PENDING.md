# What is still pending (after round 2, the button fix, Batches A, B and C, and parts 1–2 of Batch D)

This list is every open item from the six round-2 reports, minus what was fixed since. Each item names the report and finding ID, so details, screenshots and file references can be found in `01`–`06`. Severity is the reviewer's: **High** = looks broken or blocks a task, **Med** = clearly below a polished product, **Low** = polish.

Each batch re-checks its items in the running app (screenshots, measurements and the test suite) before they move to the closed list below.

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

**Batch B** (the biggest visible gaps):

| Item | Report |
|---|---|
| Ask's wide answer tables: figures and dates on one line, text columns at a readable width, sideways scroll, small tables sized to content, long ones shortened | 02 #4, R8 (table width) |
| Charts on one formatter: "1 Oct" dates, round axis steps, missing days as gaps, zeros visible, bars for few points, whole amounts, readable column names, one footer row, a menu-style tooltip; also on the Dashboard and Usage | 02 #9 · 03 L6, R13 · 04 U4 |
| The evidence drawer: quotes the cited sentence, readable rows with currency and a total, SQL folded | 02 #11 |
| Failures: "This data can't answer that" (neutral, with Ask differently), Quick mode for the spending limit, pill and history dot by kind, actions under the text on phones | 02 #2, R6 |
| The docked box: waits under a working answer, "Ask differently…" after a failure, sits at the bottom of short threads; the reply box grows and is focused | 02 #3, R3, R4 |
| Check mark only when every check passed; no Pin for answers without a figure | 02 R5 |
| Dashboard: figure tiles and chart cards with no gaps, one solid button, alerts in the figure's currency, triggered alerts under the figure, no repeated sentence, a real empty state | 03 R3/H4, M4, M5, M6, M7, M14 |
| Usage: Cost on screen at every width, one message for an empty window | 04 U1, U5 |

No round-2 High is still open.

**Batch C** (consistency and accessibility):

| Item | Report |
|---|---|
| One segmented control, icon buttons in three sizes with icons instead of ‹ › ×, shared menu rows, one disclosure style | 06 #6 · 04 U10 |
| 44px touch sizes for Add model rows, theme options, the collapsed sidebar and Dashboard titles | 06 N2 |
| `cx` merges conflicting classes; class strings in a server-safe module, so the 404 sets its own title | 06 N4, N5 · 04 N7 |
| Line heights on the heading steps; 12px smallest reading text; a 2px focus edge on fields | 06 N3 · 05 M4, M6 |
| The current sidebar page, history row and dataset as a raised white tile | 04 S3 |
| Answer text at about 70 characters a line; intros and notes capped | 02 #7 · 05 M5 |
| Smooth scrolls respect reduced motion, spinners keep turning, distinct checks labels, link-opened datasets don't take focus | 05 L1–L4 |
| Tests: WCAG 2.2 rules, no sideways scroll at 320/390px on any page, the 404 title | 05 Tests |

**Batch D** (copy and polish), parts 1–2:

| Item | Report |
|---|---|
| Ask: a table icon for file datasets, a Prefer menu that explains itself, one band of footer actions with `Sources (n)`, badges for "Not enough data" and "No data used", plain step names, a "Keep in mind" note, history labelled by outcome, the History row kept in view, "1 row" | 02 #5, #10, #12–#15, #17, #18, R7 |
| Data: re-import has `Cancel` and focuses the first field; tables stack by their own width; metric sentences quote values, read dates and name columns in words; one name for the assistant; `Measured in` | 03 R4–R6, M13 |
| Data: the preview's edge fade, label, right-aligned amounts, "All 3 rows", "Empty" cells, no arrow hint on touch, no extra Tab stop; a cell dialog titled in words | 03 H5, M9, R11, L9 · 05 N8 |
| Data: Columns and Details in words (Empty / Different values / Repeated / Range, "Separator: Comma", "Under 0.1 s", warnings in a notice), Versions stacked on phones | 03 M10, L4, R12 |
| Data: lighter add-source forms (36rem fields, no jargon or credentials pill, a reassurance line, file types named), `Add data` that keeps its name, `Review and approve` in a waiting dataset's header, long names and phone headers that wrap cleanly, the list scrolling on its own only on wide screens, filter chips that fit | 03 M11, R8–R10, L2, L10 |
| Catalogue ordered by category, a readable MySQL mark, mid-tone marks lifted on dark tiles, a short search placeholder | 03 L3, R14 · 06 N6 |
| Notes and Details intros capped at a readable width | 05 M5 |

---

## 1. Ask (`/ask`)

Nothing open.

## 2. Dashboard

| # | Sev | What is wrong | Report |
|---|---|---|---|
| D7 | Low | The filter bar is heavy for 4 pins ("4 · 4 · 4"), and at 1280 the selects wrap to a second line | 03 L5 |
| D9 | Low | A failed card says "failed" twice in red and gives no reason or next step | 03 L7 |
| D10 | Low | "Newer data: v2" is jargon | 03 L8 |

## 3. Data

Nothing open.

## 4. Usage

| # | Sev | What is wrong | Report |
|---|---|---|---|
| U4 | Low | "Updated 11:52:52 AM" shows seconds and has a pulsing dot | 04 U6 |
| U5 | Low | Copy: "Of finished runs", "30 in view", "From the price table" | 04 U7 |
| U6 | Low | The Tokens tile repeats itself ("639K / 639,000 total") | 04 U8 |
| U7 | Low | Below 1024px the Cost tile sits alone on its own row | 04 U9 |
| U9 | Low | Raw snake_case tool names as a fallback; "Avg time" in ms while latency is in s | 04 U11 |
| U10 | Low | Row details: the status cell is 1px off, "31 unfinished" wraps, "Nov 23, 2026" shows the current year | 04 U12 |
| U11 | Low | The empty state is a grey slab inside a white card | 04 U13 |
| U12 | Low | Day buckets follow the browser's time zone, not the business time zone set in Settings | 04 U14 |
| U13 | Low | On phones each question is a six-field form block (about 205px each, a 3,635px page) | 04 N9 |
| U14 | Low | "Not fully priced" is still shown three ways: "≥ $x", "Unknown" and the tile's hint | 04 N4 (rest) |

## 5. Settings and the app shell

| # | Sev | What is wrong | Report |
|---|---|---|---|
| S2 | Med | "Key unreadable" offers "Add key" with "this machine's encryption key" copy. The remove dialog shows Cancel and Close together | 04 T4 |
| S3 | Low | The bottom of the sidebar is busy, and its right edges don't line up (207 vs 199) | 04 S4 |
| S4 | Low | The collapsed sidebar's theme button uses a native tooltip, unlike the other rail tooltips | 04 S8 |
| S5 | Low | On wide screens the left edge jumps between Ask (uncapped) and the other pages (centred at 1,480px): 400px at 2560 | 04 N6 · 06 11 |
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
| X4 | Low | Dark mode field borders are 2.93:1 against their fill | 05 L6 |
| X5 | Low | With extra text spacing (WCAG 1.4.12), one clamped Usage question still clips on desktop | 05 L7 |

## 8. Design system and code

| # | Sev | What is wrong | Report |
|---|---|---|---|
| C7 | Low | Docs drift: the skeleton radius, `rounded` vs `rounded-sm`, the dark data colours are undocumented | 06 N7, #4 |
| C8 | Low | The stacked-table labels hard-code 12px and a shortened font list | 06 N8 (rest) |
| C9 | Low | The Ask rail and the app shell depend on each other's padding | 06 N9 |
| C10 | Low | Dead code: `ProviderStatus`/`ModelStatus`, the unused `inputBaseCls` export, an orphaned comment in `Logo.tsx`, a duplicated composer focus shadow | 06 #9 |
| C11 | Low | Radius exceptions (pill meters, 4px card-like boxes) and 18 different ink opacities | 06 #10 |
| C12 | Low | No named page widths; Settings is a 920px column in a 1,480px container | 06 #11 |
| C13 | Low | Icons: connector glyphs at stroke 2.0 beside 1.75, one-off icon sizes | 06 #12 |

---

## Totals

| Area | High | Med | Low |
|---|---|---|---|
| Ask | 0 | 0 | 0 |
| Dashboard | 0 | 0 | 3 |
| Data | 0 | 0 | 0 |
| Usage | 0 | 0 | 10 |
| Settings and shell | 0 | 1 | 9 |
| Landing | 0 | 1 | 14 |
| Accessibility | 0 | 0 | 2 |
| Design system and code | 0 | 0 | 7 |
| **Total** | **0** | **2** | **45** |

Before Batch D: 0 / 15 / 60. Before Batch C: 0 / 22 / 71. Before Batch B: 1 / 37 / 74. Round 2 found 4 High / 50 Med / 96 Low. Some rows here group two or three findings.

---

## Suggested order

**Batch D: copy and polish** (what is left).
- Settings and Usage copy and Lows (S2–S12, U4–U14), and the Dashboard Lows (D7, D9, D10).
- Landing copy and Lows (L1–L15).
- The design-system and accessibility leftovers (C7–C13, X4, X5).
