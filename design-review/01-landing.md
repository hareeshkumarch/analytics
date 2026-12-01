# Landing page (`/`) — design review

Reviewer scope: `frontend/src/app/page.tsx`, `frontend/src/features/landing/*`, the "Landing page" and "Motion" entries of `docs/design.md`.
Evidence: all 19 `landing-*` screenshots in `design-review/shots/`, plus extra captures I took against the running build (1024x768, 1366x768, 1536x864, 1920x1080, 2x close-ups, mid-animation frames, Product menu, chip/fees state, scattered state, pointer turn, scroll positions, FAQ open, dark CTA, phone 320/360/390). I also measured DOM geometry and counted `requestAnimationFrame` callbacks per second to check the motion code.
Extra captures are in `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/landing-review/out/`. They are referred to below as `extra/<name>.png`.

---

## Verdict in one paragraph

The hero idea is strong: a serif headline with an italic promise, the app's own question box, example questions that drive a figure made of dots, and real checked numbers. The typography, the restraint and the accessibility work are well above template quality. Three things on the first screen let it down, and all three look like bugs rather than taste:

- At 1440px and wider, the centrepiece ₹3,000 renders as an eroded speckle.
- The "Works with" row is sliced in half by the fold on the most common desktop and laptop sizes.
- Once you scroll, page content shows through a 12px transparent strip above the floating top bar.

Below the fold the page is tidy but monotonous. Six sections in a row use the same formula: tracked eyebrow, light 40px serif title, hairline-ruled list. That gives about 25 horizontal rules and 12 tracked-caps labels. The modules are the stock landing set (stat strip with "1" and "0", 01–04 steps, heading-left/list-right three times, plus-icon FAQ, black CTA band, three-column footer). That set is what makes the page read as "generated". The page also never shows what "check every number" looks like, which is the one thing a sceptical, non-technical buyer most needs to see.

---

## Findings, ranked

### HIGH

#### H1. The ₹3,000 centrepiece is eroded at 1440px and wider: it looks like a rendering glitch
- **What I see:** On 1440x900 the strokes of "₹3,000" are broken and moth-eaten. The ₹'s bars are ragged, the "3" has gaps, the zeros look like dotted rings with holes. At 1280x720 and on phones the same figure is crisp and solid. So the biggest, most common desktop gets the worst figure. "₹100" (fewer, narrower glyphs) is denser and reads fine, which shows the problem is density, not the concept.
- **Screenshots:** `landing-firstscreen-desktop.png`, `landing-full-desktop-part01.png`, `landing-firstscreen-desktop-dark.png`, `landing-tablet.png`, `extra/fig-2x.png` (2x close-up, settled after 4.5s), `extra/first-1920.png`, `extra/first-1024.png`. Compare the crisp `landing-firstscreen-laptop.png`, `extra/first-1366.png` and `extra/fees.png`.
- **Cause:** `LandingCloud.tsx:56` caps the dots at 2600. `:82–85` lets the glyph grow to 220px. `:93–94` samples the glyph on a fixed 3px grid, so the candidate spots grow with size². `:99` places only `0.82 × dots` of them. At 1200x360 (1440x900) the glyph has far more 3px spots than there are dots, so they are filled at random and the strokes break up. Dot size (`:164`, 2.1px) also does not grow with the glyph.
- **Fix:** Make the sampling step follow the glyph instead of being fixed: `step = Math.max(3, Math.round(size / 70))`. Draw placed dots at about `step * 0.75` so strokes read solid. Then cap so that `available ≈ wanted`. Raising the 2600 cap is not enough on its own. Also check it at 1920x1080, where the canvas reaches its 420px maximum.

#### H2. The "Works with" row is cut in half at the fold on 1440x900, 1366x768 and 1024x768
- **What I see:** The row's logos and labels are cropped by the bottom edge of the window (measured: row at y 878–910 in a 900px window). Half-logos at the fold look unfinished. On 1366x768 (a very common laptop size) and 1024x768 it is cut the same way.
- **Screenshots:** `landing-firstscreen-desktop.png` (bottom edge), `landing-firstscreen-desktop-dark.png`, `extra/first-1366.png`, `extra/first-1024.png`. 1920x1080 (`extra/first-1920.png`) and 1280x720 (`landing-firstscreen-laptop.png`) are fine.
- **Cause:** `LandingCloud.tsx:378`: `lg:h-[clamp(220px,calc(100svh_-_540px),420px)]`. The 540px allowance covers the hero and caption but not the "Works with" row and its 32px top padding (`LandingView.tsx:463`). So the row lands exactly on the fold whenever the clamp is not at its minimum.
- **Fix:** Either fit it: use `calc(100svh - 612px)` (verify at 1366x768, 1440x900 and 1536x864). Or push it clearly below with a deliberate gap. Never let it sit on the edge. Fitting it is better, because it is the only proof-of-integration on the first screen.

