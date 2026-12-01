# 02 — Ask (`/ask`) design review

Reviewer scope: the Ask screen in every state: setup, ready, typing, running, needs-input, answer, partial, failed, evidence sheet, More menu and history. Viewports: 1920, 1440, 1280, 1024, tablet 834 and phone 390, in light and dark.
Source read: `features/ask/*` (AskView, AskThreadTurn, AskComposer, AnswerMenu, EvidencePanel, askTypes), `components/AnswerCharts.tsx`, `ChartPlot.tsx`, `AnswerVerification.tsx`, `SafeMarkdown.tsx`, `ActionMenu.tsx`, `lib/text.ts`, plus `ui.tsx`, `tailwind.config.ts` and `globals.css` where they decide what Ask looks like. Checked against the Ask parts of `docs/design.md`.

Screenshots: I looked at all 16 `shots/ask-*.png`. I also took 24 more (same mock, plus a few extra mocked states such as a streaming run, a clarification, `partial_success` and `insufficient_data` outcomes, a 9-column table, and the Sources row that real run events produce). They're in `design-review/shots/ask-extra/` and named `x-*.png` below. Every finding was checked against both a screenshot and the code. Pixel figures come from DOM measurements.

---

## Verdict

The bones are good: an editorial, restrained conversation layout; numbered citations that open the exact rows and SQL; a clean numeric table style; well-handled setup and empty states; and dark mode that genuinely matches light mode. What keeps it from feeling like a finished product:

1. **The top of the answer tells the wrong story.** An unlabelled 32px figure is guessed from the first bold number, and it can be the wrong number. The trust signal ("Verified") sits 500px further down, below the chart.
2. **The non-happy paths aren't designed as carefully as the happy one.** A failed answer hides its plain-English reason and offers a retry that can't work. A run that needs a detail shows two text boxes. While a run is working or has failed, the box docked under the thread quietly starts a *new* conversation.
3. **Realistic content and narrow screens break it.** A 9-column table becomes a wall of 4-line cells with dates split in half. On a phone the docked follow-up box is about 195px tall, and nearly every Ask control is under the 44px touch size that design.md requires.
4. **Layout and charts look unfinished.** The thread floats centred in whatever space is left over (a 96px gap at 1440, 256px at 1920). Prose runs to about 109 characters per line. Charts look like stock Recharts: raw ISO dates, a categorical date axis that hides missing days, ₹750/₹2.25K ticks, and stacked "Show data"/"View source query" links.

---

## Ranked findings (summary)

