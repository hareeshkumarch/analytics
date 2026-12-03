# Landing page (`/`): round-2 design review

Scope: `frontend/src/app/page.tsx`, `frontend/src/features/landing/*`, the Landing and Motion entries of `docs/design.md`. Round-1 report: `design-review/01-landing.md`.

Evidence:
- All `landing-*` screenshots in `design-review/round2/shots/`, compared with `design-review/shots/`.
- Commits 3f9dbe7, da5ae6b and 99ca417, read in the code.
- My own captures and measurements against the running build (Chromium, 1x unless noted). These are in `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/r2landing/out/` and are cited below as `r2/<name>.png`:
  - first screens at 1024x768, 1280x720, 1280x800, 1366x768, 1440x900, 1536x864, 1600x900, 1920x1080, 1280x1024, plus realistic browser heights (1536x745, 1536x730, 1440x740, 1440x789, 1366x657);
  - 2x close-ups of the figure;
  - rAF counts per second;
  - stage colour and opacity at set scroll positions;
  - sticky-heading geometry at 1024, 1280 and 1440;
  - "How it works" answer-column geometry at 320–1440;
  - phones at 320, 360 and 390;
  - dark mode at 2x;
  - a 48-step Tab walk;
  - copy counts with every FAQ answer expanded.

Scripts: `r2landing/measure.js` (modes fold, figure, motion, bar, sticky, how, phones, dark, rhythm, keyboard), `band.js`, `words.js`, `reduce.js`.

Capture note: the last ~190px of `round2/shots/landing-full-phone*.png` are blank. That comes from the full-page capture: the footer links render at the fine-pointer size while the page height was measured at the touch size. In a live 390px touch viewport the footer ends at the bottom of the document (`footerBottom == scrollHeight`, `r2/phone390-bottom.png`). It is not a product bug.

---

## Verdict

The three things that looked broken in round 1 are gone or nearly gone:

- The ₹3,000 is solid at every width.
- The "Works with" row sits with a deliberate 51px margin at 1440x900 and 1536x864.
- The sticky bar's strip is painted.

The page now **shows** a checked answer instead of only claiming one, and the working is arithmetically right. The facts row is honest. Motion costs nothing once settled (0 redraws a second, measured). Dark mode no longer has glowing stickers or an empty CTA card. This is a clearly better page.

What a demanding lead would push on now is mostly about the new proof block in "How it works":

- At the scroll position where the whole section is on screen (1440x900), the answer is ghosted at 30% while its working is in full ink, and it stays that way until you scroll further.
- At 1024px the working wraps into "4 / rows".
- On tablet the working stretches 570px from label to amount.
- Everywhere, it is set as a 12–13px grey footnote with no total line.

The fold fix also holds only at the six screen sizes. There is still a band of real browser window heights (728–758px) where the row is sliced. Below the fold, the three heading-left/list-right sections in a row still read as one repeated formula, although with fewer rules and labels it no longer feels fenced.

---

## 1. Verification of round-1 findings

