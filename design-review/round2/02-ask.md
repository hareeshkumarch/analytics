# 02 — Ask (`/ask`), round 2

Scope: the Ask screen in every state (setup, ready, typing, working, needs input, answer, partial, failed, evidence sheet, More menu, history) at 1920, 1440, 1280, 1024, tablet 834 and phone 390, light and dark. I compared against the round-1 report (`design-review/02-ask.md`, 19 items) and checked each item against the current screenshots, the code (`git diff 4488d7c..HEAD`) and, where it can be measured, a DOM measurement.

Evidence:
- Current build: `round2/shots/ask-*.png`.
- My extra screenshots (same mock, plus mocked states): `round2/shots/ask-extra/r2-*.png`. The mocked states are a clarification (`awaiting_input`), a live run, answers that start with a heading, a list, a table or a long paragraph, a 9-column table, `insufficient_data` and `answered` outcomes, setup/timeout/budget failures, and 40 extra history items.
- Scripts: `/tmp/claude-0/-home-user-analytics/d94a76f9-9b88-5eda-9667-f8cbc8f390c5/scratchpad/ask-r2/` (`lib.js`, `shots.js`, `measure.js`, `measure2.js`, `focus.js`, `misc.js`).

---

## Verdict

The trust fixes are real, and the page now holds together structurally:
- The answer leads with its sentence.
- The badge is read first.
- The thread is centred beside a proper full-height rail.
- The clarification has one place to type.
- Touch targets are 44px.
- Keyboard focus never hides behind the docked box. I measured about 70 Tab and Shift+Tab stops at three sizes and none were hidden.

What's left falls into three groups:
1. **The new lead style is too blunt.** It styles the whole first paragraph, not the first sentence, so a realistic one-paragraph answer becomes a 5-line block of 17px ink. Answers that open with a heading lose the lead entirely.
2. **Half of the "one place to type" fix is missing.** Under a working or failed answer, the docked box is still the new-question box. That box starts an unrelated conversation, and on a phone it is 228px tall.
3. **Untouched items.** Charts, wide tables, the evidence sheet, limitations, history density and the composer's controls are exactly as in round 1. Wide tables still look broken.

The 68ch cap doesn't produce a 68-character line: it measures 87–91 characters.

---

## 1. Regressions and new issues (most important first)

| # | Sev | Finding | Shots |
|---|---|---|---|
| R1 | **Medium** | The lead style covers the whole first paragraph, not "the first sentence": long first paragraphs become a 17px ink block | r2-longlead-desktop, r2-longlead-phone |
| R2 | **Medium** | Answers that start with a heading lose the lead; the heading becomes the biggest text and the key figure drops to grey 15px body | r2-heading-desktop, r2-list-desktop |
| R3 | **Medium** | The docked box still floats mid-page in short threads, now also on phones, where the clarification reply and failure reply live | r2-clarify-phone, r2-failed-phone, ask-failed-desktop |
| R4 | **Medium** | Clarification reply box: doesn't grow with the text (a 2-sentence reply is hidden in one line) and isn't focused on arrival | r2-clarify-desktop (measured) |
| R5 | Low | Trust semantics: "✓ 0 of 1 checks passed" uses a check mark for zero passes; "Pin to Dashboard" is offered for `insufficient_data` and small-talk answers that carry no badge | ask-partial-desktop, r2-insufficient-desktop, r2-answered-desktop |
| R6 | Low | Setup failures: amber card under a red "Failed" pill and a red history dot. The budget failure suggests "Try Quick mode" but only offers "Open Settings" | r2-setupfail-desktop, r2-budget-desktop |
| R7 | Low | History rail: filter chips now overflow by 8px with two-digit counts (rail content shrank 248 → 239px); the list stops at a magic height, leaving 84px empty under "Load older questions" | r2-many-desktop, r2-many-laptop |
| R8 | Low | Small typographic misses in the lead and tables: an orphaned last word ("with."), two-column tables stretched to 760px with label and amount ~600px apart | ask-partial-desktop, ask-answer-desktop |