| # | Sev | Finding | Shots |
|---|---|---|---|
| 1 | **High** | Headline figure: unlabelled, repeats the sentence (and the table), and can show a number that isn't the answer | ask-answer-desktop, ask-partial-desktop |
| 2 | **High** | Failed answer replaces a clear, human reason with "The run didn't finish", hides the real reason under "Details", and offers a "Retry question" that can't succeed; the alarm-red box doesn't fit a "your data can't answer this" outcome | ask-failed-desktop |
| 3 | **High** | Needs-input, working and failed threads dock the *new-question* box under the thread. With a clarification, the page has two text boxes, and typing into the familiar bottom one starts an unrelated conversation | x-clarify-desktop, x-live-desktop, ask-failed-desktop |
| 4 | **High** | Wide answer tables break: cells wrap to 4 lines and dates split at the hyphen ("2026-10-" / "01") | x-long-content, x-long-content-phone |
| 5 | Medium | The trust signal ("Verified") comes after the chart and is below the fold on a laptop; `answered` and `insufficient_data` outcomes show no badge at all | ask-answer-laptop-viewport, x-insufficient |
| 6 | Medium | Three-column layout: the thread centres itself in leftover space, so the history-to-thread gap grows from 40 to 96 to 256px, and the thread edge lines up with nothing | ask-answer-desktop, x-wide-answer |
| 7 | Medium | Prose measure is about 109 characters per line at 14px across 760px | ask-answer-desktop |
| 8 | Medium | Phone: the docked follow-up box takes about 195px (3 rows); controls are below 44px on touch (send 32, Quick/Deep 28, chips 33, text links 28) | x-phone-viewport-mid, ask-answer-phone |
| 9 | Medium | Charts: raw ISO dates, a categorical date axis that hides the missing 5 Oct, 750-step ticks, a 4-point line chart whose first label collides with "₹0", animation hard-disabled although design.md says charts draw in | ask-answer-desktop |
| 10 | Medium | The bottom of an answer has 7 stacked bands (links, verification, limitations, sources, actions, Ask next, composer) and three routes to the same evidence | x-sources-desktop, ask-answer-desktop |
| 11 | Medium | Evidence sheet: raw column names, numbers in mono and left-aligned, no ₹, no link back to the sentence or figure it supports, SQL given equal weight with the result | ask-evidence-desktop, x-phone-evidence |
| 12 | Medium | Follow-up box: the dataset "chip" uses an upload glyph and looks like a button but does nothing; "Prefer Balanced" is unexplained jargon; three control rows for a follow-up | ask-answer-desktop, ask-ready-desktop |
| 13 | Medium | Running state: step names come from internal task IDs ("Analyze", "Reconcile"); the layout jumps when the run completes (headline inserted above the text, progress list removed) | x-live-desktop |
| 14 | Medium | Limitations: 12px, uppercase eyebrow, placed after the verification line, far from the claim it qualifies | ask-answer-desktop, ask-partial-desktop |
| 15 | Medium | Below 1280px, History lives in a button at the top of the page; opening a thread auto-scrolls it out of view, and it isn't sticky | x-1024-answer, ask-answer-laptop-viewport |
| 16 | Low | "Delete answer…" in the More menu renders black, not red (CSS order) | ask-answer-menu-desktop |
| 17 | Low | History: a green dot on every Done item, 68px rows, an always-zero "Running 0" chip, counts that ignore the search | ask-answer-desktop, x-search-nomatch |
| 18 | Low | Sources row: "1 rows", a failed internal query shown with a red dot under a "Verified" answer | x-sources-desktop |
| 19 | Low | Small polish: meta-line spacing and two dataset formats; "Pinned · open Dashboard"; the orphan "Technical details" on older turns; on phones the citation chip `[2]` wraps alone; composer floats mid-page on short threads; "New question" shows on the start screen; "run" jargon | various |

---

## Detailed findings

### 1. High — Headline figure: unlabelled, redundant, sometimes wrong
**What I see.** Every finished answer with a bold figure opens with a 32px/540 number.
- In `ask-answer-desktop` the figure ₹3,000 appears three times in the first 300px: the 32px headline, the bold "**₹3,000**" in the next sentence, and the bold "Net sales ₹3,000" table row. The headline has no label and no citation, so the eye lands on a bare number, then reads the same number again.
- In `ask-partial-desktop` (question: *"Which customers refunded the most this quarter, and is the refund rate rising…?"*) the headline is **₹3,000**, the refund total of one customer. It answers neither half of the question, and it's visually identical to the ₹3,000 net-sales headline in the other thread. In a "Check every number" product, the biggest element on the screen being a guessed number is the most damaging presentation problem here.

**Source.** `AskThreadTurn.tsx:188` (`headlineFigure(s.answer)`), rendered at `:366`. The guess is in `lib/text.ts:39-55`: it takes the first figure found in the first bold span, with no idea what it measures.

**Fix.**
- Only show a headline when the backend marks one (the alert figure verification.py already computes) and send a label with it. Render it as a small label above the figure ("Net sales · October 2026"), then ₹3,000 with its citation chip.
- When a headline is shown, don't also bold the same figure in the first sentence. Either drop the headline for one-figure answers, or strip the duplicate bold when it matches.
- Never guess a headline for "which/who/list" questions. A good default when there's no backend headline is none.

### 2. High — Failed answer hides its reason and suggests a retry that can't work
**What I see.** `ask-failed-desktop`: the backend says *"The data has no marketing channel column, so this can't be answered from Payments sample."*, which is a good, plain sentence. The UI shows a saturated red box (`#FBD4D4` fill, red text) titled **"The run didn't finish"**, with "Try again. The technical reason is under Details." The real sentence is folded under "Details" in 12px monospace at 80% opacity. A **Retry question** button sits on the right, though retrying will always fail. It's also triple-signalled: a red "Failed" pill, the red box, and the red dot in history.