#### H3. Page content scrolls visibly above the "sticky" top bar
- **What I see:** Once you scroll, the boxed bar floats 12px below the top of the window, and the strip above it is transparent. Figure dots, the How-it-works line and its motes, and body text ("Files, databases, warehouses…") slide through that strip, cut off at the top of the window. It looks like a layering bug.
- **Screenshots:** `landing-full-desktop-part02.png` (connector logos above the bar), `part03` (text peeking above and behind it), `part04`, `part05`, the dark equivalents, `extra/scroll-combo.png` (three scroll positions).
- **Cause:** `LandingView.tsx:307`: `<header className="sticky top-0 z-40 h-[70px] pt-3">` has no background. Only the inner box (`:313–314`) is painted.
- **Fix:** The quickest fix is to paint the header strip with `bg-canvas` and keep the box inside it. Better, and what `docs/design.md:88` actually specifies: drop the floating box and render the bar between two full-width hairlines, flush to the top (see M1).

### MEDIUM

#### M1. Top bar: the centred logo with split links reads as lopsided, and the box contradicts the design doc
- **What I see:**
  - The links hug the logo (measured: the group spans x 307–954 inside a 120–1320 box). The left 190px of the box is empty, while the right end holds the theme icon and "Open app". So one end is anchored and the other is blank, as if something is missing.
  - The centred-logo/split-nav pattern belongs to fashion and editorial sites. On a product site it makes "Product" and "FAQ" read as a second group, separated from the sections by the logo.
  - The box is 4-sided with a shadow when scrolled. `docs/design.md:88` says the bar "sits between two hairlines rather than in a box". The code comment (`LandingView.tsx:274`) says "inside a hairline frame". Doc and build disagree.
  - The theme control is a 16px grey **monitor** glyph (the "System" state) that cycles through three states (`ThemeToggle.tsx:33–45`). On a marketing page a monitor icon does not read as "theme".
- **Screenshots:** `landing-firstscreen-desktop.png`, `landing-firstscreen-laptop.png`, `extra/first-1920.png`, `extra/product-menu.png`.
- **Fix:** Pick one and make the doc match.
  - Option (a), the conventional layout: logo at the left edge, the four section links centred, Product, theme and Open app at the right.
  - Option (b), keep the centred logo but anchor both ends: section links start at the left edge (`justify-start` on `LandingView.tsx:318`), and Product/FAQ end just before the actions.
  - Either way, use the two-hairline full-bleed treatment from the doc (this also fixes H3).
  - Show the theme control as a sun/moon pair, or hide it behind a small menu, rather than a cycling monitor glyph.

#### M2. The hero's "ledger ruling" strikes through the eyebrow and crosses the headline
- **What I see:** Faint rules every 40px start at the top of the section, without regard to the text. One runs through the middle of "EVIDENCE-BACKED ANALYTICS" (rule at y 109, eyebrow at y 102–120), so it reads as strikethrough text. Two more cross the 64px headline near the top of the x-height (y 149) and near the baseline (y 189). Ledger paper is convincing only when the writing sits on the lines. Here it looks like misregistration.
- **Screenshots:** `landing-firstscreen-desktop.png` (zoom on eyebrow and headline), `extra/hero-2x.png`, `extra/eyebrow-zoom.png`. Dark: visible but fainter.
- **Cause:** `globals.css:138–143` (`.bg-ledger-lines`, 40px period, first line at 39px) on `LandingView.tsx:433`.
- **Fix:** Offset the pattern so a rule sits exactly on the headline baseline and one sits under the eyebrow. Use the h1 line-height as the period, set with a `background-position` that is computed or tuned per breakpoint. Or drop the ruling: the italic already carries the editorial tone.

