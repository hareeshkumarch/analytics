# Semantic layer: approved metrics

Approved metric definitions are what Ask computes from, not only labels shown next to the answer.

## What a definition is

Each metric in a semantic version (`definitions_json.metrics[]`) has:

| Field | Meaning |
|---|---|
| `metric_id` | Stable id. Proposals use `<table>__<column>__sum` and `<table>__row_count`; user metrics use `custom_<hex>`. |
| `display_name`, `unit`, `currency` | What people see. Editable. |
| `grain` | The table the metric is computed over. |
| `func`, `field_id` | The aggregate: `sum`, `avg`, `min`, `max`, `count`, `count_distinct`, over a column, or `count` over `*` for a row count. Older definitions only have `expression`; it is parsed (`SUM(col)`, `COUNT(DISTINCT col)`, `COUNT(*)`). |
| `filters` | Built-in conditions, AND-joined, in the query IR's filter shape (`field_id`, `op`, `value`). For example net sales = `sum(amount)` where `status = paid`. |
| `polarity` | Whether a rise is good news: `higher_is_better`, `lower_is_better` or `neutral`. Stored when someone sets it under "If it goes up" on the Data page; until then it is read from the name, the table and the filters (`app/domain/polarity.py`). |
| `expression` | Readable form shown in the Data page, e.g. `SUM(amount_inr) WHERE status = 'paid'`. |

## How queries use them

- `inspect_schema` lists approved metrics with their `metric_id`, table, calculation and filters.
- A metric in `run_query_ir` (aggregate `metrics[]`, or `metric` in compare_periods, contribution_breakdown and trend) can be `{"alias": ..., "metric_id": ...}` instead of `func` + `field_id`.
- `resolve_metric_refs` (`backend/app/application/services/semantic_metrics.py`) expands the id into the stored `func`/`field_id` and adds the metric's filters to the query before it is compiled. The compiler and its SQL checks are unchanged, so an approved metric can do nothing a hand-written query couldn't.
- Rules: only the run's approved definitions resolve; the query's `table_id` must be the metric's table; metrics with different built-in filters can't share one query (the filters apply to the whole query), so they go in separate queries.
- Evidence records the metric ids used (`metric_ids`), so an answer can show which approved definition produced a figure. Queries written with `func` + `field_id` that match a definition exactly are still tagged as before.
- The agents' prompt tells them to use `metric_id` whenever an approved metric fits the question.

## Editing

`PATCH /api/v1/workspaces/{ws}/semantics/{snapshot_id}` accepts, besides renames and removals, `add_metrics[]`: name, table, func, column (or `*` for counting rows), up to 5 filters, unit, currency and polarity. Each new metric is compiled against the snapshot's schema before it is saved, so an unknown column, a sum of text or a bad filter is refused with a message. Any edit makes a new, unapproved version, as before.

## Re-import

A new snapshot of the same source starts from the previous version's definitions instead of fresh proposals: renamed, user-added and filtered metrics carry over when their table and columns still exist. New columns get proposals; proposals the user removed before stay removed. The new version still needs approval, because new data can change what a definition means.

## Still missing

Compared with mature semantic layers (dbt MetricFlow, Cube, LookML, Snowflake semantic views):

- Dimensions with approved names and allowed groupings; synonyms ("sales" = "revenue").
- Relationships between tables and join paths; every metric is single-table.
- Derived metrics (ratios of metrics, e.g. refund rate) and time-relative metrics.
- Verified example questions with checked answers.
- Enforcement: queries may still use `func` + `field_id` directly. Requiring approved metrics for figures would be a policy switch on top of this.