| # | Round-1 finding | Status | Evidence |
|---|---|---|---|
| **H1** | ₹3,000 eroded at ≥1440px | **Fixed** | `LandingCloud.tsx:97` now samples on `spacing = max(3, √(inked/target))` and draws placed dots at `spacing*0.7` (`:172`). 2x close-ups `r2/fig-1440-c.png` and `r2/fig-1920-c.png`: every stroke is filled solid, with no moth-eaten zeros. Also solid at 1024 (`r2/fig-1024.png`), 390 (`r2/fig-390.png`) and for ₹100/₹2,600 (`r2/fig-1440-fees.png`, `r2/fig-1440-payouts.png`). See N6 for a new taste note on texture. |
| **H2** | "Works with" row cut by the fold | **Partly fixed** | Fixed at the requested sizes. Measured gap below the row: 1440x900 **51px**, 1536x864 **51px**, 1920x1080 **111px**, 1024x768 **14px**, 1366x768 **9px**, and 1280x720 entirely below the fold (row top 727 > 720, clean). The clamp floor (`LandingCloud.tsx:386`, `clamp(210px, 100svh−600px, 420px)`) pins the row at y 727–759 for every window shorter than 810px. So any window height from **728 to 758px** slices it, exactly like round 1. Measured 1536x745 → row 727–759 in a 745px window (`r2/first-1536x745-bottom.png`). 1536x864 is the most common Windows laptop resolution, and its real Chrome viewport is about 730–780px. See §2, R1. |
| **H3** | Content showing above the floating bar | **Fixed** | `LandingView.tsx:302` `bg-canvas` on the 70px header. Computed `rgb(247,246,242)` at 1024/1280/1440/1920. Nothing shows above the box in `round2/shots/landing-full-desktop-part02..05.png` or the dark parts. New side effect: N5 (seam over the grey band). |
| **M1** | Lopsided bar; doc vs build; monitor glyph | **Partly fixed** | Anchored now. At 1440 the section links start at x 133 in a 120–1320 box, the logo is centred (651–789 at 1280), and Product/FAQ sit just before the actions (`:313`, `:331`). It reads balanced (`r2/bars.png`). The doc was changed to describe the framed box (`docs/design.md:94`), so the doc and the build agree. **Still open:** the theme control is the grey **monitor** glyph cycling through three states (`ThemeToggle.tsx:15,40`). Small leftover: the first link's text sits 25px in from the content edge, while "Open app" ends 13px in. |
| **M2** | Hero ruling striking through text | **Fixed** | `.bg-ledger-lines` removed (globals.css). The hero is clean in every theme and width. |
| **M3** | Hint and button 1200px apart; "rows" wording; caption while scattered | **Partly fixed** | The instruction text is gone. The button now names its action ("Show the rows" / "Show the answer", `LandingCloud.tsx:391`), and that matches the caption's metaphor, so L10 no longer applies. **Still open:** the button is pinned to the canvas's bottom-right corner (`:390`, `absolute bottom-0 right-0`). At 1440 that is x 1209–1320, 150px outside the 680px hero column and about 200px right of the figure's last glyph; at 1920 it is x 1449–1560. It still reads as stray UI, not part of the centred caption below it. Also, when scattered, the caption still states the answer ("Payouts confirmed so far.", `r2/fig-1440-rows.png`). |
| **M4** | One formula ×6, ~25 rules, 12 caps labels, same padding | **Partly fixed** | Measured at 1440: **21** horizontal rules ≥200px (was 25); **8** uppercase labels (was 12): the hero eyebrow, 01–04, ANSWER, and the footer's two. The full-bleed section rules and the four repeating eyebrows are gone. "How it works" sits on its own `bg-panel` band (`:491`). Headings beside lists are sticky (`:98`). The top half now has real rhythm: hero → facts → grey band. **Still open:** Why trust it, Connectors and FAQ are still three consecutive identical 4fr/7fr sections (`:504`, `:529`, `:574`), all with `py-20` (80px). In static screenshots each left column is still 300–400px of blank under its heading (`round2/shots/landing-full-desktop-part03/04.png`). Removing the rules did **not** make the page feel under-structured: the 160px gaps separate sections clearly. It is the sameness, not the lack of structure, that remains. |
| **M5** | No visible proof of "check every number" | **Fixed (in substance)** | "How it works" ends on ₹3,000 with its working (`LandingPath.tsx:342–372`, `figures.ts:33–39`). **Checked against `fixtures/inr_acceptance/expected_answers.json` and the CSVs:** paid orders 1,000 + 2,000 + 3,000 + 500 = **₹6,500** over 4 unique paid orders (`gross_paid_orders: 6500`). Refunds 500 + 3,000 = **₹3,500** over 2 rows (`total_refunds: 3500`). 6,500 − 3,500 = **₹3,000** (`net_sales: 3000`). Order 00102 appears twice in `orders.csv` (`quarantined_duplicate_orders: 2000`), and 00105 is cancelled (`cancelled_orders_excluded: 1500`). The working is correct. Its presentation has new problems: N1–N4. |
| **M6** | Copy repetitive, jargon, key requirement buried, FAQ naming | **Partly fixed** | Jargon is fixed: "No SQL from the model" became "It never writes a query of its own" (`LandingView.tsx:63`), and "routing presets" became "favour cost, speed or quality; if a model fails, another takes over" (`:78`). The Product menu now says "Your AI key and how answers are made" (`:31`). Trust row 2 uses the suggested "The AI can't invent a calculation". The key requirement is now in the CTA band (`:605`) and beside the providers (`:558`). The FAQ eyebrow is gone, so FAQ naming no longer conflicts. **Still open:** repetition is unchanged in count (§3, N8). "Costs you can see" is still in the trust list (`:66`). Stage 03 still ends "Answers use those definitions **first**." (`LandingPath.tsx:20`). |
| **M7** | "1 machine / 0 writes" filler; phone rules offset 18px | **Fixed** | Two real counts and one sentence in the display face (`LandingView.tsx:471–489`). Rule tops measured equal on phones: 320 → 1168/1168, 360 → 1114/1114, 390 → 1120/1120, and the sentence's rule on its own line. On desktop all three rules sit at one y (`round2/shots/landing-full-desktop-part02.png`). The lockup reads well. |
| **M8** | Stages look disabled while reading | **Partly fixed** | The stream now finishes when the path top reaches 55% of the window (`LandingPath.tsx:289`) and snaps the last 0.002 (`:177`). With the path top at 55%, every stage is ink and the answer is at opacity 1 (measured). **But** with the path top at 70% of a 1440x900 window, the whole section (heading, four stages, answer, working) is on screen and readable. In that position, stage 04 is `rgb(103,102,98)` and ₹3,000 is at **opacity 0.3**, and they stay that way indefinitely, because the stream is tied to scroll position (`r2/how-at-0.7.png`). Via the nav link, the answer lights about 1.8s after the click (sampled every 250ms). Dimming still recolours headings to the secondary token rather than fading the whole stage (`:332`, `:335`). See N1. |
| **M9** | Dark CTA weak; white logo tiles glowing; MySQL mark illegible | **Fixed** (MySQL mark still open) | The CTA is now `bg-popover` (rgb 48,46,43) with a 15% ink inset ring on rgb 25,24,22, and its primary button is light (rgb 239,238,234). It reads as a deliberate raised tile with one clear action (`r2/dark-cta.png`). White and cream tiles take `bg-panel` in dark (`ConnectorLogo.tsx:182–194`), so nothing glows now (`r2/dark-works.png`, `r2/dark-connectors.png`). The PostgreSQL and MySQL marks sit at about 3.2:1 on the dark tile (computed), which passes for graphics but reads dim. The MySQL "wordmark" is still illegible at 16px in both themes (`r2/light-works.png`). |
| L1 | Title widows | **Not fixed** | "Asked before the first / question" at 1440 (`part04`). At 320px: "…take a number on / faith" (`r2/phones-facts-answer.png`). `sectionTitle` (`LandingView.tsx:94`) still has no `text-wrap: balance`, and the `max-w-[18ch]`/`[16ch]` caps remain (`:494`, `:531`). |
| L2 | Grid near-misses | **Not fixed** | At 1440 the facts are at x 120/428/736, the path at 120/366/613/859/1106, the trust split at 597, and the footer at 720/1040 (`:625`). Four different column systems. |
| L3 | "and 18 more" lands on 12 names | **Not fixed** | `:462–464` still jumps to `#connectors`, which shows 12 names plus another "See all 24". |
| L4 | Chip orphan on phones | **Not fixed** | 360 and 390: "Confirmed payouts" alone on line 2 (tops 414/414/466 and 420/420/472). At 320: "Try" + one chip, then two (`r2/phones-first.png`). |
| L5 | Typing keeps "₹3,000 — Net sales…" | **Not fixed** | `LandingAsk.tsx:62–65` still only stirs. |
| L6 | Long measure | **Not fixed** | Trust rows at 1440 are about 690px wide at 15px, roughly 95 characters per line (`part03`). Tablet stage text is 734px. |
| L7 | Phone path reads as a jittery dotted line | **Not fixed** | `LandingPath.tsx:78–83` (200 motes, ±7px lanes) unchanged (`round2/shots/landing-full-phone.png`, How band). |
| L8 | Phone menu has no scrim | **Not fixed** | `round2/shots/landing-menu-phone.png`: the figure shows straight under the sheet. |
| L9 | Thin footer | **Not fixed** | Still no version, licence or docs link. The bottom line still repeats "Runs on your machine" (`:661`). |
| L10 | Button label flips before the dots gather | **No longer applies** | The label now names the action, not the state, so "Show the rows" right after the gather starts is correct. |
| L11 | Doc said "Ask a question" for the hero button | **Fixed** | `docs/design.md:101` now says "the headline and the question box are in place by about 0.7s". |
| Motion | Cloud loop runs at 60/s with a resting pointer | **Fixed** | 0 rAF/s at the top, idle. 0 rAF/s with the mouse parked on the cloud: the mouse is now ignored and only touch turns it (`LandingCloud.tsx:229`). |
| Motion | Path loop perpetual while visible | **Fixed** | 0 rAF/s two seconds after the stream stops (`SETTLE_MS`, `LandingPath.tsx:31,182`). About 36/s only while it is moving. A 40px wheel nudge at full reach does not restart it. |
| Motion | Resize reseeds the whole cloud | **Not fixed** (Low) | `fit()` still calls `seed()` on every ResizeObserver tick (`LandingCloud.tsx:210–226`). |