#### M3. The figure's hint and "Scatter into rows" button sit 1200px apart, and the button's words don't match what happens
- **What I see:** Everything in the hero is centred in a 680px column. The hint ("Move the pointer to turn the dots. Click to scatter them.") is pinned to the container's far left edge and the button to its far right (x 120 and 1320), so they look like stray UI. Clicking "Scatter into rows" turns the figure into a 3D ellipsoid blob, not rows (`extra/scattered.png`). The caption under it still names the answer ("Net sales in October, after refunds.") while nothing is shown (also during the first ~500ms, `extra/anim-grid.png`). Spelling out how to play with the drawing ("Move the pointer to turn the dots") makes a premium piece read like a demo toy.
- **Screenshots:** `landing-firstscreen-desktop.png`, `landing-firstscreen-laptop.png`, `extra/first-1920.png` (even further apart), `extra/scattered.png`, `extra/anim-grid.png`.
- **Source:** `LandingCloud.tsx:382–389` (hint and button), `:391–394` (caption).
- **Fix:**
  - Merge the hint and button into the centred caption line: "**Net sales in October, after refunds.** Each dot is a row of data. [Show the rows]". Use a text button that toggles to "Show the answer".
  - Show the pointer hint only on first hover, or drop it: the cursor and the reaction teach it.
  - If "rows" stays in the copy, make the scattered state actually settle into a loose grid of rows. That would be a lovely payoff and literally "the rows it came from".

#### M4. Below the fold: one formula repeated six times, with about 25 hairlines and 12 tracked-caps labels
- **What I see:**
  - Every section after the hero is a tracked eyebrow, then a light 40px serif title, then hairline-separated rows.
  - Each is fenced by a full-bleed rule, then ruled again inside: fact rules, 6 trust-list rules, a connectors divider, 7 FAQ rules.
  - I counted 25 horizontal rules wider than 200px, and 12 uppercase tracked labels (including 01–04 and ANSWER).
  - Padding is the same 80px everywhere, and the background never changes until the CTA band.
  - "Why trust it", "Connectors" and "Questions" share the identical heading-left (4fr) / list-right (7fr) layout. The left column sits empty for 400–450px under short headings (`landing-full-desktop-part03.png`, `part04`).
  - Result: a well-set document, not a page with peaks.
- **Screenshots:** `landing-full-desktop.png`, `landing-full-desktop-dark.png`, `landing-full-desktop-part02..05.png`.
- **Source:** `sectionCls` `LandingView.tsx:103` (border-t + py-20 on every section), `eyebrow` `:100`, the shared grid at `:507`, `:533`, `:577`.
- **Fix:** Pick two or three of these:
  1. Remove the full-bleed `border-t` from `sectionCls` and let spacing separate sections. Keep rules only inside lists.
  2. Give one section a different surface, for example How it works on `bg-panel`, full-bleed.
  3. Make the left headings `lg:sticky lg:top-24` so the empty column has a purpose.
  4. Drop eyebrows that repeat the title ("Questions" above "Asked before the first question").
  5. Vary the scale: one section with a 20–22px lead paragraph. The type jumps from 15px body straight to 40px titles.

#### M5. The page never shows what "check every number" looks like, which is the main trust gap for a non-technical buyer
- **What I see:** The promise is evidence, but the visitor sees no evidence. No example of a cited figure, no source rows, no "checks passed" line. The doc rules out replaying app screens (`docs/design.md:94`). That is sensible, but nothing replaces them, so "Why trust it" is five paragraphs of assertion.
- **Fix (without replaying screens):** Tie it to the centrepiece. When the dots gather into ₹3,000, show a small typeset "working" under the caption: 3–4 source rows (order id, amount, refund) and a sum line equal to ₹3,000, plus "✓ matches the rows". Or put the same "evidence strip" in How-it-works stage 04. That turns the dot metaphor into proof and is the most persuasive single change on the page.

#### M6. Copy: repetitive, a little jargon, and the bring-your-own-key requirement is buried
- **Repetition (rendered text):**
  - "every" ×10.
  - "read-only" ×4, plus "snapshot" ×3.
  - "machine" ×4.
  - "rows it came from" ×3.
  - "Read-only copy" is the subject of fact 4, stage 02, trust row 2, the connectors intro and FAQ 2. The page feels longer than its 740 words.
- **Category error:** "Why trust it" includes "Answers that stay current" and "Costs you can see". Those are features, not reasons to trust a number (`LandingView.tsx:69–73`).
- **Jargon for the stated audience:**
  - "No SQL from the model" (`:64`).
  - "query results it cites" (`:67`).
  - "routing presets" (`:85`), and "Model keys and routing" in the Product menu (`:31`).
  - Stage 03 ends "Answers use those definitions **first**" (LandingPath.tsx:19), which invites "and then what?".
