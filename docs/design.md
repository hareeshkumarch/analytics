# Design System — Ledgerline

Ledgerline's interface is a warm minimalist neutral, close to editorial monochrome: a warm off-white canvas (`#F7F6F2`), crisp white cards (`#FFFFFF`) separated by hairline borders (`#E6E4DF`) rather than shadows, stone-grey secondary text, and near-black (`#111111`) for primary text and every call to action. There is no bright brand colour; hierarchy comes from contrast between `#111111` and the stone greys.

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

### Semantic Status & Data Palette

- **Success (`ok`)**: `#006C10` text on `#CAECC8` tint (`#90DA8E` on `#123B13` dark)
- **Warning (`warn`)**: `#794C02` text on `#F9DCA4` tint (`#FBB315` on `#442800` dark)
- **Error (`err`)**: `#A42528` text on `#FBD4D4` tint (`#F7A7A7` on `#601314` dark)
- **Chart Series**: `--data-1` (`#257DE0`), `--data-2` (`#C2652A`), `--data-3` (`#B0407A`)

---

## Typography

Loaded via `next/font/google` in [`frontend/src/app/layout.tsx`](../frontend/src/app/layout.tsx):

- **Sans (`--font-inter`)**: `Inter` — UI controls, dense tables, navigation, and Markdown body prose (`14px`–`15px` desktop, `16px` input font size below `640px` to prevent iOS Safari focus auto-zoom).
- **Display (`--font-newsreader`)**: `Newsreader` — Editorial serif for primary empty-state and page headings (`28px`–`32px`, light-to-medium weight `360`–`500`).
- **Mono**: `JetBrains Mono` / `ui-monospace` — SQL queries, snapshot IDs, metric expressions, and trace logs.
- Numeric tables, metrics, and axis ticks use `tabular-nums`.

---

## Layout & Component Geometry

- **Application Shell (`AppShell`)**:
  - Desktop left navigation rail (`md:w-[216px]` expanded, `md:w-[52px]` collapsed) with Logo, interactive **WorkspaceSwitcher** (`GET`/`POST /api/v1/workspaces`), Primary Navigation (`Ask`, `Data`, `Dashboard`, `Usage`, `Settings`), and `ThemeToggle`.
  - Mobile (`< 768px`): sticky compact top bar with Logo, WorkspaceSwitcher, and ThemeToggle, paired with a bottom tab bar.
- **Control Sizing & Radii** (one scale in [`frontend/tailwind.config.ts`](../frontend/tailwind.config.ts); change the look there, never at a call site):
  - Sharp corners: `rounded-md` `3px` for buttons, fields, chips and selects; `rounded-lg` `4px` for menus and inner panels; `rounded-xl` `6px` for cards and dialogs. Only status badges, dots and avatars are pills (`rounded-full`), so a pill always means "status" and a rectangle always means "action".
  - Default buttons and inputs (`btn`, `inputCls`, `RichSelect`): `32px`. Compact controls (`btnSm`, `inputSmCls`, dense `RichSelect`, filter chips): `28px` from `640px` up. Controls that share a row share a height.
- **Buttons** (all defined in [`frontend/src/components/ui.tsx`](../frontend/src/components/ui.tsx)):
  - **Primary** (`btn.primary`): solid near-black (near-white in dark). At most one per view or form.
  - **Secondary** (`btn.secondary`, `outlineCls`): the card surface with a crisp `1px` edge (`ring-ink/25`) that darkens on hover. No translucent washes: the edge must be visible on the page background and on a card. Dense selects, suggestion chips (`chipBtnCls`) and the "More" menu trigger share this look.
  - **Ghost** (`btn.ghost`): no fill until hovered; for low-emphasis actions beside a primary or inside a toolbar.
  - **Destructive confirm** (`dangerConfirmBtnCls`): solid red, shown only as the second step of a two-step delete, with the safe choice as a secondary button beside it.
  - **Disabled**: a disabled primary turns flat grey so it cannot be mistaken for a secondary button; other controls fade to half strength; none react to hover.
  - **Busy**: a button disabled because its own action is running holds a `<Spinner />`, keeps its normal fill and shows a progress cursor. Grey means "not available", never "working".
  - **Selected** (`selectedCls`, `segmentTrackCls`, `navActiveCls`): a filter chip or segment that is on is a raised tile with a firm edge; the current sidebar page or history row gets a plain tint about twice as strong as the hover tint, plus a heavier label. No accent bars or coloured edges on selected rows.
  - Menus, listboxes, toasts and dialogs share one edge (`popoverCls`, `dialogCls`, `overlayCls`).
  - Composer & cards: `rounded-xl`, separated by a `1px` `--border` hairline rather than shadows.