**Tally of the 23 round-1 items:** Fixed 7 (H1, H3, M2, M5, M7, M9, L11) · Partly fixed 6 (H2, M1, M3, M4, M6, M8) · Not fixed 9 (L1–L9) · No longer applies 1 (L10). Two of the three motion notes are fixed.

---

## 2. Regressions and residual breakage

#### R1 (Medium). The "Works with" row is still sliced at real browser heights between 728 and 758px
- **What I see:** At 1536x745 the logos and labels are cut through the middle by the window edge (`r2/first-1536x745-bottom.png`). It looks identical to round 1's H2. The six screen sizes pass. But a 1536x864 laptop in Chrome or Edge has a viewport of roughly 730–780px depending on taskbar and bookmarks bar, so the most common Windows laptop still lands in the cut band.
- **The fold at the listed sizes:** 1366x768 and 1024x768 now pass with only **9px** and **14px** under the row. That is technically inside, but visually on the edge.
- **Doc mismatch:** at 1280x720 the row is fully below the fold. That is a clean result, but `docs/design.md:97` claims the row sits above the fold "on a laptop".
- **Source:** `LandingCloud.tsx:386`, `lg:h-[clamp(210px,calc(100svh_-_600px),420px)]`. The row's bottom is `drawing + 549px`, so below 810px of window height it is fixed at y 759.
- **Fix:**
  1. Lower the floor to about 180px, so 768-tall windows keep a ≥24px margin.
  2. Below the height where even the floor doesn't fit, force the row clearly below the fold. Add `[@media(max-height:789px)]:lg:min-h-[calc(100svh-70px)]` to the hero's top block (headline through caption), so the row starts at or below `100svh + 32px` instead of straddling it.
  3. Verify at 1536x730/745/760, 1440x740 and 1366x657.