- **Buried requirement:** A non-technical buyer has to bring an API key from an AI provider. That appears only in a 13px grey line inside the *Connectors* section ("Add a key in Settings", `:562`) and in the FAQ.
- **Naming:** The nav says "FAQ", the section eyebrow says "Questions" (`:579`). The "Connectors" section also hosts AI providers.
- **Fix:**
  - Cut each repeated claim to one home.
  - Rename trust row 2 to something like "The AI can't change your data or invent a calculation".
  - Move "You'll need a key from OpenAI, Anthropic, Gemini… (you pay them directly)" into How-it-works stage 01 or a short "What you need" line under the CTA.
  - Use "FAQ" or "Questions" consistently.

#### M7. Stat strip: "1 machine" / "0 writes" read as template filler, and on phones the rules don't line up
- **What I see:** "24 sources" and "7 providers" are real numbers. "1 machine it runs on, your own" (awkward) and "0 writes to your data, ever" are the stat-strip trope of AI-made pages, and the "1" counts up from 0. On a 390px phone the top rules within each row are offset by 18px (measured dd tops 1127 vs 1109 and 1254 vs 1272), because labels wrap to different line counts and the item is `flex-col-reverse`.
- **Screenshots:** `landing-full-desktop-part02.png`, `landing-full-phone.png` (facts area), `extra/phone-facts.png`.
- **Source:** `LandingView.tsx:53–58` (FACTS), `:483–486` (`flex flex-col-reverse`, rule on the `dd`).
- **Fix:** Replace the last two with real numbers (for example the number of checks per answer, or "3 example questions you can verify with sample data"). Or turn them into one sentence ("Runs on your machine. Never writes to your data."). For alignment, put the rule on the grid cell (`border-t` on the Reveal wrapper) and render `dd` then `dt` in normal order, so rules always sit on one line.

#### M8. "How it works": stages look disabled at normal reading positions
- **What I see:** Stage headings are greyed and the answer figure is at 30% opacity until the scroll-driven stream reaches them. With the path at 55% of the window height (a normal reading position), stage 04 is still grey after 3s (measured `rgb(103,102,98)`), and the ₹3,000 answer is faded (`extra/how--300.png`). When you arrive via the nav link the answer lights about 1.5s after you land (`extra/how-0.png`). Greyed headings read as "unavailable".
- **Source:** `LandingPath.tsx:263` (progress reaches 1 only after the whole path passes 75% of the window plus 10% more), `:163` (0.08/frame easing, asymptotic, so the last marker needs ~90 frames), `:306/:309/:325` (dimmed styles).
- **Fix:** Finish the stream by the time the path top reaches about 60% of the window. Snap `reach` to 1 when within 0.01. Dim with opacity 0.55 on the whole stage rather than recolouring headings to the "secondary" token.

#### M9. Dark mode: the final CTA loses its weight, and brand tiles become the brightest thing on the page
- **What I see:**
  - In dark mode the CTA band becomes `#1F1E1C` on `#191816` with a hairline: an empty-looking card, the least emphatic block on the page (`landing-full-desktop-dark-part05.png`, `extra/dark-cta.png`). The doc's reasoning for avoiding a near-white slab is right, but this overcorrects.
  - The white logo tiles (PostgreSQL, MySQL, BigQuery, Google Sheets, GitHub, Gemini, Anthropic) glow like stickers on the dark canvas (`landing-full-desktop-dark-part03.png`, `part04`, `landing-firstscreen-desktop-dark.png`).
  - The MySQL tile's tiny "MySQL" wordmark is illegible at 16px in both themes (`extra/works-light.png`).
