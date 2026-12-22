# Dashboards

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

- **The definition matches the answer.** A card is built from the evidence the answer cites. It is kept only if running it on the answer's own data gives the answer's headline figure. Otherwise the card is labelled "Re-runs by asking the AI" and behaves as pins did before.
- **Newest data.** A re-run uses the newest approved snapshot of the same source and finds tables and columns by name. If a table or column is gone, or a column changed type, the re-run is refused with the reason (`409 card_refused`), the card keeps its last figures, and it offers **Ask again**. Asking again writes a new answer with the AI and rebuilds the card from it.
- **Rows are followed by meaning, not position.** "The leading region" is whoever leads now, "north" stays north, and "the latest month" moves with the data.
- **Definitions.** A card uses the metric definitions approved for the snapshot it runs on. When one changed since the last re-run, the card says what it was and what it is now.
- **History.** Up to 400 results are kept per card, the newest 30 with their queries and rows. The same data and definition give the same `result_hash`.
- **Evidence.** Every figure, chart and table opens the query and rows behind it, and a calculated figure lists the values it was worked out from.

### Dates

A card rolls forward when the question used a relative period ("last month", "past 30 days", "this year so far") and every date in its queries matches that wording in the workspace's business time zone (`app/domain/periods.py`). "Last month" pinned in December shows January's last month in January. Anything else keeps its dates and is labelled "Fixed dates". **Dates follow the calendar** in the card's More menu switches between the two when the dates can be matched to a period.

### Comparison and trend

A card whose headline is one metric over one period also shows how it moved: the change from an earlier period, both date ranges, and a line of the last 12 periods or more. This works for an aggregate, a period comparison, one group, a sum of groups, the latest point of a trend, or a change between two of these. The two extra queries are ordinary evidence, so the earlier figure and the line open the query and rows behind them. An all-time figure, a "best month" and a ratio have nothing to compare with yet.

- **Which period.** The one the answer compared with, otherwise the period before. **Compare with…** in the More menu also offers the same dates a year earlier, fixed dates such as a launch week, or nothing. A year earlier is 52 weeks for a weekly card, so weekdays line up.
- **Fair ranges.** An unfinished period is compared with the same number of days: month to date on 20 December is set against 1–20 November. A whole month is compared with a whole month, whatever their lengths. If the answer itself set an unfinished period against a whole one, the comparison is cut to match, or shown without a judgement and with the note "This compares 21 days with 30."
- **How far the data goes.** Days after the last row count as missing data only when that many silent days would be unusual for the table (under 1% likely at its usual rate). Then the period ends where the data does, and the card says so. Earlier dates the data doesn't reach are not compared.
- **Small starts.** From zero the card says "New". Below zero, or when the change is ten times or more, it shows the amount instead of a percentage. A percentage moves in points.
- **Good or bad.** Green and "better than", or red and "worse than", follow the metric's `polarity` in the [semantic layer](semantic-layer.md). Without an approved metric it is read from the names, and a metric that counts only refunded or cancelled rows is bad news when it rises. When neither says anything, the change is shown without a judgement.

If an extra query fails, the card keeps its figures and leaves out what that query was for.

### API

| Endpoint | Purpose |
|---|---|
| `POST /pins/{pin_id}/refresh` | Re-run. `{"ask_again": true}` asks the AI instead. `refresh_run_id` is null when the saved queries did the work. |
| `POST /cards/{card_id}/execute` | Re-run one card and return its result. With `filters`, return a filtered look that isn't stored. |
| `PATCH /cards/{card_id}` | `{"dates": "rolling"}` or `{"dates": "fixed"}`, and what to compare with: `{"compare": {"mode": "previous_period"}}`, `previous_year`, `answer`, `none`, or `baseline` with `start` and `end` |
| `GET /cards/{card_id}/results` | Past results, newest first |
| `GET /cards/{card_id}/results/{result_id}/evidence/{evidence_id}` | The query and rows behind one figure |

All paths start with `/api/v1/workspaces/{workspace_id}`.
