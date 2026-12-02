# Design System — Stitch

Stitch's interface is a warm minimalist neutral, close to editorial monochrome: a warm off-white canvas (`#F7F6F2`), crisp white cards (`#FFFFFF`) separated by hairline borders (`#E6E4DF`) rather than shadows, stone-grey secondary text, and near-black (`#111111`) for primary text and every call to action. There is no bright brand colour; hierarchy comes from contrast between `#111111` and the stone greys.

---

## Color Tokens

Defined in [`frontend/src/app/globals.css`](../frontend/src/app/globals.css) as RGB channel triplets so Tailwind utilities support opacity modifiers cleanly across light and dark themes.

### Light Theme (`:root`)

| Token | Value | Hex | Usage |
|---|---|---|---|
| `--canvas` | `247 246 242` | `#F7F6F2` | Page background (warm off-white) |
| `--sidebar` | `242 241 236` | `#F2F1EC` | Persistent left navigation rail |
| `--panel` | `239 237 232` | `#EFEDE8` | Secondary panels, code blocks, table headers |
| `--surface` | `255 255 255` | `#FFFFFF` | Cards and inputs |
| `--bubble` | `236 234 228` | `#ECEAE4` | User question bubbles |
| `--popover` | `255 255 255` | `#FFFFFF` | Composer card, menus, charts tooltip |
| `--ink` | `17 17 17` | `#111111` | Primary text and headings |
| `--body` | `87 83 78` | `#57534E` | Answer prose, subtitles and table body text |
| `--muted` | `103 102 98` | `#676662` | Secondary metadata (`text-secondary`); the darkest stone grey that still clears WCAG AA 4.5:1 on the `#E5E4E0` control washes |
| `--border` | `230 228 223` | `#E6E4DF` | Hairline card and table dividers |
| `--border-strong` | `142 141 136` | `#8E8D88` | Input outlines, checkboxes, captions |
| `--pattern-dot` | `216 214 208` | `#D8D6D0` | Dot grid behind the Ask hero (`.bg-dot-grid`) |
| `--accent` / `--on-accent` | `17 17 17` / `255 255 255` | `#111111` / `#FFFFFF` | Primary buttons and other calls to action |
| `--brand` / `--brand-hover` | `17 17 17` / `54 53 50` | `#111111` / `#363532` | Send button and logo tile (same as the CTA) |
| `--focus` | `37 125 224` | `#257DE0` | Visible 2px keyboard focus ring |

### Dark Theme (`[data-theme="dark"]`)

The same warm stone family, inverted.

| Token | Value | Hex | Usage |
|---|---|---|---|
| `--canvas` | `25 24 22` | `#191816` | Primary background |
| `--sidebar` / `--surface` | `31 30 28` | `#1F1E1C` | Left rail and primary cards |
| `--panel` | `38 37 34` | `#262522` | Inset panels and table headers |
| `--bubble` / `--popover` | `48 46 43` | `#302E2B` | Question bubbles, menus, tooltips |
| `--ink` | `239 238 234` | `#EFEEEA` | Primary text |
| `--body` | `194 192 187` | `#C2C0BB` | Body text |
| `--muted` | `176 174 168` | `#B0AEA8` | Secondary text (clears WCAG AA 4.5:1) |
| `--border` / `--border-strong` | `44 42 39` / `113 111 106` | `#2C2A27` / `#716F6A` | Hairline dividers and input outlines |
| `--pattern-dot` | `54 52 48` | `#363430` | Dot grid |
| `--accent` / `--brand` | `239 238 234` | `#EFEEEA` | Primary buttons, send button, logo tile |