#### R2 (Medium). The new working is crisp while its answer is ghosted, and that holds while the reader reads
- **What I see:** At 1440x900, with the whole "How it works" section on screen (path top at 70%), the stage-04 heading is grey and ₹3,000 is at 30% opacity. Directly under it, "Paid orders · 4 rows ₹6,500 / Refunds · 2 rows −₹3,500 / ✓ …" are in full ink (`r2/how-at-0.7.png`). The proof looks certain and the answer looks pending or disabled, which is the opposite of the story. Because the stream is bound to scroll position, if the reader stops here (a natural stop: every word of the section is visible) it never resolves.
- **Source:** `LandingPath.tsx:289` (progress from scroll), `:321` and `:348–352` (`opacity-30` until `lit > 4`), `:357–371` (working never dimmed).
- **Fix:** Drive the stream by time once the section is mostly visible. When the path enters the viewport above about 80%, call `setReach(1)` and let it run for about 1.2s, independent of further scrolling. Or stop dimming the answer and working altogether and let only the markers fill. If you keep a dim state, apply it to the whole answer item (figure and working) with one opacity, never to the figure alone.

#### R3 (Medium). The working breaks at 1024–1279px
- **What I see:** At 1024 each of the five columns is 163px. "Paid orders · 4 / rows" and "Refunds · 2 / rows" wrap, splitting the count from its noun. The caption wraps to "Net sales in October, after / refunds". Stage 03's title wraps to two lines and pushes its body 24px below its neighbours (`r2/how-1024.png`, `r2/how-answer-1024.png`; measured row height 39px, dt 109px). At 1280 it just fits (214px column, `r2/how-answer-1280.png`).
- **Source:** `LandingPath.tsx:326` (`lg:grid-cols-[repeat(5,minmax(0,1fr))]`), `:360–364`.
- **Fix:** Use five columns only from `xl` (1280). From `lg` to `xl`, lay out four stages in a row and put the answer on its own row below, as a horizontal block: figure on the left, working on the right (`lg:col-span-4 lg:grid lg:grid-cols-[auto_1fr]`). Also add `whitespace-nowrap` to the "· 4 rows" span.