- **Landing page** (`/`, [`frontend/src/features/landing`](../frontend/src/features/landing)): the product's front door, drawn without the app shell.
  - **Top bar** (`LandingNav`): the logo in the middle, the page's sections on its left, a "Product" menu of the app's pages (real links, each with a line on what it is for) and the FAQ link on its right, then the theme switch and a framed "Open app" button (`btn.frame`) at the far right. It sits between two hairlines with a crop mark at each corner (`CornerMarks`) rather than in a box, stays at the top of the window, and tints the link of the section being read. Below `1024px` the links fold into a menu that opens under the bar, over the page.
  - **Centrepiece** (`LandingCloud`): one interactive piece rather than cards. A canvas of a few thousand dots (standing for rows of data) in 3D turns with the pointer or a sideways drag, is brushed aside by the pointer, and gathers into the figure of an answer. A click, or the button in its corner, scatters and regathers it; the example questions under it (`chipBtnCls`, the one in force inverted with `chipBtnOnCls`) each bring their own answer. It is laid out like a figure on a printed sheet: crop marks, a small note in each corner, a caption underneath.
  - **First screen**: from `1024px` the headline runs on one line and the drawing's height follows the window (`100svh`), so the bar, headline, drawing, caption and questions all sit above the fold on a laptop. On phones the headline scales so each of its two lines fits, and the two buttons stack at one width.
  - **Below**: a row of four counted facts about the product (never estimates), three numbered steps, a short ruled list of reasons to trust the answers, the sources and models as flowing lines of names, questions and answers as native disclosures, one inverted call-to-action band, and a footer that ends in the name set very large and very faint.
  - The page does not replay the app's own screens, never shows queries, and avoids card-like panels. Crop marks are the page's only framing device: use them for the bar and the drawing, not as general decoration.
- **Motion**: short and quiet inside the app (entrances 140-240ms; charts draw once: bars grow from the baseline, lines wipe in; dashboard cards arrive a beat apart). There is no loading bar across the top of the page during navigation. The landing page is allowed longer, softer moves (ruling drawn across the hero, headline lines rising, the dot cloud gathering once when scrolled to, facts counting up and sections revealed once); after that the cloud only moves when touched. Nothing moves the layout, and all of it is switched off for `prefers-reduced-motion`.
- **Interactive Primitives**:
  - **Ask**: Multi-turn inline conversation thread with a single unified composer (centered top composer on new session; docked bottom follow-up composer in active threads), inline Limitations callout, `"Removed dataset"` fallback badge, slide-over Evidence drawer, and Export menu (`PDF`, `DOCX`, and semantic `HTML`).
  - **Data**: Tabbed upload (`Upload file` / `Paste CSV`) preserving separate drafts, editable & filterable proposed metric definitions (`PATCH /semantics/{id}`), and click-to-inspect cell viewer modals in `PreviewTab`.
  - **Dashboard**: In-place single-pin and batch `Re-run`, inline pin renaming, card export menu, alert threshold form, and clear distinction between new-snapshot auto-refresh and scheduled re-runs.
  - **Usage**: Independent chart metric vs `By model` bar metric switchers and gap-filled continuous hourly (`24h`) / daily (`7d`/`30d`/`90d`) timelines.
  - **Settings**: one readable column (`max-w-[920px]`). **Model providers** comes first: each provider's row shows its status and its models with what they are used for, and `Add key` / `Manage key` opens the key editor inside that row (`Save key`, `Test saved key`, confirmed `Remove key`). **Routing** follows: `Routing preset` and `Fallback` apply as soon as they are chosen (their hints say so), while the cost limit and per-role models are saved with the always-visible `Save routing` button. Then **Business time zone** (applies when chosen) and **Incident controls**.