### R1. Medium — "Leads with its first sentence" actually styles the whole first paragraph
**What I see.** The rule is `.answer-lead > div > p:first-child { font-size: 17px; color: ink }`. With the mock's one-sentence openers (`ask-answer-desktop`) it works well. But a typical model answer is one paragraph of several sentences.
- In `r2-longlead-desktop`, all five lines (85–96 characters each, measured) are 17px ink. The "lead" is now just large body text, and the eye has nowhere to land.
- On a phone (`r2-longlead-phone`) the same paragraph runs to 10 lines at 17px before the table starts.

The commit message promises the *sentence* leads. The CSS can't do that.

**Source.** `app/globals.css:209-216`; `AskThreadTurn.tsx:347`.

**Fix.**
- Split the lead out in code. In `SafeMarkdown`, take a `lead` prop. If the first block is a paragraph, cut it at the first sentence end (`. `, `? ` or `! ` that is outside a citation and not inside a number) and render that sentence as its own `<p data-lead>`. The rest of the paragraph follows at 15px.
- Fallback: apply the lead style only when the first paragraph is ≤ ~180 characters, and otherwise render it as normal body.

### R2. Medium — Answers that start with a heading, list or table lose the lead
**What I see.**
- `r2-heading-desktop`: the answer starts `## October at a glance`. That heading is now the largest text (19px semibold). The sentence that answers the question ("Net sales were **₹3,000** after refunds [1][2]") renders as ordinary 15px grey body (`#57534E`, measured).
- `r2-list-desktop` and `r2-table-desktop` have no lead at all. That's acceptable, but it means the hierarchy depends on how the model happened to format its answer.

**Source.** Same selector: `:first-child` only matches when the paragraph is the first block. `SafeMarkdown.tsx:396-403` heading sizes.

**Fix.**
- Treat the first paragraph that follows a leading heading as the lead too (`.answer-lead > div > :is(h1,h2,h3):first-child + p`).
- Render a leading H1/H2 inside an answer at H4 size (15px semibold), since the answer already has a question above it as its title.

### R3. Medium — The docked box is not docked on short threads (now on phones too)
**What I see.** `sticky bottom-…` only pins once the thread is taller than the viewport. In short threads the box sits right under the answer, with empty canvas below:
- `r2-clarify-phone`: the reply box ends at y=633, about 150px above the tab bar.
- `r2-failed-phone`: the box sits at y≈560.
- Desktop: `ask-failed-desktop` (box at y=352 of 900), `r2-clarify-desktop` (y=373), `ask-partial-desktop`.