#### R4 (Low). On tablet the working stretches across 734px
- **What I see:** At 834 the working's labels sit at x 68 and the amounts at x 760–802, a 570px gap, so each line has to be tracked across the screen (`r2/how-834.png`, `round2/shots/landing-tablet.png`).
- **Source:** `LandingPath.tsx:358` (the `dl` has no width).
- **Fix:** Add `max-w-[340px]` to the `dl` and the note below `lg`.

#### R5 (Low). The painted header strip shows as a pale slab over the grey "How it works" band
- **What I see:** The strip is opaque page colour (`bg-canvas`, 0–70px). Over the `bg-panel` band it reads as a lighter full-width stripe with a hard edge at y 70, outside the framed box: 40px each side at 1024, 360px each side at 1920 (`r2/bars.png`). The box-on-a-slab is a double frame.
- **Source:** `LandingView.tsx:302` (strip), `:308–309` (box).
- **Fix:** Either make the strip translucent and blurred like the box (`bg-canvas/90 backdrop-blur`) with a full-width bottom hairline once scrolled, or go full-bleed: the strip *is* the bar, with a hairline at its bottom, and the inner box loses its border and shadow when scrolled.

No regressions found in these checks:
- phone overflow: `scrollWidth == innerWidth` at 320, 360 and 390;
- touch targets: chips and the figure button measure 44px on touch;
- keyboard: the Tab order is logical (bar → field → Ask → chips → "Show the rows" → "and 18 more" → "See all 24" → six FAQ summaries → CTA → footer), and no focused content lands under the bar, thanks to `scroll-padding-top: 120px` (`globals.css:298`);
- reduced motion: every stage is lit and the answer is at opacity 1;
- the dark How band (rgb 38,37,34 on 25,24,22) is visible and calm.

---

## 3. New issues a design lead would raise now

