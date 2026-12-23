# Dashboards

A workspace has one dashboard to start with and can have up to 50, each with its own name, cards and arrangement. The first one is the default: it opens at `/dashboard` and gets what **Pin to Dashboard** pins. Every other one has its own address, `/dashboard/{dashboard_id}`, and the sidebar lists them once there are two.

## What a card holds

A card is a pinned answer, or one chart of it. Under an answer in Ask:

- **Pin to Dashboard** pins the whole answer to the default dashboard with one click.
- **Pin to…** in the More menu chooses the dashboard, or makes a new one, and what to pin: the whole answer, one chart, or each chart as its own card.
- **Pin chart…** under a chart pins just that chart. It re-runs only its own query, and shows its own dates.

**Asking for a dashboard in chat** ("build me a sales dashboard") has the analyst decide what it should hold, run a query for each card and lay them out with the `propose_dashboard` tool: a one-row result becomes a figure, a longer one a chart or table, the headline figures first. Under the answer the person sees the proposal with each card's figure or chart, can rename it and untick cards, and **Create dashboard** makes it with those cards (`POST /dashboards` with `from_answer`). Nothing is saved before that. Code only checks that every card names a result of that answer; each card then re-runs its own query like a pinned chart.

The same answer or chart is on a dashboard once at most, and a card belongs to one dashboard. **Move to another dashboard…** in a card's More menu takes its schedule, alert and history along. Deleting the question in Ask deletes its cards.

## Arranging a dashboard

**Edit layout** opens a 12-column grid (6 on a tablet, 1 on a phone). Until it is saved the first time, cards are placed by what they show: figures as tiles, one chart or table to half a row, several to a whole one.

| To | Mouse or touch | Keyboard |
|---|---|---|
| Move a card | Drag it (by its handle on a touch screen) | Arrow keys on its handle |
| Resize it | Pull its corner | Shift with an arrow key |
| Take it off | **Take off the dashboard** in its menu | Delete |
| Undo, redo | The buttons in the bar | Ctrl or ⌘ with Z, and with Shift+Z or Y |

- Everything a drag does is also in the card's menu, and each step is read out ("Net sales moved to row 1, column 4").
- **Add** puts in a text card (Markdown), a section with a heading that folds, or a tab. Cards behind a tab load when it is opened.
- Rows never keep gaps: cards rise until they meet the one above. A row grows with what it holds, so no card cuts its content off.
- A phone and a tablet follow the desktop arrangement in reading order until they are given their own.
- Nothing is saved until **Save layout**. Going to another page keeps the draft; closing the browser tab asks first.
- If the dashboard changed in another tab meanwhile, saving is refused (`409 version_conflict`) and the page offers to reload it or to save over it.
- **Earlier versions…** in Options keeps the last 20 arrangements. Restoring one also brings back the cards taken off since.

| Piece | Where |
|---|---|
| Moving, resizing and settling cards on the grid | `frontend/src/features/dashboard/grid.ts` |
| Sections, tabs and what each screen size shows | `frontend/src/features/dashboard/layout.ts` |
| Limits on a saved layout | `backend/app/api/schemas.py` |
| Tables: `dashboards`, `dashboard_versions`, and `dashboard_id` and `part` on `pins` | migration `0020` |

## Opening a dashboard and keeping it current

A dashboard opens from what is stored: `GET /pins` runs no query. A card that has no figures yet (a dashboard just made from chat), or whose answer was asked again since, is worked out after the reply, four at a time, and is marked `card_building` meanwhile; the card shows a placeholder until then. A card whose dates follow the calendar and whose figures are from an earlier day is re-run the same way (trigger `open`), so "last 7 days" is right the first time it is opened each day. Each card is worked on once, however many people open the dashboard.

With 12 cards made from chat and 0.3 s per query, the page used to appear after 3.8 s; it now appears after about 30 ms and the cards fill in about a second later.

An open dashboard follows `GET /dashboards/{dashboard_id}/events`, a server-sent event stream:

| Event | Data | The page then |
|---|---|---|
| `pins` | `changed` and `removed` pin ids | fetches only those cards with `GET /pins?dashboard_id=…&pin_ids=…` and drops the removed ones |
| `dashboard` | `layout_version` | reloads the dashboard: its name, arrangement or default changed |
| `gone` | | the dashboard was deleted; the stream ends |

The stream looks at the dashboard again whenever the workspace is told that something changed: a card was built or re-run, a run finished, a pin or dashboard was saved. On PostgreSQL, triggers on `pins`, `dashboard_cards`, `dashboards` and a run's `status` send `NOTIFY stitch_workspace_changes` (migration `0022`), and each API process listens, so a change made by the worker or another API process reaches every open page. A change that is told but makes no difference to the dashboard sends nothing. Every 15 s without news the stream sends a heartbeat and looks anyway. Without the stream (a proxy that drops it), the page falls back to checking every 5 s, and only while a card is being worked out or re-run.

