# Round 2 brief for design reviewers

This is a **second review** of the same product after a round of fixes. Read the round-1 brief first for the setup:
/home/user/analytics/design-review/BRIEF.md (product, source layout, server, mock, how to take extra screenshots, the
"do not edit / do not commit / do not restart the server" rules). Everything there still applies, with these changes:

- The product was renamed **Ledgerline → Stitch** (new name and a new "S" stitch logo). Workspaces were removed from the
  product (no switcher; one default workspace).
- Fresh screenshots of the current build: /home/user/analytics/design-review/round2/shots/*.png (same names as round 1;
  `workspace-menu-desktop` no longer exists). Round-1 screenshots for before/after comparison:
  /home/user/analytics/design-review/shots/ and the `extra*`/`ask-extra`/`a11y` folders next to it.
- Round-1 findings: /home/user/analytics/design-review/00-SUMMARY.md and the six reports 01–06 in the same folder.
- The mock was corrected since round 1 (it caused a few false findings then): the Data preview now opens on the real
  `fees` table (3 rows), no metric has a compound "SUM(...) - SUM(...)" formula (the backend never produces one), and the
  partial answer uses the real outcome `partial_success`. Treat anything that still looks like mock content as content.
- The fixes since round 1 are these commits (read them with `git -C /home/user/analytics show <sha>` or
  `git -C /home/user/analytics diff 4488d7c..HEAD -- frontend docs`):
  - 3f9dbe7 broken-looking items (danger text colour, 404 button, dataset title focus box, phone overflow on Ask, uneven chart ticks, stretched dashboard cards, landing figure density / fold / sticky bar strip)
  - 43c328d rename to Stitch, new logo; 8b29b21 workspaces removed, quieter hover
  - b772738 trust: answers lead with their sentence, verification badge on the heading line, honest failure messages with the right next step, metric sentences that name their rows, one docked reply box for clarifications
  - 86d7926 layout: Ask history rail + 68ch prose; flatter Data page; Settings alignment/order/save; Usage cost format and provider dropdown
  - 83f118c phones and keyboard: 44px touch targets built into shared controls, stacked tables on phones, one-Tab-stop data preview with arrow keys, focus never behind the docked Ask box
  - da5ae6b consistency: type scale tokens, figure/title/eyebrow styles, Wordmark, chart theme hook, dark logo tiles, dead code removed, docs synced
  - 99ca417 landing: worked answer under "How it works", real facts, path animation stops, less repetitive sections, no hero ruling, anchored top bar, dark CTA

## What to do
1. **Verify every round-1 finding in your area** against the current build (screenshots AND code AND, where it is
   measurable, a measurement): mark each **Fixed**, **Partly fixed**, **Not fixed**, or **No longer applies**, with the
   evidence. Don't take a commit message's word for it.
2. **Look for regressions** the fixes may have introduced (layout shifts, broken states, inconsistent sizes, dark mode,
   phone, keyboard, touch, copy). These matter most.
3. **List new issues** a demanding design lead would raise now that the loudest problems are gone.
4. **List what is genuinely good now**, with evidence.
5. Give a short **scorecard** for your area: round 1 vs round 2 (counts of High/Medium/Low open), and one line on the
   overall impression.

Report format as in round 1 (severity, what you see, screenshot, file:line, concrete fix; no guesses). Write the full
report to the path you are given, then reply with a condensed version (top regressions and new issues first, then the
verification tally, then strengths), at most ~600 words.