#### N1 (Medium). The proof is set as a footnote, and the arithmetic isn't shown as arithmetic
- **What I see:** The most persuasive element on the page is the smallest and greyest. It uses 13px body/secondary for the lines and a 12px secondary note, tucked into the fifth column after four stage paragraphs set at 15px.
- **The working runs upside down:** the total (₹3,000) is above, the parts below, and no rule or "=" line ties them together. The reader does 6,500 − 3,500 in their head.
- **The ✓ is attached to the wrong thing.** It marks the exclusion note ("A repeated row … counted once, and a cancelled order is left out"), which is about data handling, not the verification the page promises.
- **Screenshots:** `round2/shots/landing-full-desktop-part02.png`, `r2/how-answer-1280.png`.
- **Source:** `LandingPath.tsx:356–371`, `figures.ts:33–39`.
- **Fix:** Set it as a small ledger in ink at 14–15px:
  - Paid orders (4 rows) ₹6,500
  - Refunds (2 rows) − ₹3,500
  - a hairline
  - **Net sales ₹3,000**
  - "✓ Matches the 6 rows it came from" (`text-ok` on the check only)
  - then the exclusions as a plain secondary note.

  The big figure can stay as the heading, but the total line makes the subtraction visible. Consider giving the answer item a touch more width (see R3).

#### N2 (Low). The figure now reads as a bitmap LED display, and each example has a different dot pitch
- **What I see:** The density fix works, but the dots are perfectly aligned squares on a strict grid, so ₹3,000 now looks like a scoreboard or dot-matrix font rather than "rows gathering". `r2/fig-1920-c.png` shows the rigid lattice and a few notch-like gaps along stroke edges (₹ top bar, top of the "3").
- **Pitch changes per figure:** `spacing` is computed per figure (`√(inked/target)`), so ₹100 is a fine halftone and ₹3,000 a coarse lattice (`r2/fig-1440-fees.png` vs `r2/fig-1440-c.png`). Switching examples changes the material, not just the number.
- **Source:** `LandingCloud.tsx:97–105`, `:172–173`.
- **Fix:**
  - Jitter each placed target by ±0.3·spacing.
  - Draw round dots (`arc`) at about 0.6·spacing.
  - Compute one spacing per canvas size from the widest figure, so all three answers share one pitch.

#### N3 (Low). The figure's button is still a stray corner control
Covered in M3. On phones the absolute button sits over the bottom-right of the cloud (`r2/phone390-first.png`). Inline it in the centred caption as a text button.

#### N4 (Low). The cloud no longer responds to a mouse at all, and the docs disagree with themselves
- **What I see:** Desktop visitors now get no response from the centrepiece until they click. That is deliberate (`LandingCloud.tsx:32,229`, `docs/design.md:96`), and it fixed the 60fps resting-pointer cost. But the component's own JSDoc still says "Moving the pointer turns the whole cloud in 3D and brushes dots aside" (`LandingCloud.tsx:311`).
- **Fix:** Update the comment. If you want a little life back cheaply, apply a one-shot gentle lean toward the pointer on `pointerenter` that settles and stops.

#### N5 (Low). Bar insets are asymmetric
The first section link's text starts 25px inside the content edge, while "Open app" ends 13px inside it (`LandingView.tsx:312`, `px-2 sm:px-3` plus the link's `px-3`). Align the text, not the hit area: use `-ml-3` on the first link, or `px-0` on the box at `lg`.

#### N6 (Low). Sticky headings: good, with one nuance
- **What works:** At 1024, 1280 and 1440 each heading parks at y 112, 42px under the bar (bar bottom 70). It never overlaps the bar or the next heading (the next heading stays ≥160px below) and leaves together with its list.
- **The nuance:** the Connectors block makes heading *and* paragraph sticky (206px). At 1024x768 the heading starts sliding under the bar while the provider list (the second half of that column) is still being read (`r2/sticky-connectors-1024.png`).
- **Fix:** Make only the `h2` sticky in that section, or move the paragraph under the logos.