| Piece | Where |
|---|---|
| Building cards after the reply | `CardWarmer` in `app/api/card_service.py` |
| Telling open dashboards, listening to PostgreSQL | `app/api/dashboard_changes.py` |
| What the stream compares | `PgDashboardRepository.marks` |
| The page side | `useDashboardChanges` in `frontend/src/lib/api/dashboards.ts` |

## Editing with JSON Patch, and undo

A dashboard is also one JSON document that can be changed in small steps:

```json
{
  "name": "Weekly sales",
  "description": "",
  "layout": {"tabs": [...]},
  "cards": {"pin_3f2a91c0de": {"title": "Net sales", "chart": "auto"}}
}
```

`layout` is the arrangement described above (null until it is arranged), and `cards` holds every card on the dashboard by its pin id, with its title and how its charts are drawn (`auto`, `bar`, `line` or `area`). `PATCH /dashboards/{dashboard_id}/document` takes RFC 6902 operations (`add`, `remove`, `replace`, `move`, `copy`, `test`) and the `version` they were written against:

```json
{"version": 7, "summary": "Show Net sales as bars", "operations": [{"op": "replace", "path": "/cards/pin_3f2a91c0de/chart", "value": "bar"}]}
```

- **Only what the operations name changes.** Every other card keeps its id, title, look, place and history, because nothing else is written.
- **All or nothing.** The operations are applied to a copy; the result must be a valid dashboard (the same rules as a saved arrangement, a title on every card, a free name) or nothing is saved and the answer says which operation or field failed (`422`). A `version` that is no longer current is refused with `409 version_conflict`.
- **Cards.** Removing a key from `cards` takes the card off, like **Take off the dashboard**; a card can only be added back if it was taken off this dashboard. New cards come from pinning answers.

**Undo and redo.** Every change to the document, every saved arrangement and every restored version is kept as a forward and a backward patch (`dashboard_edits`, migration `0023`, the newest 50 per dashboard). `POST /dashboards/{dashboard_id}/undo` applies the backward patch of the latest change and `…/redo` the forward patch of the latest undone one, both with the current `version`. Each patch starts with `test` operations on what it replaces, so undo refuses (`409`) instead of overwriting a change made in the same place since, while a change elsewhere on the dashboard doesn't stand in its way. A new change after an undo drops what could have been redone. `GET …/document` returns the document, its `version`, and the `undo` and `redo` that are waiting, each with its summary.

**From chat.** The analyst (Quick, and the Deep data specialist) has two typed tools: `read_dashboard` lists the dashboards or returns one as the document above with its `version` and the question behind each card, and `edit_dashboard` sends JSON Patch operations, the `version` it read and a short `summary`. "Make that a bar chart" becomes one `replace` of `/cards/<pin id>/chart`. The model decides what to change; the code only checks the operations and the resulting document, as for the page, and a refusal comes back to the model as an error it can fix (an old `version` asks it to read again). The change is saved at once with the source `assistant`, the answer shows it with **Undo**, and open dashboards update.

On the page, **Rename title…** and **Chart type…** in a card's More menu are such patches, and **Undo** and **Redo** at the top of the dashboard (Ctrl or ⌘ with Z, and with Shift+Z or Y) walk through them, along with saved arrangements.

| Piece | Where |
|---|---|
| Applying and inverting patches | `app/domain/json_patch.py` |
| The tools for the model | `app/application/services/dashboard_desk.py` |
| The document, checks and the edit history | `PgDashboardRepository` in `app/adapters/persistence/repositories/dashboards.py`, `DashboardDocumentIn` in `app/api/schemas.py` |

## Cards re-run their own queries

Pinning an answer keeps the typed queries behind it, so a card can be brought up to date without asking the AI again. **Re-run**, **Re-run on new data** and daily or weekly schedules all run those saved queries: no model call, no run, nothing counted against the daily limits.

| Piece | Where |
|---|---|
| The definition of a card (`CardSpec`): its queries, calculated values, headline, figures, charts, tables and dates | `app/domain/cards.py` |
| Building a definition from an answer's cited evidence | `app/application/services/card_spec.py` |
| Running a definition on a snapshot | `app/application/services/card_executor.py` |
| Comparing the headline with an earlier period | `app/application/services/card_kpi.py` |
| Loading, storing and refusing | `app/api/card_service.py`, `app/api/routes/cards.py` |
| Tables: `dashboard_cards` (one per pin) and `card_results` (one row per re-run) | migration `0019` |

- **The definition matches the answer.** A card is built from the evidence the answer cites. Its headline and figures are the cells the answer check tied each figure to (`Answer.figures`: the figure as written, its evidence id, row, column, value and the power of ten its word or letter stands for); the first figure in bold is the headline. An answer that was not checked falls back to matching its bold figure against the cited cells by value. It is kept only if running it on the answer's own data gives the answer's headline figure. Otherwise the card is labelled "Re-runs by asking the AI" and behaves as pins did before.
- **Newest data.** A re-run uses the newest approved snapshot of the same source and finds tables and columns by name. If a table or column is gone, or a column changed type, the re-run is refused with the reason (`409 card_refused`), the card keeps its last figures, and it offers **Ask again**. Asking again writes a new answer with the AI and rebuilds the card from it.
- **Rows are followed by meaning, not position.** "The leading region" is whoever leads now, "north" stays north, and "the latest month" moves with the data.
- **Definitions.** A card uses the metric definitions approved for the snapshot it runs on. When one changed since the last re-run, the card says what it was and what it is now.
- **History.** Up to 400 results are kept per card, the newest 30 with their queries and rows. The same data and definition give the same `result_hash`.
- **Evidence.** Every figure, chart and table opens the query and rows behind it, and a calculated figure lists the values it was worked out from.

