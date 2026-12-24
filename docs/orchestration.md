# Orchestration

## Runtime path

`InvestigationOrchestrator.execute_local()` compiles and invokes a LangGraph workflow. The graph
prepares a ready task batch, dispatches its specialists, records results, and routes completed Deep
runs through evidence review and bounded remediation. `DeterministicSupervisor` remains the domain
authority for DAG readiness and task/tool budgets; ready specialists run concurrently in a
`ThreadPoolExecutor`.

Quick and Deep differ in who does the work, and no word list picks between them or guesses what a message
means: the model reads it. Both start from the same description of the dataset (`dataset_card.py`): today's
date, every table and column with its values or date range, the agreed metrics and the workspace notes. A
dataset too wide to describe in full names what was left out, and only then are the agents offered
`inspect_schema`.

### Quick: one analyst

Quick has no planning step. One analyst (`DirectAnswer` in `deep_agent_runtime.py`) talks to the person
directly: it gets the dataset description, the earlier turns and the question, keeps `run_query_ir` and
`calculate` until it is done, and its reply is streamed as the answer. A message that needs no figures (a
greeting, a question about the data itself, thanks) simply gets a reply, whatever language it is in. When
two readings of a question would give different figures it can call `ask_user` once: the run pauses as
`awaiting_input`, and the person's answer arrives as the result of that call in the same conversation, with
the earlier results still usable and a second full allowance of calls and queries.

### Conversations and kept rules

Every run reads the earlier turns of its conversation, up to 30: each question, the latest three answers in full
and older answers shortened, so a rule given in the first message still counts in the tenth. A rule meant to
outlast the conversation ("leave out test orders", "revenue means after refunds") is kept with the `remember`
tool, which the Quick analyst, the Deep planner and its specialists have whenever the run has a dataset. The
model decides when a message gives such a rule; code only checks the length, skips a note that is already
kept and saves it as a dataset note (`dataset_notes.py`, at most 20 per source). Notes are read on every run,
so the rule reaches new conversations and every version of the source. The answer shows "Kept for later
questions" with an Undo, and the Data page lists the notes.