#### N7 (Low). The "Works with" count is said three times
The hero says "and 18 more", the facts row says "24 sources", and Connectors says "See all 24 connectors". Pick one place for the number. The facts row is the best home; the hero link can then say "and more".

#### N8 (Low). Copy repetition is unchanged in count
With all FAQ answers expanded (713 words), the counts are: "every" ×10, "read-only" ×4, "snapshot" ×3, "machine" ×4, "rows it came from / cites" ×4, "check/checked" ×9.
- Stage 02 and FAQ 2 are near-verbatim ("…works on that copy. Your source is never written to.", `LandingPath.tsx:16` vs `LandingView.tsx:71`).
- Stage 04, trust row 3 and FAQ 3 all say "every figure … matched … rows it came from".
- "Runs on your machine" appears in the facts sentence, the CTA, FAQ 1 and the footer line.

Give each claim one home: stage 02 owns read-only, the facts row owns "your machine", and "Checked before you read it" owns matching. Rewrite the duplicates to add information instead.

---

## 4. What is genuinely good now (keep it)

1. **The centrepiece is solid at every size.** No speckle at 1440 or 1920, and the same density from 320px to 1920px (2x close-ups). Combined with the removed ruling, the first screen finally looks finished.
2. **The fold is designed at the common sizes.** There is a constant 51px under the row from 1440x900 to 1536x864, and 111px at 1920x1080. The maths in the comment (`LandingCloud.tsx:384–386`) matches the measurement exactly.
3. **The proof exists and is correct.** Every figure in the working ties out against `expected_answers.json` and the raw CSVs, including the duplicate and the cancelled order. It is rare for a landing page to show a number you can actually reproduce.
4. **An honest facts row.** Two counted numbers and a plain promise in the display face. The rules align on every phone width (measured). This lockup is better than most marketing stat strips.
5. **Motion discipline.** 0 rAF/s idle, 0 with a parked mouse, 0 two seconds after the path settles, and the path resumes from where it was. Reduced motion is still complete.
6. **Dark mode.** A raised CTA tile with a single light primary button; brand tiles that sit on the panel colour instead of glowing.
7. **A calmer page.** 4 fewer rules, 4 fewer tracked labels, one band of colour, and sticky headings that give the left column a job. The top half (hero → facts → band) now has a real change of pace.
8. **The top bar** is balanced, never shows content above itself, and keeps the active-section tint. Keyboard focus never lands under it.
9. **Copy** is plainer where it mattered: "The AI can't invent a calculation", "favour cost, speed or quality", and the AI-key requirement stated in the CTA and beside the providers.

---

## 5. Scorecard

| | High | Medium | Low |
|---|---|---|---|
| Round 1 (open) | 3 | 9 | 11 |
| Round 2 (open) | **0** | **4**: R1 fold band, R2 ghosted answer, R3 working at 1024, N1 proof underweighted | **22**: M1 theme glyph, M3 button (with N3), M4 sameness, M6 copy (with N8), MySQL mark, resize reseed, L1–L9, R4, R5, N2, N4, N5, N6, N7 |

**Overall:** the page has moved from "strong idea with visible bugs" to "polished page with a soft spot". Everything that looked broken is gone. What is left is making the new proof as confident as the headline promises: shown in full, at a readable size, at every width and at every scroll position.

## Suggested order of work
1. R2 (time-driven stream or no dimming of the answer), then R3 and N1 together: one answer block that is a legible ledger with a total line, laid out on its own row below `xl`.
2. R1: lower the floor and add a short-window guard for the "Works with" row.
3. R4 and R5 (small CSS), then M3/N3 (inline the figure's button into the caption).
4. N2 (one dot pitch with jitter), N8 and N7 (copy de-duplication), then the carried-over Lows (L1 balance titles, L4 chip labels, L3 link target, L8 scrim).