**Source.** `askTypes.ts:160-172`: `friendlyError` maps every unrecognised message to the generic title. `AskThreadTurn.tsx:290-309` renders the Notice in `err` tone and always offers Retry for `failed`. `:303-306` shows the raw text in mono.

**Fix.**
- Invert the default. Show the server's message as the body unless it looks technical (stack trace, HTTP code, provider ID). Keep the friendly-error mapping only for known technical errors.
- Treat "the data can't answer this" as an *answer*, not an error. Use a calm neutral or warn card: "This data can't answer that yet" + the reason + next steps: "See what Payments sample contains" (link to Data › Columns), "Add data with a channel column", "Ask something else".
- Offer **Retry** only for transient failures (timeout, provider down, budget).
- Drop the "Failed" pill when the card already says it, and replace "run" with "question" or "answer".

### 3. High — The box under a working, failed or needs-input thread starts a new conversation
**What I see.**
- `x-clarify-desktop`: the run asks *"'Revenue' could mean gross sales (₹6,500) or net sales (₹3,000). Which one should I use?"* inside a strong-bordered card holding a loud amber Notice and its own textarea with a grey "Continue". Directly below, the usual docked box says **"Ask a question about your data…"**, with the Quick/Deep switch, dataset picker and "up to 2 min" helper. Two empty text boxes compete. The bottom one is where users have always typed, and it starts a brand-new conversation, leaving the run stuck at "Needs your input".
- `x-live-desktop` (working) and `ask-failed-desktop` (failed) dock the same new-question box under the thread. It looks like a follow-up box but isn't one.

**Source.** `AskView.tsx:1069-1099`: only `latestTurn.status === "completed"` gets the follow-up composer; every other state falls back to the `composer` used on the start screen. `AskThreadTurn.tsx:326-351` is the inline clarification form.