### Dates

A card rolls forward when every query behind it carries a relative `period` ("last month", "past 30 days", "this year so far") and every date in its queries matches a period of that unit and count in the workspace's business time zone (`app/domain/periods.py`). The model sets `period` on `run_query_ir` (`kind` relative or fixed, with `unit` and `count`); the app never reads dates out of the question's words. "Last month" pinned in December shows January's last month in January. Anything else keeps its dates and is labelled "Fixed dates". **Dates follow the calendar** in the card's More menu switches between the two when the dates can be matched to a period.

### Comparison and trend

A card whose headline is one metric over one period also shows how it moved: the change from an earlier period, both date ranges, and a line of the last 12 periods or more. This works for an aggregate, a period comparison, one group, a sum of groups, the latest point of a trend, or a change between two of these. The two extra queries are ordinary evidence, so the earlier figure and the line open the query and rows behind them. An all-time figure, a "best month" and a ratio have nothing to compare with yet.

- **Which period.** The one the answer compared with, otherwise the period before. **Compare with…** in the More menu also offers the same dates a year earlier, fixed dates such as a launch week, or nothing. A year earlier is 52 weeks for a weekly card, so weekdays line up.
- **Fair ranges.** An unfinished period is compared with the same number of days: month to date on 20 December is set against 1–20 November. A whole month is compared with a whole month, whatever their lengths. If the answer itself set an unfinished period against a whole one, the comparison is cut to match, or shown without a judgement and with the note "This compares 21 days with 30."
- **How far the data goes.** Days after the last row count as missing data only when that many silent days would be unusual for the table (under 1% likely at its usual rate). Then the period ends where the data does, and the card says so. Earlier dates the data doesn't reach are not compared.
- **Small starts.** From zero the card says "New". Below zero, or when the change is ten times or more, it shows the amount instead of a percentage. A percentage moves in points.
- **Good or bad.** Green and "better than", or red and "worse than", follow the metric's `polarity` in the [semantic layer](semantic-layer.md). Otherwise it follows the `polarity` the model set on the metric in `run_query_ir`, judged with the query's filters, so a metric that keeps only refunded rows is bad news when it rises; the model's judgement also wins when the query narrows an approved metric with filters of its own. When nobody said, the change is shown without a judgement.

If an extra query fails, the card keeps its figures and leaves out what that query was for.

### API

| Endpoint | Purpose |
|---|---|
| `GET /dashboards`, `POST /dashboards` | The dashboards, and a new one. `copy_of` copies the cards and arrangement of another; `from_answer` (`run_id` and `cards` with `part` and `title`) makes one from the cards an answer proposed. |
| `GET`, `PATCH`, `DELETE /dashboards/{dashboard_id}` | One dashboard with its layout. `default` works as an id. `{"is_default": true}` makes it open first; the default can't be deleted. |
| `PUT /dashboards/{dashboard_id}/layout` | Save an arrangement: `layout_version` as it was read, `layout`, and `removed_pin_ids` for cards taken off |
| `GET /dashboards/{dashboard_id}/versions`, `POST …/versions/{version}/restore` | Earlier arrangements |
| `GET /pins` | Every card, or with `dashboard_id` and `tab_id` only those of a dashboard or one of its tabs, and with `pin_ids` only those cards |
| `GET /dashboards/{dashboard_id}/events` | What changes on the dashboard, as server-sent events |
| `GET`, `PATCH /dashboards/{dashboard_id}/document` | The dashboard as one document, and RFC 6902 changes to it |
| `POST /dashboards/{dashboard_id}/undo`, `…/redo` | Take back the latest change, or make the latest undone one again |
| `POST /pins` | Pin an answer. `dashboard_id` chooses the dashboard, and `part` one chart by its evidence id. |
| `POST /pins/refresh` | Re-run the cards in `pin_ids`, or without it every card with newer data |
| `POST /pins/{pin_id}/refresh` | Re-run. `{"ask_again": true}` asks the AI instead. `refresh_run_id` is null when the saved queries did the work. |
| `POST /cards/{card_id}/execute` | Re-run one card and return its result. With `filters`, return a filtered look that isn't stored. |
| `PATCH /cards/{card_id}` | `{"dates": "rolling"}` or `{"dates": "fixed"}`, and what to compare with: `{"compare": {"mode": "previous_period"}}`, `previous_year`, `answer`, `none`, or `baseline` with `start` and `end` |
| `GET /cards/{card_id}/results` | Past results, newest first |
| `GET /cards/{card_id}/results/{result_id}/evidence/{evidence_id}` | The query and rows behind one figure |

All paths start with `/api/v1/workspaces/{workspace_id}`.