- **Source:** `LandingView.tsx:603` (`dark:bg-surface … dark:ring-border`), `components/ConnectorLogo.tsx:176–177` (brand `bg` used as-is in both themes).
- **Fix:**
  - Use `dark:bg-popover` (#302E2B) with `ring-ink/15`, plus a faint pattern or the dot texture, for the CTA.
  - Give white-background brand tiles a dark variant (transparent tile, coloured mark), or set them at 85% brightness in dark mode.
  - Use the MySQL dolphin glyph instead of the text mark.

### LOW

| # | Finding | Evidence | Source | Fix |
|---|---|---|---|---|
| L1 | Section-title widows and awkward breaks: "Asked before the first / **question**", "From raw tables to **an** / answer you can check", and on tablet "…take a number on / **faith**". | `landing-full-desktop-part02/04.png`, `landing-tablet.png` | `sectionTitle` `LandingView.tsx:101`; `max-w-[18ch]` `:497`, `max-w-[16ch]` `:536` | Add `[text-wrap:balance]` to `sectionTitle` and drop the `ch` caps. |
| L2 | Grid near-misses: facts columns at x 736/1044, footer at 720/1040 (4px off reads as a mistake), trust split at 597, path at 373/626/879/1132. Only the left edge is shared. | `landing-full-desktop.png` | footer grid `LandingView.tsx:628` | Put the footer on the same 4fr/7fr split as the sections above (links start at x 597), or on the 4-column fact grid. |
| L3 | "and 18 more" (hero) jumps to `#connectors`, which shows only 12 names and another "See all 24" button. The promise of 18 more isn't kept on arrival. | `landing-firstscreen-desktop.png`, `part03` | `LandingView.tsx:472–474` | Link straight to the `/data` catalog, or say "See all 24". |
| L4 | Example chips wrap leaving "Confirmed payouts" alone on a second line (360/390px). At 320 the first line holds only "Try" and one chip. | `landing-full-phone.png`, `landing-menu-phone.png`, `extra/phone320.png` | `LandingAsk.tsx:80–95`, labels in `figures.ts` | Shorter labels ("Net sales", "Fees", "Payouts"), or hide "Try" below `sm`. |
| L5 | Typing your own question keeps "₹3,000 — Net sales in October, after refunds" on screen, implying that is the answer to what you typed. | try it at 1440 | `LandingAsk.tsx:60–64` (stir only) | When the box holds a non-example question, scatter the figure and show "Ask to see the answer" in the caption. |
| L6 | Long measure: 15px body at ~720px wide in the trust and FAQ columns, roughly 95–100 characters per line. The tablet path text runs ~730px. | `part03`, `extra/faq-open.png`, `landing-tablet.png` | `LandingView.tsx:522`, `:592`; `LandingPath.tsx:312` | `max-w-[62ch]` on these paragraphs, or 16px. |
| L7 | Phone and tablet path: at the start of the scroll the motes pile up on marker 01 as a dark blot. Further down, the vertical stream reads as a jittery dotted line beside full-width text. | `extra/phone-facts.png`, `landing-tablet.png`, `landing-full-phone.png` | `LandingPath.tsx:148–158` | Below `lg` use fewer motes (~60) and lower lane spread, and fade the motes until reach > 0.15. |
| L8 | The phone menu sheet has no scrim, so it reads as part of the page (the figure shows right under it). Otherwise it is good. | `landing-menu-phone.png` | `LandingView.tsx:362–401` | Add a `bg-canvas/70` backdrop behind the sheet. |
| L9 | The footer is thin for a local tool asking for trust: no version, licence, source/docs link or copyright. The bottom line repeats "Runs on your machine" a fourth time. | `part05` | `LandingView.tsx:663–665` | Version, licence, GitHub/docs link, changelog. |
| L10 | The hero button label flips "Gather the answer" → "Scatter into rows" about 0.5s after load, before the dots visibly gather. | `extra/anim-grid.png` (250ms vs 700ms frames) | `LandingCloud.tsx:357–365`, `:388` | Set the label from the dots' actual state, or hide the button until the first gather completes. |
| L11 | The doc says the first screen has "headline and **'Ask a question'** in place by 0.7s", but the hero button is "Ask" (the CTA band's button is "Ask a question"). | — | `docs/design.md:95` | Doc wording. |

---

## Motion and performance (code read and measured)

What I measured (1440x900, Chromium, rAF callbacks per second):

| Situation | rAF/s | Judgement |
|---|---|---|
| Hero idle, pointer away | ~3 (other code) | Good: the cloud loop stops when settled (`LandingCloud.tsx:177`). |
| Pointer **resting still** over the cloud | **60** | Wasteful: the loop never stops while the pointer is over it, even when nothing moves (`:177`, `\|\| pointer.on`). The cloud covers the centre of the first screen, so a parked mouse is common. Fix: drop `pointer.on` from the keep-alive condition. `onMove` already restarts the loop. |
| Wheel-scrolled away with the pointer still over where the cloud was | 0 | OK: Chromium fired `pointerleave`. There is no IntersectionObserver gate on the cloud, though. Add one as insurance for keyboard and programmatic scrolls (`jumpTo`). |
| How-it-works in view | 61 | The path loop runs for as long as the section is on screen, even after the stream has fully arrived (`LandingPath.tsx:166`). It is cheap (200 rects), but it is perpetual ambient motion, at odds with "after that … only moves when touched" (`docs/design.md:95`). Consider pausing a few seconds after `reach` hits 1, or slowing the motes. |
| Page bottom | 0 | Good: the path loop is gated by an IntersectionObserver. |

Other notes:
- **Cost per frame** is fine: up to 2600 `fillRect` calls on a ≤2x-DPR canvas. `place()` rasterises the glyph off screen only when the text changes.
- **Resize reseeds everything** (`LandingCloud.tsx:202–218`): during a window drag, or on rotation, the figure explodes and regathers on every ResizeObserver tick. Debounce, and keep the dot positions when only the width changes slightly.
- **Reduced motion is handled thoroughly**, and this is the best-engineered part of the page:
  - a global CSS kill switch;
  - the cloud drawn settled and gathered, with pointer ignored;
  - the path drawn complete;
  - `Reveal` and `Counted` only arm below the fold, so nothing is hidden without JS and nothing flickers;
  - `jumpTo` and the logo use `auto` scrolling.
- **Entrance timing meets the doc:** the headline and question box are in place by about 0.7s (frames at 250/700ms in `extra/anim-grid.png`). The 1400ms ledger wipe is the only long CSS move, and it sits behind the text.

---

## Responsive and dark mode summary

- **No horizontal overflow** at 320, 360 or 390px (`scrollWidth == innerWidth` measured). The headline scales so each line fits: 32px at 320 (both lines 280px), 37px at 390. Chips and footer links grow to 44px on coarse pointers (chips measured 44px tall). Good.
- **Tablet (834):**
  - The bar folds into logo, theme, Open app and menu: good.
  - The headline sits on two lines at 72px: good.
  - The "Works with" row wraps, leaving HubSpot and "and 18 more" orphaned.
  - The How-it-works single column leaves the right half empty; a 2x2 stage grid at `md` would use the width.
  - The CTA band stacks its buttons under the copy with an empty right half (`landing-tablet.png`).
- **Dark mode:** token parity is good (ink/canvas inversion, hairlines, the composer and chips all hold). The weak points are M9 (CTA band, white logo tiles) and a hero ruling that is barely visible (harmless).

---

## What is genuinely great (keep it)

1. **The headline.** Newsreader at a light 360 weight, upright "Ask your data." and italic "Check every number." on one line from 1024px. Tight tracking, clean descenders even with the line-up animation's overflow clipping (`extra/hero-2x.png`). Loading the italic only on this page (`app/page.tsx:13–19`) is a thoughtful touch.
2. **The hero's way in is the product's own composer.** Same shadow and focus ring (`extra/focus.png`). Example chips fill the box and invert when active. Enter opens `/ask?q=…` pre-filled but not sent. It is honest, low-commitment and on-brand.
3. **Real, checkable numbers.** The figures come from the sample data's checked answers (`figures.ts`), and the facts are counted from the code. Integrity like this is rare on landing pages, and the page should say so out loud (see M5).
4. **The concept of the dot cloud:** "each dot is a row; together they make the answer" is a memorable, product-true metaphor. When dense enough (1280x720, 1366x768, phones, "₹100") it looks premium, not gimmicky. Fix H1 and M3 and it is a signature piece.
5. **Restraint and palette:** warm neutrals, near-black CTAs, no gradient blobs or glassy cards, consistent hairline language, a heavier ink rule on the fact numbers as a deliberate accent.
6. **The Product menu** (`extra/product-menu.png`): real links with one-line explanations and icons, correct dismissal, focus returned to the button on Escape. **The phone menu** (`landing-menu-phone.png`): grouped, 44px rows, clean.
7. **Accessibility engineering:** native `<details>` FAQ, sr-only status announcements only after a user action, a hidden canvas with a textual caption, `aria-current="location"` on the active section link, scroll-margin for the sticky bar, and the reduced-motion handling described above.
8. **Performance discipline:** both canvases stop when settled or offscreen (apart from the resting-pointer case), and nothing animates layout properties.

---

## Suggested order of work

1. H1 (figure density), H2 (fold maths), H3 (header strip): small code changes, large first-impression gain.
2. M3 (centre the caption and control, fix the "rows" wording) and M2 (ruling registration, or remove it).
3. M1 (decide the bar layout and update `docs/design.md` to match).
4. M5 (evidence strip) together with M6 (copy de-duplication, key requirement up front).
5. M4 and M7 (break the section monotony, real facts), then M8, M9 and the Low items.