**Fix.**
- **Needs input:** the docked box *becomes* the clarification input. Use the placeholder "Answer the question above…" and the button "Continue". Offer the options as quick-reply chips ("Gross sales", "Net sales"). Render the prompt as a normal assistant message, not an amber warning; it isn't a problem.
- **Working:** keep the follow-up box with the send button disabled and "Waiting for this answer…" (the follow-up variant already supports `isWorking`; it just isn't used).
- **Failed:** a follow-up box ("Ask differently…") that continues the conversation. If a new thread is really what you want, say so: "Start a new question…".

### 4. High — Wide tables break with realistic content
**What I see.** `x-long-content` (9 columns, 12 rows, realistic customer names): the table is squeezed into 760px. Each customer name wraps to **4 lines** and every date breaks at the hyphen ("2026-10-" / "01"). Twelve rows become ~1,450px tall, and the 9th column is clipped behind the scroll fade. Phone (`x-long-content-phone`) is the same, with the customer column about 80px wide.

**Source.** `SafeMarkdown.tsx:475`: body cells have no `whitespace-nowrap` and no minimum width. Only the header (`:464`) is `nowrap`.

**Fix.**
- Add `whitespace-nowrap` to cells in columns detected as numeric or date. Detection already exists in `columnAlign`; add a date pattern.
- Give text columns `min-w-[14ch] max-w-[28ch]`, and let the table scroll sideways instead of squeezing (`w-max min-w-full`).
- Optionally let tables with more than 5 columns break out of the 760px prose column, up to the full thread column.
- Cap long tables at about 10 rows with "Show all 48 rows", or move them to "Show data".

### 5. Medium — Verification sits too low, and some outcomes show nothing
**What I see.**
- The green "Verified" badge and "3 of 3 checks passed, 1 not reviewed" come after the table *and* the chart: y≈870 in `ask-answer-desktop`, and not visible at all in the first laptop screen (`ask-answer-laptop-viewport`).
- The copy "3 of 3 checks passed, 1 not reviewed" (4 criteria) reads like arithmetic.
- `AnswerVerification` only knows `success`, `partial_success` and `needs_review`. The backend's `answered` and `insufficient_data` outcomes (`backend/app/domain/models.py:48-56`) render **no badge at all** (`x-insufficient`), which reads the same as an unchecked answer.
- History shows a green "Done" dot for partly verified answers too.

**Source.** `AnswerVerification.tsx:10-14` (outcome map) and `:26` (`return null`). Placement: `AskThreadTurn.tsx:374`. The comment at `:252` deliberately removes the status from the meta row for finished answers.

**Fix.**
- Put the outcome badge in the meta row's right slot, where "Working" and "Failed" already appear, so the trust level sits next to the answer's first line. Keep the expandable checks list at the bottom.
- Cover every outcome, with a neutral "Not checked" fallback.
- Reword the copy as "3 checks passed · 1 not reviewed (Quick mode)".
- Show partial and needs-review in the history dot colour.

### 6. Medium — The three-column layout doesn't hold together
**What I see.** Measured: rail 216, history 248 (x 248–496), thread 760 (x 592–1352) at 1440.
- The thread is `mx-auto` inside the remaining `1fr`, so the gap between the history list and the thread is **96px at 1440**, **40px at 1280** and **256px at 1920** (`x-wide-answer`: rail, 112px empty, history, 256px empty, thread, 328px empty).
- The history column reads as a floating card list rather than a second rail, and the thread's left edge lines up with nothing above or beside it.
- The history list ends at y≈540 with nothing below it.

**Source.** `AskView.tsx:893-897` (`xl:grid-cols-[248px_minmax(0,1fr)] xl:gap-10`), `:920-922` (`mx-auto … max-w-[760px]`), `AppShell.tsx:310` (`max-w-[1480px]` container).

**Fix.** Pick one model:
- **(a) Recommended.** Make history a real second rail: full height, flush against the nav rail, with a hairline right border and its own scroll. Centre the thread in the remaining viewport, as in ChatGPT, Claude, Linear or Slack. The gaps then become symmetric and intentional.
- **(b)** Left-align the thread at a fixed 48px gap from history and let the empty space fall on the right.

Either way, drop the `max-w-[1480px]` container for Ask so the history doesn't drift away from the nav rail on wide screens.

### 7. Medium — The reading measure is too long
**What I see.** Answer prose is 14px / 1.7 at 760px wide, about **109 characters per line** (`ask-answer-desktop`: "Paid orders came to ₹6,500 [1] and two refunds of ₹3,500 in total were taken off [2]. Order 00102 appears twice" is one line). That is well past the comfortable 60–75. For an editorial design, the body is also small relative to the 32px figure.

**Source.** `SafeMarkdown.tsx:412` (`text-base leading-[1.7]`); column width `AskView.tsx:922`.

**Fix.** Cap prose blocks (p, ul, ol, blockquote) at `max-w-[68ch]` and let tables and charts use the full 760px. Consider 15px for answer prose; design.md allows 14–15px.

### 8. Medium — Phone and touch
**What I see.**
- **Docked follow-up box:** on a 390×844 phone (`x-phone-viewport-mid`) it wraps into 3 rows ([Quick|Deep] / dataset chip / Prefer + send). With the fade, it's about **195px**, roughly a quarter of the space between the top bar and the tab bar, on every scroll position. On laptop (1280×720) it's 132px.
- **Touch sizes** were measured with a coarse pointer. Send 32×32, Quick/Deep 28px, Ask-next chips 33px, "Show data"/"View source query" 28px, History 32px, More 32px, the evidence sheet's Close 32px, menu rows about 33px. design.md says coarse pointers get 44px via `coarseTallCls`/`touchAreaCls`, and none of these use them.
- On the ready phone screen the dataset picker truncates to "Payments sa…" (`ask-ready-phone`). Any real dataset name will be unreadable.
- The question bubble spans the full phone width, losing the "my message on the right" cue (`ask-answer-phone`).

**Source.** `AskComposer.tsx:139-227` (control row wraps); `:156` (mode buttons `min-h-[28px]`); `:218-222` (send `h-8 w-8`); `ui.tsx:43,57` (`chipBtnCls`, `textBtnCls` without coarse sizing); `AskView.tsx:1063` (sticky wrapper `pt-5 pb-3`).

**Fix.**
- On `<640px` the follow-up box is one row: the textarea plus a 44px send button. Move mode and dataset behind a single "Quick · Payments sample ▾" chip that shows only on focus, or into a sheet.
- Apply `coarseTallCls` to chips and text buttons and `touchAreaCls` to send, the mode segments, Close and menu items.
- Give the dataset picker the full row on phones, or show only the dataset name without the version.
- Cap the bubble at about 85% width on phones.

### 9. Medium — Charts look like defaults
**What I see** (`ask-answer-desktop`, `ask-answer-phone`, `x-checks-tech-open`):
- **Dates are raw ISO** ("2026-10-01"). With a title that already says "October 2026", ticks should read "1 Oct", "2 Oct". On phones, long labels force Recharts to drop every other tick; the line chart loses its first label entirely.
- **Categorical date axis.** The bar chart goes 10-01, 10-02, 10-03, 10-04, **10-06**. The missing 5 Oct is silently closed up, so the spacing lies.
- **Ticks** at ₹750 / ₹1.5K / ₹2.25K / ₹3K. "2.25K" is a hard number to read; 0 / 1K / 2K / 3K is the normal choice. The tallest bar touches the top gridline with no headroom.
- **Line chart:** 4 daily points drawn as a line, ending on a ₹0 point. A line implies continuity and a collapse; with so few discrete days, bars communicate better. A real zero can't be told apart from "no data yet". The first and last points sit on the plot edges, so the "2026-10-01" label sits just under the "₹0" tick and nearly collides (x≈640, y≈1525–1537 in the shot).
- **Footer links are stacked:** "Show data" and "View source query" are each 28px tall on separate lines, 34px apart. That reads unfinished.
- **Show data table:** headers "fee date" / "amount inr" are raw snake case lower-cased, and values render as "₹25.00" while the prose and axis say "₹40".
- **Motion:** design.md says "bars grow from the baseline, lines wipe in", but both series hard-code `isAnimationActive={false}`.

**Source.** `AnswerCharts.tsx:48` (raw label), `:22` (humanize), `:34` (currency with 2 decimals), `:78-123` (two separate blocks); `ChartPlot.tsx:37` (XAxis categorical, no padding), `:39-46` (default ticks), `:61,68` (animation off).

**Fix.**
- Detect date x-fields. Format ticks with `Intl.DateTimeFormat` (day + short month; month + year for monthly data) and use a time scale, or fill missing days so gaps show. Give the XAxis `padding={{ left: 12, right: 12 }}`.
- Compute "nice" ticks (1/2/5 × 10ⁿ) with about 8% headroom.
- For ≤ 7 points, prefer bars over a line. Mark zero values explicitly, and draw an incomplete final period dashed.
- Put "Show data · View source [1]" in one footer row, separated by a middot.
- Title-case column labels, and use `maximumFractionDigits: 0` when every value is whole.
- Re-enable the one-time draw (already gated by reduced motion globally).

### 10. Medium — The end of an answer is crowded, and evidence has three entry points
**What I see.** After the prose, a completed answer stacks: chart footer links, verification row, Limitations box, Sources row (with real events, `x-sources-desktop`), the Pin/More/Technical details row, the divided "Ask next" chips, then the docked box with its own three controls. That's about 13 outlined controls in the bottom 300px of `ask-answer-desktop`. Evidence is reachable three ways: the `[1]` chips, the chart's "View source query", and the Sources chips, which repeat the citations with a number prefix in a different format ("1. Sum paid orders…").

**Source.** `AskThreadTurn.tsx:386-559` (block order); `AnswerCharts.tsx:111-124`.

**Fix.** Proposed order, one 16px rhythm:
1. Meta row with the verification badge on the right.
2. Labelled figure (optional), then prose and table.
3. Caveats (limitations) as a quiet 14px note right under the prose.
4. Chart card with a one-line footer.
5. One footer row: `Pin` `More ▾` … `Sources (2) ▾` `Technical details ▾` on the right. Fold the Sources chips into that disclosure, since the inline `[n]` chips already cover them.
6. Ask next.

### 11. Medium — The evidence sheet is written for engineers
**What I see** (`ask-evidence-desktop`, `x-phone-evidence`, `x-evidence-dark`):
- The sheet header reads "EVIDENCE / Sum paid orders in October / **Summary · 5 rows · 14 ms**". "Summary" is an operation code and "14 ms" means nothing to a finance user.
- The result table shows **raw column names** (`order_date`, `amount_inr`), values in **monospace**, **numbers left-aligned**, and no ₹. In the same thread, Show data humanises and formats the same columns.
- Nothing ties the sheet to what was clicked. The user tapped `[1]` next to "Paid orders came to ₹6,500", but the sheet neither quotes that sentence nor shows a total row or highlights the figure. The user has to add up rows to check it.
- SQL is shown expanded at equal weight with the result.

**Source.** `EvidencePanel.tsx:88-93` (header), `:125-145` (table: `text-left`, `font-mono`), `:151-163` (SQL section).

**Fix.**
- The header quotes the cited sentence ("Paid orders came to ₹6,500").
- The result uses the same table component and number formatting as answers: humanised headers, right-aligned tabular numbers, currency, and a total row when the query aggregates.
- Fold SQL into "How this was calculated (SQL)" for non-technical users.
- Move "14 ms" and the operation into Technical identifiers.

### 12. Medium — The composer's controls are hard to read
**What I see.**
- The dataset control always shows an **upload arrow** glyph (the `file` connector logo), so it reads as an "Upload" button (`ask-ready-desktop`).
- In the follow-up box it's a non-interactive chip styled like a button (grey fill, icon tile) that duplicates the thread header and the per-turn meta line (`ask-answer-desktop`), so the dataset name appears 3 times per screen.
- "**Prefer Balanced**" is a ghost link with no affordance. Its meaning ("how Ledgerline picks the AI model") lives only in a `title` tooltip, which touch users never see.
- "Enter to send" also shows on tablets with on-screen keyboards.

**Source.** `ConnectorLogo.tsx:27` (`file: glyph "upload"`); `AskComposer.tsx:184,191-197` (static chip), `:202-209` (Prefer link), `:213-216` (hint shown from `sm`).

**Fix.**
- Use a table/document glyph for file datasets.
- In the follow-up box drop the static chip entirely. The thread is pinned to its dataset, so state it once in the thread header.
- Remove "Prefer" from the box (it's a workspace setting), or relabel it "AI: Balanced ▾" with a short menu explaining each preset.
- Hide "Enter to send" on `(pointer: coarse)`.

### 13. Medium — Running state: internal step names and layout jumps
**What I see** (`x-live-desktop`, `x-live-phone`).
- Progress reads "**Analyze** done · 1 query / **Reconcile** working · 1 query / **Review** waiting". These are task IDs title-cased, which tell a non-technical user little.
- While streaming, the answer has no headline and the progress list sits above it. On completion the 32px headline is inserted *above* the text the user is reading, and the progress list disappears: about a 50px jump plus an 80px collapse. design.md says "Nothing moves the layout".
- Sources show "Sum refunds · **1 rows**".

**Source.** `AskThreadTurn.tsx:66-101` with `askTypes.ts:197` (`taskName` from ID); `:353-366` (progress and headline conditional on status); `:407` (plural).

**Fix.**
- Show each task's `objective` from the task records already fetched in `RunProgress` ("Adding up paid orders in October"), or a plain verb map.
- On completion, collapse the progress into a one-line "3 steps · 2 queries ▸" summary in the same place instead of removing it.
- Reserve the headline slot, or skip headlines (see #1).
- Fix the "1 row" plural.

### 14. Medium — Limitations are small and in the wrong place
**What I see.** A grey box with an uppercase "LIMITATIONS" eyebrow and 12px bullets, placed after the verification line (`ask-answer-desktop`, `ask-partial-desktop`). For the partial answer, the fact that half the question couldn't be answered ("Only October 2026 is in the data") is the smallest text on the screen. The uppercase eyebrow style is not part of design.md and appears only here and in the evidence sheet.

**Source.** `AskThreadTurn.tsx:386-395`.

**Fix.** Put it directly under the prose as a 14px note: "Not included: one order (00107) is still pending." For partial answers, lead with what couldn't be answered. Use sentence-case labels.

### 15. Medium — History is hard to reach below 1280px
**What I see.** At 1024, tablet and phone, History is a button at the top of the page (the popover itself is good: `x-1024-history-open`, `x-phone-history-open`). Opening a thread from a link scrolls the first turn to the top, which pushes the History button and thread header off screen on load (`x-1024-answer`, `ask-answer-laptop-viewport`). Once you scroll, getting back to history means scrolling all the way up.

**Source.** `AskView.tsx:445-447` (`scrollIntoView` on open); `:1109-1126` (non-sticky header row).

**Fix.** Make the "New question / History" row sticky under the shell top bar below 1280px, or move History into the shell top bar on phones. Don't auto-scroll when the active turn is the first one.

### 16. Low — "Delete answer…" isn't red
**What I see.** In `ask-answer-menu-desktop` and `x-phone-menu`, "Delete answer…" renders in `#111` (pixel-sampled) and only turns red on hover or focus. `ITEM_CLS` contains `text-ink`, the danger variant appends `text-err`, and `.text-ink` comes *after* `.text-err` in the built CSS, so ink wins. This affects every `ActionMenu` in the app.

**Source.** `ActionMenu.tsx:11-12,111`.

**Fix.** Choose the colour once: `action.danger ? "text-err" : "text-ink"` instead of appending.

### 17. Low — History density and noise
- Every Done item carries a green dot plus "Done · Quick · 15 min ago": five identical green dots in a six-item list. Mark only exceptions (running, needs input, failed, partly verified) and drop "Done".
- Rows are 68px each, so a 900px window shows about 9 questions. A one-line question with a quieter meta line would roughly double that.
- "Running 0" is nearly always 0. Hide zero-count filters, or keep just All / Failed.
- Filter counts don't change when searching ("churn" still shows "All 6", `x-search-nomatch`). The empty message is always "No questions match." even for the Running filter.
- The follow-up indent rule (`border-l border-border`) is about 1.2:1 against the canvas and barely visible.
- On the start screen at ≥1280px, "New question" is shown though you're already on one (`ask-ready-desktop`; `AskView.tsx:1111` only hides it below xl).

Source: `AskView.tsx:46-88`, `:818-829`, `:842-843`, `:854`.

### 18. Low — Sources row details
With real run events (`x-sources-desktop`), an internal query that failed and was retried is listed as "List duplicate order rows · 0 rows · failed (retried)" with a **red dot**, directly under a green "Verified" answer. Hide failed-and-retried tool calls from the answer and keep them in Technical details. Also "1 rows" (see #13). Source: `AskThreadTurn.tsx:397-427`.

### 19. Low — Polish list
- **Meta line spacing and formats.** "Quick answer␣␣·␣Payments sample v2␣␣·␣15 min ago": `gap-1.5` plus a leading "· " gives uneven gaps around the dots. The dataset is written "Payments sample v2" here but "Payments sample · v2" in the thread header and composer. Source: `AskThreadTurn.tsx:241-250` vs `AskView.tsx:1004-1005`. Fix: render separators as their own spans with equal gaps, and use one dataset format helper.
- **Thread header** "Payments sample · v2  2 questions" says little (`AskView.tsx:1002-1013`). Use the first question as the conversation title, with the dataset in the meta line.
- **"Pinned · open Dashboard"** mixes a state and an action in one button, and there's no unpin (`AskThreadTurn.tsx:443-447`). Use "✓ Pinned" (toggle) plus a quiet "View on Dashboard" link.
- **Older turns** hide Pin and More until hover, leaving a lone right-aligned "Technical details" under the first answer (`ask-answer-desktop` y≈995; `AskThreadTurn.tsx:437-439`). Either show the row at reduced opacity, or hide Technical details as well.
- **Citation chips** look like keyboard keycaps (the same look as the sidebar's "Ctrl B"). On phones `[2]` wraps alone onto a new line ("after refunds [1] / [2]." in `ask-answer-phone`). Wrap the chips and the preceding word in a no-wrap span.
- **Composer position:** in short threads the docked box floats mid-page with empty canvas below (`ask-partial-desktop`, `ask-failed-desktop`). Make the thread a flex column with `min-h` equal to the viewport so the box always sits at the bottom.
- **Copy:** "The run didn't finish", "Live updates stopped… The run may still be working", "This run is close to its budget", "Model calls: 10 of 12 used". Replace "run" with "question/answer" and say what it means for the user.
- **Delete confirm** ("Confirm delete" / "Keep it", `x-delete-confirm`) gives no context. Add "Delete this question and its answer?" before the buttons, and say it also removes the pin.
- **Clarification and warn Notices** use the saturated amber `#F9DCA4` fill for normal, non-problem moments.

---

## What's genuinely great — keep it

- **Citations that go to the evidence.** Inline `[1]` chips are numbered in reading order, invert to solid ink on hover (`x-chip-hover`), carry a full accessible label ("Source 1: show the query and rows behind this figure"), and open a focus-trapped side sheet with rows, SQL and Copy SQL, returning focus on close. This is the product's differentiator and it works in one click (`SafeMarkdown.tsx:21-47`, `EvidencePanel.tsx`).
- **Answer tables.** Numeric columns are auto-detected and right-aligned with tabular numerals, the header uses the panel tint, and the bold total row is crisp. The net-sales table is the best-looking element on the page (`SafeMarkdown.tsx:289-301`).
- **The setup screen** (`ask-setup-desktop`, `ask-setup-phone`). Plain-language steps ("Ledgerline uses an AI service such as OpenAI, Anthropic or Gemini to write answers"), numbered, one primary action. Controls that can't work yet are hidden, exactly as design.md specifies, and the greyed box says "Finish the steps above to start asking".
- **The start screen and typing state.** The serif "What would you like to know?" with its one-line promise, sample questions as rectangular chips, and Quick/Deep explained under the box with its time limit ("Quick: one focused answer · up to 2 min"). The focus state is unmistakable: a 2px blue inset, and the send button turns from flat grey to ink (`ask-typing-desktop`).
- **Dark mode parity** is excellent: same hierarchy, re-tuned chart blue (`--data-1` lightened), readable Verified pill, quiet table headers (`ask-answer-desktop-dark`, `ask-answer-phone-dark`, `x-evidence-dark`).
- **The history popover below 1280px** is well judged: menu-sized, anchored to the button, closes on Escape or an outside click, and shows full question text (`x-1024-history-open`, `x-phone-history-open`).
- **Conversation threading.** Follow-ups are grouped and indented under their first question in history, and a thread shows all turns with a docked follow-up box and "Ask next" chips only on the latest turn.
- **"Partly verified"** auto-expands its checks list with a fixed status column, so what wasn't checked is visible without a click (`x-partial-success`, `AnswerVerification.tsx:43`).
- **System discipline.** One control height per row (mode switch, picker and send all 32px), sharp 3/4/6px radii, hairlines instead of shadows, pills only for status, and a two-step red delete with focus moved to the safe choice.
- **Accessibility groundwork.** A "Jump to question history" skip button, an `aria-live` "Answer ready", menus with arrow keys and focus return, `aria-busy` on streaming answers, a streaming caret, and a finished-step check mark.

---

## Suggested answer anatomy (for the redesign of #1, #5, #10, #14)

```
                                   [ What were net sales in October after refunds? ]

Quick answer · 15 min ago                                     ● Verified · 3 checks ▾
NET SALES · OCTOBER 2026                         ← small label (sentence case is fine)
₹3,000 [1][2]                                    ← only when the backend names a headline
Paid orders came to ₹6,500 [1] and two refunds of ₹3,500 were taken off [2].
Order 00102 appears twice in the file and was counted once.            ← max 68ch
┌ table ┐
Not included: one order (00107) is still pending.                      ← 14px note
┌ chart card ─────────────────────────────────────────────┐
│ Paid orders by day                                       │
│ 1 Oct  2 Oct  3 Oct  4 Oct  5 Oct  6 Oct                 │
│ Show data · Source [1]                                   │
└──────────────────────────────────────────────────────────┘
[Pin]  [More ▾]                              Sources (2) ▾   Technical details ▾
Ask next: [Which fee type costs the most?] [Compare with September]
```