A change the person asks for on a dashboard they already have ("make that a bar chart") goes through
`read_dashboard` and `edit_dashboard` (Quick analyst and Deep data specialist): RFC 6902 operations on the
dashboard document, checked like any other edit and undoable from the answer or the dashboard. See
[dashboards](dashboards.md#editing-with-json-patch-and-undo).

### Talking while it works, what is on screen, and flipped assumptions

These three let a person steer an answer without starting over. Each is typed on the wire and decided by the model,
never read out of the question's words (`conversation.py`, `api/run_context.py`).

- **Adding to a running answer.** The follow-up box stays open while an answer is written. A message sent then goes
  to `POST /runs/{run_id}/messages`, is kept on the run (`orchestration_json.added_messages`, at most 5) and shows
  in the thread as `message.added`. The analyst gets it on its next tool result as `person_added_while_you_worked`.
  If it arrives after the reply is written, the run closes its inbox and continues the same analyst conversation
  with the messages, rewriting the reply before it is checked; Deep passes them to the composer. A message the run
  could not take in is named in the answer's limitations. Once the inbox is closed the route answers 409 and the
  Ask screen asks the message as the next question when the answer finishes. `message.applied` marks each message
  the analyst has.
- **Asking about a chart or card.** "Ask about this" on a chart, or "Ask about this card" on a dashboard, sends a
  typed `about` reference (`answer_result` with run and evidence id, or `dashboard_card`). The server resolves it to
  the stored result: the analyst gets an `<on_screen>` block with its title, query, columns and, unless the data
  policy withholds them, its rows; the result is added to the run's evidence so it can be cited and used by
  `calculate`.
- **Flippable assumptions.** Where a question leaves room (no period, which rows count, what a measure means, the
  level of detail), the analyst calls `state_assumptions` with the reading it took, up to three others and the
  results that rest on it. Code checks the topic, the lengths, that the readings differ and that the results
  exist. The answer shows them as chips; a tap starts a follow-up with `flip` (assumption id and choice), the server
  checks it against the earlier answer, and the analyst gets `<changed_assumption>` and answers the same question
  again with that one reading changed. Later turns read the flip, what was on screen and the added messages as part
  of the question.

### Why a figure changed

`explain_change` answers "why did it go up or down" in code (`why_changed.py`). It takes the figure (sum, count,
average, or a sum or count `per` another), two inclusive periods and up to six columns. For each column it runs two
`compare_periods` queries (the figure and its weight) and splits the change across the column's values with a
symmetric Kitagawa decomposition, so the parts add up to the change exactly:

- a ratio or average splits into **mix** (values gaining or losing share of the weight) and **rate** (the figure
  moving inside each value);
- a sum or count splits into **volume** (more or fewer rows) and **rate** (more or less per row).

Values with less than `min_share` (2% by default) of the rows in both periods are pooled. Each value gets
`beyond_size`: how much more it moved the figure than an even change would give it. A column explains the change
when one value pushed at least a quarter of it beyond its size, or (for a ratio) when mix carries a quarter;
otherwise it is ruled out, and the result says so. Drivers are the values that pushed at least a tenth of the change
beyond their size. The result is one piece of evidence with a row per column and per driver, charted as mix or
volume against rate. The usual data policy applies: when a column picks out single records the rows are withheld
from the model like any other query.

### Deep: a plan, specialists and a review

The planner returns a validated, bounded `PlanDAG`; the supervisor owns DAG readiness, task limits and tool
budgets. A message that needs no data gets the planner's own reply instead of a plan. Model calls use the
existing `RoutingService`, while analytics tools stay bound to `AnalyticsToolbox` and its typed QueryIR,
read-only execution, evidence capture and call limits.

Specialists are offered only the approved analytics tools. They get no subagents, so Deep Agents' `task` tool
is never sent, and the harness profile excludes it along with the general-purpose subagent, filesystem tools,
shell and interpreter. The evidence reviewer returns a structured approval, gaps and contradictions; an
approval counts only when the reviewer ran a query of its own. When a review is rejected and the budget
allows, the planner sees the gaps, contradictions and findings and decides the next step: one remediation
task (a data or reconciliation specialist with its own objective) followed by an automatic re-review, or
stopping with a reason that becomes an answer limitation. An unusable planner reply falls back to a
data-specialist remediation, and any planner fallback is flagged in `plan.updated` (`fallback`) and in the
answer's limitations. The replan decision uses the provider's native structured output (`REPLAN_SCHEMA`). The
planner and reviewer keep their tool-using Deep Agents turn, because most models can't combine tools with
structured output; when that reply isn't valid JSON, one structured repair call converts it with
`PLAN_SCHEMA` or `REVIEW_SCHEMA` before the run falls back. The planner repair runs only when model calls
remain for at least one task. A deterministic evidence check still blocks a step that states figures without
citing query evidence; a step that reports no figures is not sent back for remediation. The answer composer
receives only specialist findings, validated claims and open points, and cannot access dataset tools.

### Checking the answer

No answer is called verified because its writer says so. `answer_check.py` splits the finished text into
passages, marks every number in it, and sends both to a second model (the evidence reviewer's model, or the
planner's when no other can write structured output) together with every query and its rows. The model fills in
`ANSWER_CHECK_SCHEMA`:

- for each number, where it comes from: the result cell it is about, or the cells it is a sum, share,
  difference or percent change of;
- for each passage, whether the results bear it out;
- whether the whole question is answered, which of the plan's criteria are met, and the questions the person
  could ask next.

A value the data policy keeps from the model appears in the reply as a placeholder (see `docs/security.md`);
the check reads it as "value of E2.r0.amount", judges only the words around it, and flags a placeholder that
names no row and column of a result. The app fills the values in after the check.

Code then does the comparing: it reads the number as written (separators, "1.2 crore", percent, "more than"),
works out what the named cells give, and compares value, rounding, sign and direction. It also refuses a
number whose sentence names another group than the cell does, a sum over a list that was cut off, and a
citation of the wrong result. Deciding what a sentence means is the model's part; code only compares.
Every figure the model tied to one cell, and that compared right, is stored with the answer (`Answer.figures`)
together with the power of ten the model read, so a card or an alert later starts from that cell and not
from the text.

Reading the text needs no patterns: `text_scan.py` is a small hand-written scanner for evidence ids,
citations, placeholders, ISO dates, numbers, Markdown list markers, bold and sentence ends. The frontend reads
Markdown the same way (`lib/scan.ts`, `lib/markdownBlocks.ts`), and both sides have a test that fails on any
regular expression, tests included. Meaning comes from typed fields rather than names: each query result lists its
`additive_columns` (sums and counts), so an evidence table totals only those, never a column whose name sounds summable.

An answer with a problem, or one that leaves out part of the question, goes back to its writer once with the
findings. In Quick that is the same conversation, still with its query tools; in Deep the composer writes
again. The new text is checked again, and whatever is still wrong is shown with the answer. The run then ends
with one of these outcomes:

| Outcome | Shown as | When |
|---|---|---|
| `success` | Verified | Results were used, the check found nothing wrong, the question is answered and the plan's criteria are met |
| `partial_success` | Partly verified | Nothing is wrong, but part of the question, a criterion or a planned step is open, or the reviewer objected |
| `needs_review` | Needs review | The check found a number or statement the results don't support, or the reviewer found a contradiction |
| `unchecked` | Not checked | No model could check the answer, or its report was unusable twice |
| `insufficient_data` | Not enough data | The answer rightly says that the data doesn't hold what was asked |
| `answered` | no badge | There was nothing to check, for example a reply to a greeting |

The check is the one step no budget may skip: model calls, tokens and time are set aside for it (see
Budgets). It appears as the steps `check` and `correct` in `task.status` events. The last word is still a
model's: the comparison catches a wrong number whatever the model thinks of it, but a wrong statement without
a number is only found if the checking model sees it.

### Joins and guards

A query can bring in columns of other tables through `lookups`: each names a table, a column of the queried table
(`on`) and the matching column of the other (`key`), and the looked-up columns read as `table.column` wherever a
column goes. The compiler turns them into a left join, so every row of the queried table is counted exactly once and
unmatched rows group under null; totals sliced by a looked-up column therefore add up to the unsliced total. Before any
row is read, the looked-up table's exact duplicate rows are collapsed and each `key` is checked for uniqueness; if a
key still has rows that differ, the query stops with `JOIN_FANOUT` and names the column instead of counting rows twice. Keys of different kinds (a number against text) are refused before
the query runs. The single-record rule counts records over the joined columns, so a looked-up column with one value
per row is withheld like any other.

A table's exact copies of a row are counted when the data is described: the dataset description says how many rows
of each table are copies, a sum, count or average taken from such a table carries `copied_rows` and a note to the
model, and `distinct_rows: true` on a query counts each row once (`SELECT DISTINCT *` as its source). An answer that
cites a figure built from a table with copies keeps a line under it saying so, through any `calculate` steps in between.

`calculate` refuses to add up values that don't add (averages, distinct counts, smallest or largest values, ratios)
with `NON_ADDITIVE_ROLLUP`; each result lists its `additive_columns` (sums and counts, and sums or differences worked
out from them), and only those can be summed. A value in `calculate` can also be a fixed number: `days` counts the
calendar days between two dates in code (average per day in February divides by 28), and `number` with a `label` is
any other constant. Both are shown in the formula and the evidence panel; a dashboard card keeps such a figure as the
answer wrote it rather than re-running it.

`forecast` and `anomalies` are typed operations on a metric per period, computed by fixed server code
(`domain/series.py`), never by code the model writes. A forecast tries three methods (last value, trend line, same period
last season) on the latest periods it holds back, keeps the one with the smallest error, and returns `horizon` periods
ahead with 95% bounds, the method and its `backtest_error`; fewer than four periods of history is refused with the fix.
Anomalies compare each period with the mean of the 12 before and mark it `unusual` at three standard deviations or more.
Both re-run on dashboard cards like any saved query.

`cohort_retention` groups each `entity_field` value (a customer, a user) by the period of its first row and counts,
for that period and each of the next `periods`, how many of them have a row again, with `cohort_size`, `active_count`
and `retention`; cells are zero-filled up to the latest period in the data, so a period not reached yet is left out
rather than shown as 0. `cohorts_from` and `cohorts_to` pick the cohorts after first periods are worked out over every
row: a date filter would hide earlier rows and make a returning customer look new. Trends of a sum or count also carry
`running_total`, counted from the first period even when only the most recent ones are returned.

`funnel` follows each `entity_field` value through `steps`, values of `step_field` in the order they must happen. An
entity enters at its earliest row of the first step and reaches each later step at its earliest row of that step on or
after the step before, so a purchase before the first view never counts; with `within_days`, a later step counts only
within that many days of the first step. Text timestamps are compared as instants, so offsets such as `+05:30` and `Z`
order correctly. Each step returns `entities`, `conversion_from_start` and `conversion_from_previous`.

Tests of a difference, correlation, concentration, customer segments, baskets, durations, new and returning customers, scenarios
and year-ago trends are described in [analyst-skills.md](analyst-skills.md).

Each import records `data_through`, the newest date in any date column of the data. The dataset page, the Ask
dataset line and every dashboard card show it next to the dataset ("data through 10 Oct 2026"), so a figure is never
read as newer than its data.

A filter that gives a date for a text column holding timestamps compares instants, not text: the column is read as a
timestamp with its own offset, and a day means the business time zone's day.

### Streaming

The analyst and the composer stream: OpenAI, xAI, Anthropic, Groq, Kimi and NVIDIA NIM adapters implement
`stream()`, also for a model that is offered tools (Gemini uses the non-streaming call). The router streams to
streaming-capable models and calls `on_reset` when a stream failed part-way, before a fallback model or when
none is left, and `AnswerStream` sends `answer.delta` events in batches of about 120 characters or 0.25 s, with withheld values
filled in and an unfinished placeholder held back, then replaces the text
with the final version if citation filtering or a correction changed it. A provider that answers a streaming
request with a normal JSON body is retried without streaming. The event stream is sent with `no-transform`:
Next.js would otherwise compress it and hold every event back until the run has ended.

Set `AGENT_RUNTIME=legacy` to use the previous hand-written specialist loop with the bounded default
plan and summary assembly.

### Clarification

When the analyst or the planner cannot proceed without one missing detail, the run is saved as
`awaiting_input`. Clarification revision, prompt, answer, and the accepted plan are persisted with the run. The
Ask screen submits the answer with the current revision and resumes the same run in inline or Celery
mode. Stale or duplicate clarification submissions return a conflict.

### When a question fails

A failed run carries `error`, one sentence about what happened, and `error_code`, its cause. The same pair is on
the `run.finished` event and on the `task.status` event of a failed step. The page picks its title, its advice and
its buttons by the code alone, never by the wording of the sentence, and only a finished answer can say that the
data doesn't hold what was asked for.

| `error_code` | What happened | What the page offers |
| --- | --- | --- |
| `no_provider` | No chosen model has a key or can do the step | Settings, retry |
| `provider_paused` | An operator paused every chosen provider | Settings, retry |
| `key_refused` | The provider refused the API key | Settings, retry |
| `out_of_credit` | The provider's account has no credit left or reached its own limit | Settings, retry |
| `request_rejected` | The provider rejected the request, for example an unknown model | Settings, retry |
| `provider_unavailable` | The provider is down, overloaded or can't be reached | Retry |
| `provider_timeout` | The provider didn't finish its reply in time | Retry |
| `unusable_reply` | The reply was empty or couldn't be read | Retry |
| `interrupted` | The server stopped while it worked on the question | Retry |
| `database_unavailable` | The app couldn't reach its database | Retry |
| `unexpected` | Anything else, and runs that failed before codes existed | Retry |
| `model_refused` | The model declined to answer | Ask differently |
| `time_limit` | The run used all its time without an answer | Ask differently; from Deep, ask again in Quick |
| `run_limit` | The question needed more model calls, tokens or text than one run may use | Ask differently; from Deep, ask again in Quick |
| `spending_limit` | The run reached the spending limit | Ask differently, the limit in Settings |

`domain/run_errors.py` holds the codes and maps the app's own errors to them. The adapters tell a refused key, an
empty account and an outage apart by HTTP status and by the machine-readable codes in the reply
(`adapters/providers/http_utils.py`), also when a provider sends its error inside a `200` reply or in the middle
of a stream. The start of the provider's own text goes to the log, not to the page. After a refused key or an
empty account the provider's other models are skipped, so that the next attempt goes to another provider.

A step that fails doesn't fail a Deep run that has other findings: the answer says that its findings may be
partial. A run in which nobody wrote an answer has failed, whatever it gathered.

### Persistence and workers

When `DATABASE_URL` points to PostgreSQL, the outer LangGraph workflow and each specialist use a
Postgres checkpointer with stable run/task thread IDs. Checkpoint tables are initialized on first
use. Evidence and tool events are stored in PostgreSQL, and the PostgreSQL budget ledger preserves
model-attempt limits across restarts. In Compose, the API queues background runs through Redis and
the Celery worker reloads their inputs, snapshot, semantics, routing policy, and saved credentials
from PostgreSQL. Each worker process builds its container once and keeps it across runs, so circuit
breakers and the latency figures the speed preset sorts by carry over from run to run; the workspace's
saved keys are replaced on every run, so a key removed in Settings stops being used. When every eligible
model's provider is at its concurrency limit, the router waits briefly before trying the next model
(longer for the last one) and then fails with `provider_busy` rather than `circuit_open`.
A model call may take 120 s, but no more than half of the time the run has left or 45 s, whichever is longer, so
that another try fits in when a provider hangs. The limit covers the whole reply: a provider that keeps the
line open without sending any of the answer is cut off too. When a call fails, the next model is tried at once,
and only a step's last attempt waits a moment if its provider has just failed. Retries, rate-limit waits, schema
repairs, fallback models and the pinned-model fallback only run while the run's deadline has time left, and each
gets no more than that time, so a step overruns the budget by at most one call's minimum timeout.
The worker persists status, events, evidence, and answers; SSE replays and polls the
shared PostgreSQL event log. Celery acknowledges tasks after completion and rejects tasks whose
worker process is lost, allowing an interrupted run to restart from saved specialist checkpoints.
The outer workflow replays from its initial node and rebuilds supervisor state from deterministic
run inputs and saved specialist results. SQLite runs do not have durable checkpoints or cross-process
worker support; Celery mode requires PostgreSQL.

Set `RUN_EXECUTION_MODE=inline` to run in the API process instead. In that mode, API startup replays
queued or running runs from their saved inputs. Both paths use the same orchestration graph.

A pinned answer's re-run (manual, on new data or on a schedule) runs the queries saved with it and starts
no investigation (see `docs/dashboards.md`). When they weren't saved, or the user picks **Ask again**, it asks
the pinned run's own question and carries the turns that came before it in its conversation, saved
with the new run as `context_turns`. Without them a pinned follow-up such as "and by region?" would be asked on
its own.

The local backend suite exercises the Deep Agents planning, specialist, review, composition, and
clarification paths with deterministic provider gateways. PostgreSQL/Redis/Celery execution and live
provider calls require an environment with Docker running and provider credentials configured.

## Budgets

| Mode | Active time | Model calls | Queries | Accepted tasks | Concurrent specialists | Replans | Tool calls | Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Quick | 120 s | 10 | 8 | 4 | 1 | 0 | 16 | 200,000 |
| Quick, once the person has answered a question | 120 s | 20 | 16 | 4 | 1 | 0 | 32 | 400,000 |
| Deep | 600 s | 36 | 16 | 12 | 2 | 2 | 64 | 500,000 |

The values come from `QUICK_BUDGET_LIMITS`, `QUICK_CLARIFIED_BUDGET_LIMITS` and `DEEP_BUDGET_LIMITS` in
`domain/limits.py`. A run
may start at most 4 (quick) or 8 (deep) specialist instances. `planner_task_limit` subtracts two
tasks per allowed replan from that, so the planner always leaves room for bounded remediation and
re-review; limits that leave no planner capacity are rejected at import. A replan is skipped when the
remaining instances or model calls can't cover it, each batch leaves one model call for the answer
composer, and a run that exhausts its step or model-call budget cancels its pending tasks and
finishes with a limitation instead of failing.

Every run also keeps back three model calls, 45,000 tokens and 60 seconds beyond its active time for the
check, one correction and the second check (`CHECK_ATTEMPT_RESERVE`, `check_reserve_tokens`,
`check_seconds`). A correction starts only while 40 seconds are left, and stops 15 seconds before the end so
that the new text can still be checked.