This was a Low polish note in round 1 (#19). It matters more now because the clarification reply, the main new interaction, lives in that box. On a phone it reads as a form in the middle of the page rather than a reply bar.

**Source.** `AskView.tsx:928-936` (thread column, no min height when `active`); dock `:1067-1069`.

**Fix.** When `active`, make the column `flex min-h-[calc(100dvh-…)] flex-col`, and give the dock `mt-auto`. That is the same viewport math the start screen already uses at `:935`.

### R4. Medium — The clarification reply box is a fixed one-line field
**What I see.** `ClarificationReply` has `rows={1}` and `resize-none`, and no auto-grow (`AskComposer` has one, at `:75-80`, but this component doesn't).
- I typed a realistic two-sentence reply. Desktop: the box stays 36px with 48px of content. Phone: 44px with 111px of content. Most of what the user typed is out of sight before they send it.
- It isn't focused when the thread opens (`document.activeElement` = BODY), so the "answer in the box below" step costs an extra tap.

**Source.** `AskComposer.tsx:255-294`.

**Fix.**
- Reuse the auto-grow effect (cap 200px).
- Focus the box when a thread becomes `awaiting_input`, but only on non-touch devices, so the phone keyboard doesn't pop up uninvited.
- Offer the options as quick-reply chips when the prompt names them (round-1 suggestion, still open).

### R5. Low — Check mark and Pin don't match the outcome
- `ask-partial-desktop`: "✓ 0 of 1 checks passed" puts a check icon next to zero passes. The icon is hard-coded (`AnswerVerification.tsx:46`). Use a neutral dot or info icon unless every check passed, and a check only for "all passed".
- `r2-insufficient-desktop` ("There isn't enough data…") and `r2-answered-desktop` (small talk) show no badge (the map still has only three outcomes, `AnswerVerification.tsx:10-14`), yet both offer **Pin to Dashboard**. Pinning a non-answer creates a dashboard card with no figure. Hide Pin for `insufficient_data` and `answered` (`AskThreadTurn.tsx:177`).

### R6. Low — Failure tones and actions disagree
- `r2-setupfail-desktop`: the card is amber "No AI provider is ready" with **Open Settings**, which is right. But the heading-line pill is still red **Failed**, and the history dot is red. Use a warn pill ("Needs setup") and an amber history dot for `next === "settings" | "data"`.
  Source: `AskThreadTurn.tsx:243-249`, `AskView.tsx:78-84`.
- `r2-budget-desktop`: "The run hit its spending limit. Try Quick mode or a narrower question, or raise the spending limit in Settings." The only button is **Open Settings**, which is the last of the three suggestions.
  Fix: make the first action "Ask again in Quick mode" (re-run with `mode: "quick"`), keep Settings as a text link, and drop "run" from the title ("This question hit the spending limit").
  Source: `askTypes.ts:173-179`, `AskThreadTurn.tsx:286-300`.

### R7. Low — History rail details introduced by the rail change
- **Chips overflow.** The rail's `px-5` reduced the content width from 248 to 239px. With two-digit counts (`All 46 · Done 45 · Running 0 · Failed 1`) the chip group overflows by 8px: scrollWidth 247 vs 239, and "Failed 1" ends at x=483 while the search box ends at 475 (`r2-many-desktop`). Three-digit counts will be worse.
  Fix: drop the zero-count "Running" chip (round-1 #17), or show counts only on the active chip.
- **Hard stop.** The list is capped at `max-h-[calc(100vh-17rem)]`, so it ends mid-row with no fade, and every height leaves 84px of empty rail below "Load older questions" (measured at 720, 900 and 1080).
  Fix: make the rail a flex column (`flex flex-col`) and the list `flex-1 min-h-0 overflow-y-auto`, so it fills the rail.
  Source: `AskView.tsx:854`, `:1123-1126`.
- **Good:** no scroll chaining. Wheeling the list to its end leaves the page where it was, and the outer rail never scrolls (aside scrollHeight = clientHeight).

### R8. Low — Typographic polish around the new lead
- **Orphan.** "…in the data to compare / **with.**" (`ask-partial-desktop`). Add `text-wrap: pretty` to the lead.
- **Table width.** Prose now stops at 643px, but a two-column table still spans 760px, so "Paid orders" and "₹6,500" sit ~600px apart (`ask-answer-desktop`). Let tables of ≤3 columns size to content (`w-auto min-w-[60%]`) and keep full width for wide ones.

---

## 2. Round-1 findings: verification

| # | R1 sev | Status | Evidence (short) |
|---|---|---|---|
| 1 | High | **Fixed** | No guessed figure. Lead sentence carries the bold figure and citations; partial answer no longer headlined with one customer's ₹3,000 |
| 2 | High | **Partly fixed** | Real reason shown; setup → amber + Open Settings/Data; but unrecognised "can't answer" messages are still red with **Retry question** |
| 3 | High | **Partly fixed** | Clarification: one docked reply box. Working and failed threads still dock the *new-question* box |
| 4 | High | **Not fixed** | 9-column table still wraps names to 4 lines and splits dates at the hyphen |
| 5 | Medium | **Partly fixed** | Badge on the heading line, visible on the laptop first screen; `answered`/`insufficient_data` still badge-less; copy and history dots unchanged |
| 6 | Medium | **Fixed** | Full-height rail flush to the sidebar; thread centred: 40/32, 96/88, 336/328px |
| 7 | Medium | **Partly fixed** | 15px body and a 68ch cap, but 68ch = 643px = **87–91 characters** per line |
| 8 | Medium | **Partly fixed** | Follow-up dock 2 rows, 148px (was 195); 44px controls on touch. New-question dock on phone still 228px with truncated dataset; citation chips 20×18 |
| 9 | Medium | **Not fixed** | Raw ISO dates, ₹2.25K ticks, missing 5 Oct, line chart, stacked footer links, lowercase "fee date", ₹25.00 |
| 10 | Medium | **Partly fixed** | Verification moved out of the bottom stack and Pin/More shown on every turn; still 6–7 bands and three routes to the same evidence |
| 11 | Medium | **Not fixed** | Evidence sheet unchanged apart from eyebrow token |
| 12 | Medium | **Not fixed** | Upload glyph, static dataset chip (hidden on phones only), "Prefer Balanced", "Enter to send" on touch tablets |
| 13 | Medium | **Partly fixed** | No layout jump on completion (lead streams at final size); step names still "Analyze/Reconcile/Review"; "1 rows" |
| 14 | Medium | **Not fixed** | Limitations: 12px, uppercase eyebrow, below the checks |
| 15 | Medium | **Partly fixed** | Single-question threads no longer auto-scroll. Multi-question threads still push the History row off-screen, and on phones tuck it under the sticky header |
| 16 | Low | **Fixed** | "Delete answer…" red in both themes; 44px rows on touch |
| 17 | Low | **Not fixed** | Green dot on every Done item, 68px rows, "Running 0", counts ignore search, "New question" on the start screen |
| 18 | Low | **Not fixed** | "1 rows"; uncited sources mixed with numbered ones |
| 19 | Low | **Partly fixed** | Older turns now show Pin/More (no orphan "Technical details"). Rest unchanged; the floating composer is escalated as R3 |

**Tally: 3 Fixed, 9 Partly fixed, 7 Not fixed, 0 No longer applies.**

### Details for each round-1 item

**#1 Headline figure: Fixed.**
- The 32px guessed figure is gone (`AskThreadTurn.tsx:343-349`; `headlineFigure` no longer imported).
- `ask-answer-desktop`: the answer opens "Net sales in October were **₹3,000** after refunds [1][2]." at 17px in ink (`rgb(17,17,17)`), then 15px body in `#57534E` (measured). The figure is read inside its own label sentence, with its citations next to it.
- `ask-partial-desktop` now opens "C003 refunded the most: **₹3,000** [1]. There is no earlier quarter…", which is honest about both halves of the question.
- **What's lost.** When scanning a long thread, figures no longer stand out from a distance. The bold 17px figure inside the lead is a fair trade, since Dashboard keeps the big figure.
- **New problems the fix created:** R1, R2, R8.

**#2 Failed answer: Partly fixed.**
- **Fixed parts.**
  - `ask-failed-desktop` now shows the server's own sentence as the body: "The data has no marketing channel column, so this can't be answered from Payments sample."
  - Setup problems are amber, with **Open Settings** / **Open Data** (`r2-setupfail-desktop`, `r2-budget-desktop`).
  - Timeouts are red with **Retry** and a useful hint (`r2-timeout-desktop`).
  - The raw text sits under "What the server said" in normal type instead of mono.
- **Not fixed.** Any message `friendlyError` doesn't recognise falls through to `next: "retry"` (`askTypes.ts:189`). In practice that's every "your data can't answer this", which is the most common failure. So the alarm-red card and a **Retry question** that will fail again are still the default (`ask-failed-desktop`, `r2-failed-dark`, `r2-failed-phone`). The red Failed pill, red card and red history dot are still triple-signalled.
- **Fix.**
  - Make the unrecognised default `next: null` with a neutral/warn card titled "This data can't answer that".
  - Add actions: "See what Payments sample contains" (Data › Columns) and "Ask differently" (focus the box).
  - Keep Retry for the explicit transient matches only.
- On phone, Retry sits beside the title and squeezes the message into a 5-line column (`r2-failed-phone`). Put the action under the text below 640px.

**#3 Box under a working, failed or needs-input thread: Partly fixed.**
- **Needs input: fixed.**
  - `r2-clarify-desktop` and `r2-clarify-phone` show one box, "Answer the question above…", with send labelled "Continue".
  - History shows "Needs your input" with an amber dot.
  - The prompt is still a saturated amber warning Notice, with an amber pill on the same line ("A detail is needed to continue"), although nothing is wrong (`AskThreadTurn.tsx:326-330`).
- **Working: not fixed.**
  - `r2-live-desktop` docks "Ask a question about your data…" with the dataset picker and "Quick: one focused answer · up to 2 min", under a *Deep* run that is still streaming.
  - Typing there starts an unrelated conversation (`AskView.tsx:1111-1113` falls back to `composer`).
- **Failed: not fixed.** It is the same new-question box (`ask-failed-desktop`). On phone it is 3 rows plus helper, **228px**, with "Payments s…" truncated (`r2-failed-phone`, measured).
- **Fix (as round 1).**
  - Working: the follow-up variant with `isWorking` (placeholder "Waiting for the current answer to finish…" already exists, `AskComposer.tsx:91-92`).
  - Failed: the follow-up variant, placeholder "Ask differently…".

**#4 Wide tables: Not fixed.**
- `r2-long-desktop`: each "C00n Acme Distribution Private Limited" wraps to 4 lines, and "2026-10-" / "01" still splits. The 9th column is clipped behind the fade.
- `r2-long-phone`: the customer column is ~80px wide, and 12 rows run past 1,700px.
- `SafeMarkdown.tsx:475` body cells still have no `whitespace-nowrap`. The phone "stacked tables" in 83f118c only apply to the Data page's `DataTable` (`.table-stack`), not to answer tables.
- Fix as round 1 (nowrap for numeric and date columns, `min-w-[14ch] max-w-[28ch]` for text, `w-max min-w-full` with sideways scroll). Or reuse the new `.table-stack` pattern for answer tables under 640px.

**#5 Verification placement and coverage: Partly fixed.**
- **Fixed: placement.** The badge sits on the meta line: y=92 in `ask-answer-laptop-viewport`, on the first laptop screen. The checks line below has no second badge.
- **Not fixed:**
  - `answered` and `insufficient_data` still render nothing (`r2-insufficient-desktop`, `r2-answered-desktop`; `AnswerVerification.tsx:10-14,26`).
  - "3 of 3 checks passed, 1 not reviewed" is unchanged.
  - History shows a green Done dot for the partly verified answer (`ask-partial-desktop` rail).
- On phones the badge wraps below the meta line to the left edge (`ask-answer-phone`). That's acceptable, but consider putting it first on the line below 640px so it doesn't jump sides between breakpoints.

**#6 Layout: Fixed.**
- The rail runs full height (x 216–496, 1px right hairline, sticky at y=0 while the page scrolls).
- The thread is centred in the remaining space. Measured gaps left/right of the thread: **40/32px at 1280, 96/88 at 1440, 336/328 at 1920** (`ask-answer-desktop`, `r2-wide-answer`, `r2-wide-failed`).
- Ask drops the 1480px cap (`AppShell.tsx:303`).
- At 1024 and 834 the rail correctly folds into the History button.

**#7 Measure: Partly fixed.**
- Body is 15px (`text-md`) with `max-w-[68ch]` on p/ul/ol (`SafeMarkdown.tsx:412`).
- But `ch` is the width of "0", which in Inter is much wider than an average letter. I measured a long paragraph with Range rects:
  - 15px body at **643px** gives **87, 91, 90** characters per line.
  - The 17px lead at **729px** gives the same 87–91 (`measure2.js`).
- That is better than 109 but still above the 60–75 range the round-1 fix aimed for.
- **Fix.** `max-w-[34em]` (≈510px at 15px, ≈70 characters). Or keep 68ch and say what you mean: ~52ch.

**#8 Phone and touch: Partly fixed.**
- **Follow-up dock.** Now 2 rows (textarea; Quick|Deep · Prefer · send) at **148px** (was 195). The dataset chip is hidden on phones (`ask-answer-phone`, `r2-phone-viewport-mid`).
- **Touch sizes.** With a coarse pointer, every control in `main` measured ≥44px except the citation chips at **20×18** (26×24 with their `after:` pad). That covers 39 controls on phone and tablet, plus menu rows 44, evidence Close/Copy SQL 44, and history search/chips 44.
- **Still open:**
  - The new-question dock in failed/working states is **228px** with a truncated dataset name (`r2-failed-phone`).
  - The question bubble is still `max-w-[560px]`, i.e. full width on phones (`AskThreadTurn.tsx:221`; `r2-longlead-phone`).
  - Citation chips are the product's key control and are a third of the touch size. Give them an invisible 44px hit area: `after:-inset-[13px]` under coarse pointers, which is safe because they sit inline in text with ≥8px between them.

**#9 Charts: Not fixed.**
- The only change is `interval={0}` on the Y axis (`ChartPlot.tsx:42`). `AnswerCharts.tsx` is unchanged since round 1.
- Ticks are still ₹750 / ₹2.25K, labels raw ISO, and 5 Oct silently missing (`ask-answer-desktop`).
- The 4-point line chart still ends on ₹0, and its first label "2026-10-01" still sits under "₹0".
- On touch, "Show data" and "View source query" are now 44px each and still stacked, so they sit **50px apart** and look even more unfinished (`ask-answer-phone`, `ask-answer-tablet`).
- Show data headers are still "fee date / amount inr", with values "₹25.00" (`r2-checks-open`). Animation is still off.
- Fix as round 1.

**#10 Crowded end of answer: Partly fixed.**
- The trust signal left the bottom stack, and the checks line is quieter (icon and text, no pill).
- A completed answer still ends with: chart links (2 rows), checks, the Limitations box, Sources (live runs), the Pin/More/Technical row, Ask next, and the dock (`ask-answer-desktop`, `r2-live-desktop`).
- Evidence still has three entry points (`[n]` chips, "View source query", Sources chips).

**#11 Evidence sheet: Not fixed.**
- `ask-evidence-desktop`, `r2-phone-evidence` and `r2-evidence-dark` still show:
  - "Summary · 5 rows · 14 ms"
  - raw `order_date` / `amount_inr`
  - mono, left-aligned numbers without ₹
  - no quote of the cited sentence
  - SQL at equal weight, cut off sideways on phone ("AS amount_i")
- Only the eyebrow class changed (`EvidencePanel.tsx:87,117,153`).

**#12 Composer controls: Not fixed.**
- **Upload glyph** for file datasets (`ConnectorLogo.tsx:33`).
- **Static dataset chip** in the follow-up box on desktop and tablet. It is hidden only below 640px (`AskComposer.tsx:198-206`), so the dataset is still named 3 times per screen.
- **"Prefer Balanced"** is still a ghost link explained only by `title`.
- **"Enter to send"** still shows on the 834px touch tablet (`ask-answer-tablet`, `r2-tablet-viewport`), and on the clarification box.
- Hide the hint under `[@media(pointer:coarse)]:hidden`.

**#13 Running state: Partly fixed.**
- Removing the headline removed the completion jump: the lead streams in at its final 17px size (`r2-live-desktop`).
- Still open:
  - Steps read "Analyze · done / Reconcile · working / Review · waiting", although the task records' objectives ("Add up paid orders") are fetched and unused (`AskThreadTurn.tsx:84`).
  - The progress list still disappears on completion (`:332`).
  - Sources still say "1 rows" (`:385`).

**#14 Limitations: Not fixed.**
- Still a grey box with an uppercase "LIMITATIONS" eyebrow, 12px bullets (measured), below the checks (`AskThreadTurn.tsx:364-373`).
- In `ask-partial-desktop` the same caveat now appears three times:
  1. in the lead ("There is no earlier quarter…")
  2. in the open checks ("Not checked: Compare with last quarter. No data before October 2026.")
  3. in Limitations ("Only October 2026 is in the data.")
- Fix as round 1 (a 14px "Not included:" note under the prose). When the checks list is open and says the same thing, drop the box.

**#15 History below 1280px: Partly fixed.**
- **Fixed for single questions.** Auto-scroll now only runs for threads with more than one turn (`AskView.tsx:452-454`), so single-question threads open at the top (`r2-longlead-phone`: scrollY 0).
- **Not fixed for multi-question threads.** Opening the first question of a two-question thread still scrolls the History row away:
  - 1024: History button at y = **−93**.
  - Tablet: **−105** (`r2-1024-answer`, `r2-tablet-viewport`).
  - Phone: scrolled 64px, which tucks the 44px New question/History row under the 55px sticky top bar. Only a **4px sliver of the two button bottoms** shows under the header, which looks broken (`r2-phone-onload`).
- The row is still not sticky.
- **Fix.**
  - Don't scroll when the active turn is the first turn of its thread (check its index, not `activeThread.length`).
  - Make the article's `scroll-mt` include the phone header (`scroll-mt-[calc(55px+1.5rem)] md:scroll-mt-6`).
  - Make the History row sticky under the top bar below 1280px.

**#16 Red delete: Fixed.**
- `ITEM_DANGER_CLS` sets the colour once (`ActionMenu.tsx:138-140`).
- Measured "Delete answer…" colour: `rgb(164,37,40)` light, `rgb(247,167,167)` dark (`ask-answer-menu-desktop`, `r2-menu-dark`, `r2-phone-menu`). Rows are 44px on touch.

**#17 History density and noise: Not fixed.**
- Green dot on every Done item.
- 68px rows (measured): at 1280×720 only ~6 questions fit.
- "Running 0".
- Counts ignore the search.
- "New question" shown on the start screen (`ask-ready-desktop`).
- Plus the new chip overflow (R7).

**#18 Sources row: Not fixed.** "1. Sum refunds · 1 rows" next to an unnumbered "Sum paid orders in October · 5 rows" (`r2-live-desktop`).

**#19 Polish list: Partly fixed.**
- **Fixed:** older turns now show Pin and More at rest, so the lone "Technical details" is gone (`ask-answer-desktop` y≈980).
- **Unchanged:**
  - **Meta line spacing.** 6px gap before each "·" but a space character after it (measured x: 669 → 675).
  - **Dataset written two ways:** "Payments sample v2" vs "Payments sample · v2".
  - **"Pinned · open Dashboard"**, with no unpin.
  - **Citation chip wraps alone on phones** ("₹2,600 / [1] against", `r2-longlead-phone`).
  - **"Run" copy:** "The run hit its spending limit", "This run is close to its budget", "The run may still be working".
  - **Delete confirm without context** (`r2-delete-confirm`).
  - **Saturated amber** for the clarification prompt.
- **Escalated:** the floating composer is now R3.

---

## 3. What's genuinely good now (keep it)

- **Lead-first answers.** For the common case, a one-sentence opener, the answer now reads like a well-edited report.
  - Sentence in 17px ink, figure in bold with its citations, then supporting text in 15px `#57534E` (`ask-answer-desktop`, `ask-answer-laptop-viewport`).
  - Streaming no longer jumps when the answer completes (`r2-live-desktop`).
- **Trust signal first.** Verified / Partly verified sits on the heading line, readable in both themes (light `#006C10` on `#CAECC8`; dark `#90DA8E` on `#123B13`). It's on the first laptop screen, and "Partly verified" opens its checks automatically.
- **Honest failures.**
  - The server's sentence is shown.
  - Setup problems are amber and go straight to the fix (Open Settings / Open Data).
  - Timeouts and provider busy offer Retry with a useful hint ("choose Faster under Prefer in Settings").
  - The raw text is one click away in normal type.
  - Covered by unit tests (`friendlyError.test.ts`).
- **One reply box for clarifications.** A single-row docked box, "Answer the question above…", with send labelled "Continue". The confusing second text box is gone (`r2-clarify-desktop`, `r2-clarify-phone`).
- **The history rail.** Full height, hairline edge flush to the sidebar, sticky. Its list scrolls on its own without chaining into the page. The thread is genuinely centred at every desktop width (40/32, 96/88, 336/328).
- **Touch.** 44px built into the shared controls means every Ask control met 44px on coarse pointers in my measurement, except citation chips: buttons, chips, mode switch, send, text links, menu rows, evidence buttons and history search/filters.
- **Focus never hides behind the dock.**
  - `scroll-padding-bottom` tracks the dock height (132px desktop, 156 tablet, 204 phone including the tab bar).
  - Walking ~70 Tab stops forward and ~70 backward at 1280×720, 834×1112 and 390×844, **no focused control was ever under the dock, the tab bar or the sticky top bar**.
  - The only "overlap" was a 1,596px-tall table scroller, which can't fit any viewport.
- **Phone follow-up dock** shrank from 195 to 148px and is now two clean rows.
- **Delete is red** in light and dark.
- **Dark mode parity** holds in every new state: clarification, setup failure, partial, evidence, menu (`r2-clarify-desktop-dark`, `r2-failed-dark`, `r2-partial-dark`, `r2-evidence-dark`, `r2-menu-dark`).

---

## 4. Scorecard

| | High | Medium | Low | Total open |
|---|---|---|---|---|
| Round 1 | 4 | 11 | 4 | 19 |
| Round 2: round-1 items still open (residual severity) | 1 (#4) | 9 (#2, #3, #5, #7, #9, #11, #12, #14, #15) | 6 (#8, #10, #13, #17, #18, #19) | 16 |
| Round 2: new / regressions | 0 | 4 (R1–R4) | 4 (R5–R8) | 8 |
| **Round 2 total** | **1** | **13** | **10** | **24** |

**Overall impression.** The answer is now trustworthy at a glance: sentence first, badge first, an honest failure with the right next step, one place to reply. The page structure is finally deliberate. But the lead treatment needs to target a sentence, not a paragraph. The working and failed docks still start a new conversation. And charts, wide tables and the evidence sheet are the untouched round-1 defaults that now stand out most.

---

## 5. Suggested next fixes, in order

1. **Wide answer tables** (#4): nowrap for numeric and date columns, min/max widths, horizontal scroll; reuse `.table-stack` on phones.
2. **Lead to the first sentence** (R1, R2): split in `SafeMarkdown`, include "after a leading heading", add `text-wrap: pretty`.
3. **Docks for working and failed** (#3): use the follow-up variant (`isWorking` / "Ask differently…"). Pin the dock to the bottom of short threads (R3). Make the clarification box auto-grow and focus it (R4).
4. **Unrecognised failure = "this data can't answer that"** (#2): no Retry, neutral card, link to Data › Columns.
5. **Measure** (#7): `max-w-[34em]` for prose and the lead.
6. **Charts** (#9): date ticks, nice ticks, one-row footer, humanised Show data. Then the evidence sheet (#11) on the same table formatter.
7. **Limitations** as a 14px note under the prose (#14); badges for `answered` / `insufficient_data` and no Pin for them (#5, R5).
