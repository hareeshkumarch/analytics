# Orchestration

## Runtime path

`InvestigationOrchestrator.execute_local()` compiles and invokes a LangGraph workflow. The graph
prepares a ready task batch, dispatches its specialists, records results, and routes completed Deep
runs through evidence review and bounded remediation. `DeterministicSupervisor` remains the domain
authority for DAG readiness and task/tool budgets; ready specialists run concurrently in a
`ThreadPoolExecutor`.

Before any of that, `choose_route()` (`execution_router.py`) picks the run's route. A message that is only
a greeting, thanks or goodbye ("hi", "thanks so much", "bye") takes the `small_talk` route in Quick and
Deep mode: a fixed reply that points the user to their data, recorded as a completed run with outcome
`answered` and no plan, tool or model calls. The check (`small_talk.py`) is deterministic and narrow:
every word must belong to a known phrase or a short filler list, so "hi, how many rows?", digits, other
scripts and bare acknowledgements such as "ok" or "yes" stay on the normal path. Small-talk turns are left
out of a follow-up's previous turns. Otherwise a short, single-step English Quick question with no earlier turns
takes `direct_query` when it is about one table: the dataset has only one, or the question names exactly one of
them (by its words, singular or plural; "order items" names `order_items`, not also `orders`). The analyst can
still read any table it needs. Other Quick questions take `standard`, and Deep mode `deep`.

Only the agents a question needs run:

| Route | Agents (model calls) |
|---|---|
| `small_talk` | none |
| `direct_query` | one analyst, who writes the answer (`SPECIALIST_ANSWER`), about 2 calls |
| `standard` | the planner, then the steps it plans; a reconciliation step only when two tables must be matched. A one-step plan is answered by its analyst with no composer; several steps go to the composer. Follow-up suggestions after the answer |
| `deep` | the planner, its steps and always one evidence reviewer, remediation only if the review rejects, then the composer and follow-up suggestions |

The standard plan used when the planner's reply can't be used reconciles only when the dataset has more than one
table.

The default path uses Deep Agents for planning, each specialist step, and final answer composition.
The planner can inspect the bound schema and returns a validated, bounded `PlanDAG`; the supervisor
still owns DAG readiness, task limits, and tool budgets. Model calls use the existing
`RoutingService`, while analytics tools stay bound to `AnalyticsToolbox` and its typed QueryIR,
read-only execution, evidence capture, and call limits.

Specialists are offered only the approved analytics tools (`inspect_schema`, `run_query_ir`,
`calculate`). They get no subagents, so Deep Agents' `task` tool is never sent, and the harness profile
excludes it along with the general-purpose subagent, filesystem tools, shell, and interpreter. The evidence reviewer returns
a structured approval, gaps, and contradictions. When a review is rejected and the budget allows, the
planner sees the gaps, contradictions and findings and decides the next step: one remediation task
(a data or reconciliation specialist with its own objective) followed by an automatic re-review, or
stopping with a reason that becomes an answer limitation. An unusable planner reply falls back to a
data-specialist remediation, and any planner fallback is flagged in `plan.updated` (`fallback`) and in
the answer's limitations. The replan decision uses the provider's native structured output (`REPLAN_SCHEMA`). The planner and reviewer keep their tool-using Deep Agents turn, because most models can't combine tools with structured output; when that reply isn't valid JSON, one structured repair call converts it with `PLAN_SCHEMA` or `REVIEW_SCHEMA` before the run falls back. The planner repair runs only when model calls remain for at least one task. A deterministic evidence check still blocks a step that states figures without citing query evidence; a step that reports no figures (read with the same figure rules as the answer's grounding check) is not sent back for remediation. The answer composer (multi-step runs only) streams: OpenAI, xAI, Anthropic, Groq, Kimi and NVIDIA NIM adapters implement `stream()` (Gemini uses the non-streaming call), the router streams text-only requests to streaming-capable models and calls `on_reset` before a fallback model if a stream failed part-way, and the orchestrator sends `answer.delta` events in batches of about 120 characters or 0.25 s, then replaces the text with the final version if citation filtering changed it. A provider that answers a streaming request with a normal JSON body is retried without streaming. The answer
composer receives only specialist findings and validated claims, and cannot access dataset tools.
Set `AGENT_RUNTIME=legacy` to use the previous hand-written specialist loop with the bounded default
plan and summary assembly.

When the planner cannot proceed without one missing detail, the run is saved as `awaiting_input`.
Clarification revision, prompt, answer, and the accepted plan are persisted with the run. The Ask
screen submits the answer with the current revision and resumes the same run in inline or Celery
mode. Stale or duplicate clarification submissions return a conflict.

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
The worker persists status, events, evidence, and answers; SSE replays and polls the
shared PostgreSQL event log. Celery acknowledges tasks after completion and rejects tasks whose
worker process is lost, allowing an interrupted run to restart from saved specialist checkpoints.
The outer workflow replays from its initial node and rebuilds supervisor state from deterministic
run inputs and saved specialist results. SQLite runs do not have durable checkpoints or cross-process
worker support; Celery mode requires PostgreSQL.

Set `RUN_EXECUTION_MODE=inline` to run in the API process instead. In that mode, API startup replays
queued or running runs from their saved inputs. Both paths use the same orchestration graph.

A pinned answer's re-run (manual, on new data or on a schedule) asks the pinned run's own question and
carries the up-to-three turns that came before it in its conversation, saved with the new run as
`context_turns`. Without them a pinned follow-up such as "and by region?" would be asked on its own.

The local backend suite exercises the Deep Agents planning, specialist, review, composition, and
clarification paths with deterministic provider gateways. PostgreSQL/Redis/Celery execution and live
provider calls require an environment with Docker running and provider credentials configured.

## Budgets

| Mode | Active time | Model attempts | Analytical calls | Accepted tasks | Concurrent specialists | Replans | Tool calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| Quick | 120 s | 6 | 4 | 4 | 1 | 0 | 16 |
| Deep | 600 s | 24 | 16 | 12 | 2 | 2 | 64 |

The values come from `QUICK_BUDGET_LIMITS` and `DEEP_BUDGET_LIMITS` in `domain/limits.py`. A run
may start at most 4 (quick) or 8 (deep) specialist instances. `planner_task_limit` subtracts two
tasks per allowed replan from that, so the planner always leaves room for bounded remediation and
re-review; limits that leave no planner capacity are rejected at import. A replan is skipped when the
remaining instances or model calls can't cover it, each batch leaves one model call for the answer
composer, and a run that exhausts its step or model-call budget cancels its pending tasks and
finishes with a limitation instead of failing.