Also defined in both themes: `--accent-soft` (the citation chip's fill), `--selection` (selected text) and the status dots `--ok-dot`, `--warn-dot`, `--err-dot`. Connector and provider logos are the one place fixed brand colours appear (`ConnectorLogo.tsx`); a logo whose brand tile is white or cream takes the panel colour in dark mode, so it never glares.

### Semantic Status & Data Palette

- **Success (`ok`)**: `#006C10` text on `#CAECC8` tint (`#90DA8E` on `#123B13` dark)
- **Warning (`warn`)**: `#794C02` text on `#F9DCA4` tint (`#FBB315` on `#442800` dark)
- **Error (`err`)**: `#A42528` text on `#FBD4D4` tint (`#F7A7A7` on `#601314` dark)
- **Chart Series**: `--data-1` (`#257DE0`), `--data-2` (`#C2652A`), `--data-3` (`#B0407A`)

---

## Typography

Both faces are bundled with the app (`next/font/local` in [`frontend/src/app/layout.tsx`](../frontend/src/app/layout.tsx), from the `@fontsource-variable` packages), so nothing is fetched from Google at run time:

- **Sans (`--font-inter`)**: `Inter` for controls, tables, navigation and answer prose.
- **Display (`--font-display`)**: `Newsreader`, the editorial serif for page titles, the Ask start heading and the wordmark (`Wordmark` in `Logo.tsx`: one weight, sized by the caller: `text-xl` beside a 24px mark, `text-2xl` beside a 28px one).
- **Mono**: the system monospace stack (`ui-monospace`, SF Mono, Cascadia Mono, Menlo, Consolas) for SQL, ids, formulas and model names.
- **Scale** (`fontSize` in `tailwind.config.ts`, the whole app's sizes): `2xs` 11, `xs` 12, `sm` 13, `base` 14, `md` 15 for text and controls; `lg` 17, `xl` 19, `2xl` 22 for headings (dataset and evidence titles, answer headings); `figure` 26 for a figure read at a glance (`figureCls`: Dashboard headlines, Usage totals); `title` 28 and `title-lg` 32 for page titles (`pageTitleCls`, used by `PageHeader`, the Ask start screen and the 404 and error pages). Text fields use `16px` below `640px` so iOS Safari doesn't zoom in on focus. Small uppercase labels over a block use `eyebrowCls`. The landing page keeps its own larger display sizes.
- Numeric tables, metrics, and axis ticks use `tabular-nums`.

---

## Layout & Component Geometry

- **Application Shell (`AppShell`)**:
  - Desktop left navigation rail (`md:w-[216px]` expanded, `md:w-[52px]` collapsed) with Logo, Primary Navigation (`Ask`, `Data`, `Dashboard`, `Usage`, `Settings`), and `ThemeToggle`.
  - Below `768px` the rail gives way to a sticky compact top bar with Logo and ThemeToggle. Below `640px` the pages are reached from a bottom tab bar; from `640px` to `767px` they are a scrolling row of links under the top bar.
- **Control Sizing & Radii** (one scale in [`frontend/tailwind.config.ts`](../frontend/tailwind.config.ts); change the look there, never at a call site):
  - Sharp corners: `rounded-md` `3px` for buttons, fields, chips and selects; `rounded-sm` `2px` for the options inside a control's track (Quick/Deep, theme options, menu rows, skeleton lines); `rounded-lg` `4px` for menus and inner panels; `rounded-xl` `6px` for cards and dialogs. Only status badges, dots and avatars are pills (`rounded-full`), so a pill always means "status" and a rectangle always means "action".
  - Default buttons and inputs (`btn`, `inputCls`, `RichSelect`): `32px`. Compact controls (`btnSm`, `inputSmCls`, dense `RichSelect`, filter chips): `28px` from `640px` up. Controls that share a row share a height.
  - Touch screens (a coarse pointer) get 44px targets without changing the mouse sizes. It is built into the shared controls in `ui.tsx`: every button size, chip, text action, field, filter chip, disclosure and select grows to at least 44px tall (`coarseTallCls`), and icon-only buttons to 44 by 44 (`coarseSquareCls`); a component that sets its own height adds the same class. `touchAreaCls` (an invisible edge that widens a small control's touch area to 44px) is left for the few controls that must keep a compact look, such as the theme icon. Inline citation chips in answer text are the one exception. Fields with an icon button inside them take more right padding on touch screens.
  - **Tables on phones**: a `DataTable` with `stack` shows each row as a block below `640px`: its lead cell (`data-stack-lead`) on its own line, then each value under its column name (`data-label`), two to a line (`data-stack-wide` for long text, `data-stack-hide` for a cell left out). Usage's By model and Questions, and Data's What Ask can count and Columns, are stacked, so no figure sits off-screen; the data preview stays a scrolling grid.
  - **Keyboard**: the data preview is one Tab stop; the arrow keys, Home/End, Ctrl+Home/End and Page Up/Down move between its cells, Enter opens a value. While the Ask box is docked, the page keeps its height as scroll padding, so focus never lands behind it.
- **Buttons** (all defined in [`frontend/src/components/ui.tsx`](../frontend/src/components/ui.tsx)):
  - **Primary** (`btn.primary`): solid near-black (near-white in dark). At most one per view or form.
  - **Secondary** (`btn.secondary`, `outlineCls`): the card surface with a crisp `1px` edge (`ring-ink/25`) that darkens on hover. No translucent washes: the edge must be visible on the page background and on a card. Dense selects, suggestion chips (`chipBtnCls`) and the "More" menu trigger share this look.
  - **Ghost** (`btn.ghost`): no fill until hovered; for low-emphasis actions beside a primary or inside a toolbar. `btn.ghostDanger` is the red first step of a destructive action ("Remove key"); `btnSm.ghostMuted` sets in-page jump links in body text. Never recolour a shared class at the call site: `cx` only joins class names, so which colour wins depends on Tailwind's CSS order, not the order written. Add a variant here instead.
  - **Destructive confirm** (`dangerConfirmBtnCls`): solid red, shown only as the second step of a two-step delete, with the safe choice as a secondary button beside it.
  - **Hover** is quiet everywhere: a faint tint or a darker edge, never a colour flip, never movement, and nothing that appears only on hover. The current page, a selected chip and a pressed button keep their own stronger states.
  - **Disabled**: a disabled primary turns flat grey so it cannot be mistaken for a secondary button; other controls fade to half strength; none react to hover.
  - **Busy**: a button disabled because its own action is running holds a `<Spinner />`, keeps its normal fill and shows a progress cursor. Grey means "not available", never "working".
  - **Selected** (`selectedCls`, `segmentTrackCls`, `navActiveCls`): a filter chip or segment that is on is a raised tile with a firm edge; the current sidebar page or history row gets a plain tint about twice as strong as the hover tint, plus a heavier label. No accent bars or coloured edges on selected rows.
  - Menus, listboxes, toasts and dialogs share one edge (`popoverCls`, `dialogCls`, `overlayCls`).
  - Cards: `rounded-xl`, separated by a `1px` `--border` hairline rather than shadows. The question box (the Ask composer and the landing page's copy of it) is the one exception: a raised card (`bg-popover shadow-composer`), because it is where the next action happens. Menus, toasts and dialogs carry `shadow-pop`.
- **Landing page** (`/`, [`frontend/src/features/landing`](../frontend/src/features/landing)): the product's front door, drawn without the app shell.
  - **Top bar** (`LandingNav`): the logo in the middle, the page's sections on its left, a "Product" menu of the app's pages (real links, each with a line on what it is for) and the FAQ link on its right, then the theme switch and a framed "Open app" button (`btn.frame`) at the far right. It is a framed box (a hairline all round, with a soft shadow once the page scrolls) on a strip of the page colour, spans exactly the content's width so its ends line up with the text below, stays at the top of the window, and tints the link of the section being read. Below `1024px` the links fold into a menu that opens under the bar, over the page.
  - **Question box** (`LandingAsk`): the hero's way in is the app's own question box, styled like the Ask composer (`bg-popover shadow-composer`, a blue inset ring on focus), with a fixed placeholder ("Ask about your data") and an **Ask** button. Enter opens `/ask?q=…`: the Ask page fills its box with the question, never sends it, and takes `q` out of the address. Under the box, the example questions (`chipBtnCls`, the one in force inverted with `chipBtnOnCls`) each fill the box and gather their answer in the dots. Typing stirs the dots.
  - **Centrepiece** (`LandingCloud`, driven by `LandingAsk`): one interactive piece rather than cards. A canvas of a few thousand dots (standing for rows of data) in 3D turns with a sideways drag on a touch screen and is brushed aside by the finger (a mouse passing over it leaves it still), and gathers into the figure of an answer. A click, or the button at its lower right, scatters and regathers it. The figures are the checked answers of the example data the app's "Use sample data" button loads (`features/landing/figures.ts`, from `fixtures/inr_acceptance/expected_answers.json`: net sales ₹3,000, fees ₹100, confirmed payouts ₹2,600), so a visitor can load it and get the same numbers; never show a figure the data doesn't give. The page itself doesn't call them sample data. The drawing has no frame or corner labels: a short hint at its lower left, the button at its lower right, both on the content's edges, and a caption underneath. Under the hero, "Works with" names six real connectors and links to the rest.
  - **First screen**: from `1024px` the headline runs on one line ("Ask your data." upright, "Check every number." in the display face's italic, loaded for the landing page only in `app/page.tsx`) and the drawing's height follows the window (`100svh`), so the bar, headline, question box, examples, drawing and the "Works with" row sit above the fold on a laptop, with a margin under the row rather than the row cut by the window's edge. On phones the headline scales so each of its two lines fits.
  - **Below**: a row of four counted facts about the product (never estimates), "How it works" as one path (`LandingPath`: a line from your data through a read-only copy and approved meanings to a checked answer, with the hero's dots streaming along it; scrolling lights each stage as the stream reaches it and firms up the answer's figure; across the page from `1024px`, down the left edge below that; drawn complete for reduced motion), a short ruled list of reasons to trust the answers, the sources and models as flowing lines of names, questions and answers as native disclosures, one inverted call-to-action band (ink in light mode; in dark mode a raised surface with a hairline edge, since an inverted band there would be a near-white slab), and a plain footer of links. The band's main button says "Ask a question", in line with the hero's Ask button, and leads to the same place. "Why trust it", the connectors and the questions share one layout: heading on the left, content on the right.
  - **Width**: one container for the whole page, the top bar included (`max-w-[1280px]`, `40px` side padding from `1024px`), so every edge lines up and a laptop screen keeps only a modest margin.
  - The page does not replay the app's own screens, never shows queries, avoids card-like panels, and has no crop marks, corner labels or oversized decorative wordmark.
- **Motion**: short and quiet inside the app (entrances 140-240ms; charts draw once: bars grow from the baseline, lines wipe in; dashboard cards arrive a beat apart). There is no loading bar across the top of the page during navigation. The landing page is allowed longer, softer moves (ruling drawn across the hero, headline lines rising, the dot cloud gathering once when scrolled to, facts counting up and sections revealed once), but its first screen is quick: the headline and the question box are in place by about 0.7s, and only the drawing takes longer; after that the cloud only moves when touched. Nothing moves the layout, and all of it is switched off for `prefers-reduced-motion`.
- **Interactive Primitives**:
  - **Ask**: From `1280px` question history is a full-height second rail flush against the sidebar, with a hairline edge and its own scroll, and the conversation is centred in the rest of the width (the Ask page is not capped at `1480px`, so the rail never drifts from the sidebar). Answer prose is `15px` and its paragraphs and lists stop at `68ch`; tables and charts use the column's full width. Until setup is done (an AI provider and approved data), the start screen shows only the setup steps and the question box; the mode switch, dataset picker and `Prefer` link appear once questions can be sent. Quick and Deep are explained under the box, next to the time limit of the one picked. Multi-turn inline conversation thread with a single unified composer (centered top composer on new session; docked bottom follow-up composer in active threads; while an answer waits for a detail, the docked box is the reply to its question, so there is never a second box to type in), inline Limitations callout, `"Removed dataset"` fallback badge, slide-over Evidence drawer, and Export menu (`PDF`, `DOCX`, and semantic `HTML`). **Trust, read first**: a finished answer's verification badge (`Verified`, `Partly verified`, `Needs review`) sits on its heading line, with the checks folded under the answer. The answer leads with its first sentence, a size up and in ink, which carries the key figure in bold with its citation; a figure is never shown pulled out on its own. On the Dashboard, where the figure is shown large for scanning and compared by alerts, that sentence sits directly under it as its label. A failed run shows the server's own words and the one next step that can help: `Open Settings` or `Open Data` for setup problems (in amber), `Retry question` only where a second try can succeed.
  - **Data**: written for someone who has never heard of a snapshot or a metric definition. The page has no outer card: `Add data` sits in the page header (as Dashboard's main action does) and toggles to `Close`, opening the sources right under it. The datasets are a list of plain navigation rows (`navActiveCls` for the open one, a heavier label), whose names wrap to two lines rather than being cut off; only a state that needs attention is named on a row ("Needs approval", "Files missing"), as a dot and a word. The open dataset is one card. "Needs approval" is said once in the list; the dataset's header carries no status pill, and the notice that sends you to the list is quiet (`info`) and hidden on the `What Ask can count` tab, where the list and its `Approve definitions` button already say it. **Add data** leads with the main ways in: `Upload a file`, `Google Sheets` (a sheet shared with a link), and `Try sample data` when the sample isn't imported. Every other source is folded under `More sources (21)`, with search, category chips and a one-line plain description each. A private sheet is reached from the Google Sheets setup ("Sheet is private?…"), and shows up in search, but not in the grid. A dataset has five tabs: `Your data` (the preview, with click-to-inspect cells), `What Ask can count` (each metric as a sentence such as "Adds up amount_inr in fees" that also says which rows it counts, such as "where status is paid", with formulas behind `Show formulas`; editable and filterable, `PATCH /semantics/{id}`), `Columns`, `Notes`, and `Details` (versions plus facts about the import). An approved dataset opens on `Your data`; one still waiting opens on `What Ask can count`, where it's approved. Old `?tab=versions` and `?tab=diagnostics` links open `Details`. The upload keeps `Upload file` and `Paste CSV` as separate drafts.
  - **Dashboard**: In-place single-pin and batch `Re-run`, inline pin renaming, card export menu, alert threshold form, and clear distinction between new-snapshot auto-refresh and scheduled re-runs.
  - **Usage**: Independent chart metric vs `By model` bar metric switchers (the provider filter beside them is a dropdown, so the two never read as one row of chips), costs in dollars with grouping and two decimals ("< $0.01" under a cent; "≥" marks a partly priced amount, "Unknown" a model with no price at all), and gap-filled continuous hourly (`24h`) / daily (`7d`/`30d`/`90d`) timelines.
  - **Settings**: one readable column (`max-w-[920px]`), written for someone who doesn't know what a model or a route is; four sections, each in the section links. **AI providers** comes first: one row per provider with its logo, `Connected` / `Not connected` / `Key unreadable` and, when paused under Advanced, `Paused`. Its models are folded under `Show models (N)`, listed with plain step names (Planning, Analysis, Cross-checks, Review, Writing the answer, Suggestions). `Add key` / `Manage key` opens the key editor inside the row (`Save key`, a "Get a key from …" link, `Check saved key`, confirmed `Remove key`). **Answers** follows: `Prefer` (Balanced, Lower cost, Faster, Higher quality) and `If a model fails` apply as soon as they are chosen. The spending limit and the folded `Choose models for each step` editor are saved with `Save`, under their own "Limits and models" heading below a divider; `Save` and `Discard changes` appear once something there changes, and at rest a line says how changes get saved. The steps are listed in the order an answer goes through them (Planning first). Each provider row's key button has one width, so the row actions line up. That editor shows only models that are switched on for the step, so a default route that names switched-off models can still be edited. Then **Time zone** (applies when chosen; this device's zone sits near the top as `Your time zone`, and renamed zones such as Asia/Kolkata and Europe/Kyiv appear under today's names). **Advanced** comes last and is folded: pause new questions or one provider. A pause asks why; `Resume` is one click. It opens by itself while anything is paused and stays open after a resume.
