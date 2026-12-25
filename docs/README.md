# Stitch backend architecture and delivery plan

**First release**
Build one complete path for an explicitly selected, approved metric. A request should reach a permission check, a single typed query, a verified value, and a cited response without a model call. Move the current Quick and Deep flows behind those same checks before turning on automatic routing.

This plan maps the supplied [architecture diagram](../final_analytics_agent_harness_architecture.svg) to the baseline at `e04e53e`, reviewed on 24 December 2026. The diagram specifies five lanes and interactive targets of 2, 8 and 60 seconds. The percentile, deadlines, budgets, rollout percentages and estimates below are engineering proposals.

**Implementation update, 25 December 2026.** Quick and Deep [check the saved dataset version and workspace membership](runtime.md#1-admit-once-execute-under-current-rights) at start and resume. New API runs reserve queue capacity and daily run counts in the creation transaction. An [opt-in Metric endpoint](runtime.md#explicit-metric-runs) executes an approved aggregate without a model, checks the numeric result and publishes cited evidence. Its scope checks apply to Metric only. The remaining lanes, a common data gate, spending reservations and automatic routing are still planned. The [baseline measurements](measurements.json) predate these changes.

**Backend scope.** Keep the existing application and generated client unchanged. Exercise new typed actions through the API. Retain existing Quick and Deep requests, response fields and public event formats. Roll out routing behind a server-side policy. A feature that requires new controls stays API-only.

| For this decision | Start here |
|---|---|
| What should be implemented and in what order? | [Delivery sequence](#delivery-sequence) and [release criteria](#release-criteria) |
| What should the API, worker, verifier and delivery layer exchange? | [Runtime contracts and failure handling](runtime.md) |
| How do data sources, metric definitions, roles and model providers work today? | [Data and access](data-and-access.md) |
| Which skills and tools can each lane use? | [Skills, tools and models](skills-and-tools.md) and [machine-readable profiles](../backend/eval/harness/profiles.yaml) |
| How do we know the system works? | [Evaluation plan](evals.md), [48 target scenarios](../backend/eval/harness/scenarios.yaml) and [24 executable skill probes](../backend/eval/harness/skills.yaml) |
| How fast is it now and what has to change? | [Measurements and latency plan](performance.md) and [measurement data](measurements.json) |
| How do we run or recover the current stack? | [Deployment and backups](deploy.md) and [incident runbook](runbook.md) |

## Where the code stands

| Diagram stage | Current evidence | Change needed |
|---|---|---|
| Gateway | [API middleware](../backend/app/api/main.py) identifies signed-in callers. [Run admission](../backend/app/api/routes/runs.py) records the actor and dataset binding for inline and queued investigations. | Add atomic quota reservations and explicit grants for scheduled and upload-triggered work. |
| Resolve and route | [RunMode and ExecutionRoute](../backend/app/domain/models.py) distinguish user modes and legacy routes. [RoutingService](../backend/app/application/services/routing_service.py) selects model providers by role. | Add an intent resolver before expensive dataset preparation. Keep provider selection separate. Preserve existing run history and Quick and Deep preferences. |
| Five lanes | Explicit Metric uses one approved aggregate. [InvestigationOrchestrator](../backend/app/application/services/orchestration_service.py) maps Quick to `direct_query`, a multi-call analyst. Deep has a bounded planner, specialists, review and replanning. | Reuse these as Analyst and Deep. Add the Query lane and a background dashboard workflow. |
| Context | [Dataset card](../backend/app/application/services/dataset_card.py) visits every table for facts and copied rows. [Context compiler](../backend/app/application/services/context_compiler.py) already manages token budgets. | Start with approved metadata. Fetch only relevant facts, permitted documents and reviewed memory. Bind to the version recorded at admission. |
| Data gate | [DatasetQueryEngine](../backend/app/adapters/query/dataset_engine.py) dispatches imported and live queries. [AnalyticsToolbox](../backend/app/application/services/analytics_tools.py) adds tool budgets, evidence and model privacy. [Cards](../backend/app/application/services/card_executor.py) also invoke the engine. | Route every read through a scoped policy layer, including metadata, auxiliary probes and saved card queries. Track logical queries, physical reads and spend separately. |
| Harness | [Supervisor](../backend/app/adapters/orchestration/supervisor.py), [budget ledger](../backend/app/adapters/persistence/repositories/budgets.py), [task store](../backend/app/adapters/persistence/repositories/tasks.py), [checkpoints](../backend/app/adapters/persistence/langgraph_checkpointer.py) and [outbox](../backend/app/jobs/outbox.py) exist. | Preserve one parent run budget and checkpoint across escalation. Separate interactive capacity from background work. |
| Verify, compose and guard | [Answer checks](../backend/app/application/services/answer_check.py) can flag or repair a draft. [AnswerStream](../backend/app/application/services/answer_stream.py) may already have emitted it. | Verify evidence before composing. Code renders numerical slots. Guard the exact public payload before any delivery, including streamed events and dashboard proposals. |
| Deliver and learn | [Evidence](../backend/app/application/services/tool_evidence.py) stores SQL, metric IDs, result hashes and live reads. [Evaluation](../backend/app/evaluation/suite.py) grades synthetic questions. | Add approval history, snapshot freshness and human-reviewed corrections linked to regression cases. |

## Target behavior

| Path | Representative input | Execution and output | Target p95 |
|---|---|---|---|
| Metric | Select Total amount for February | Approved metric ID and dates → one deterministic aggregate → formatted value with source | 2 s |
| Query | Show revenue by region | One validated query plan → result table or chart with code-rendered summary | 8 s |
| Analyst | Break down the rise and check that the parts add up | Bounded loop of queries, calculations and checks → verified explanation | 60 s |
| Deep | Investigate discrepancies across teams and reconcile both sources | Persist job → plan → bounded specialist tasks → independent evidence check → synthesis | 1 s acknowledgement, 5 min completion |
| Dashboard | Build a revenue overview with two cards | Persist job → proposed spec → test every card → preview → separate approved publish operation | 1 s acknowledgement, 2 min to preview |
| Clarify or reply | Which sales definition? How do I import a file? | One focused clarification or a guarded help or refusal response. No analytical reads. | 3 s |
| Reject at gateway | Expired session or insufficient permissions | Safe error with no model call, source read or untrusted payload echo | 250 ms |

**One illustrative case**
The six-row test ledger totals ₹160. Its January total is ₹60 and February is ₹100. A typed selection uses Metric. A regional breakdown uses Query and returns North ₹50 and South ₹110. A request to explain the ₹40 increase uses Analyst. North fell ₹10 while South rose ₹50. The verifier checks that both deltas sum to ₹40. A request to independently reconcile both books can use Deep. The same queries become a tested dashboard preview when a user asks to monitor them. Ambiguity between gross and net sales pauses before a query.

## Delivery sequence

The first five changes need an estimated **18–29 engineering days**. The full backend sequence totals **43–70 engineering days**, including implementation, review and tests by people familiar with this repository. Provider procurement, access approvals, staff availability and time waiting for representative traffic are excluded. Re-estimate after measuring the first complete Metric path.

| PR | Depends on | Days | Deliverable and definition of done |
|---|---|---:|---|
| 01 · Baseline and types | — | 2–3 | Freeze scripted, replay and skill results. Define versioned request, decision, evidence, verification and public output types. Measure the existing Quick and Deep paths. Keep old JSON readable. |
| 02 · Admission and version binding | 01 | 3–5 | Share admission logic between the [API runner](../backend/app/api/run_service.py) and [worker](../backend/app/jobs/runner.py). Load by workspace, snapshot and semantic ID. Recheck rights on resume and refresh. Pass G01–G06 and M05–M06. |
| 03 · Data gate | 02 | 5–8 | Introduce a scoped query port for imported and live execution, context, card reads and previews. Include cache partitioning, reservations, record privacy and provenance. Prove an unauthorized cache hit is impossible in the fixture. |
| 04 · Safe delivery | 01, 03 | 5–8 | Separate findings from final answers. Build the verifier, slot renderer and output guard. Buffer sensitive content. Make the response body, exports and event replay agree. Exercise Q06–Q09 and A04–A07. |
| 05 · Metric slice | 02–04 | 3–5 | Accept an explicit metric ID and period through the API. Add deterministic compilation, verification and rendering with no provider dependency. Pass M01–M06 under warm and cold caches. Time the request through delivery of the verified payload. |
| 06 · Resolver and Query | 05 | 4–6 | Add Auto in shadow mode, typed decisions, small and large resolver roles and one-query enforcement. Test R01–R06 and Q01–Q09. Support both streaming and persisted results. |
| 07 · Context and Analyst | 03, 04, 06 | 4–7 | Extract Quick with its follow-ups, assumptions, clarification and steering. Load documentation and memory by scope. Charge multi-query tools. Exercise A01–A08, including bounded escalation. |
| 08 · Deep and queues | 04, 07 | 4–6 | Reuse the DAG, independent reviewer and existing worker fencing. Route long jobs to background capacity. Pass D01–D05, including worker loss and cancellation under load. |
| 09 · Dashboard | 03, 04, 08 | 5–8 | Stage edits and creation. Validate and execute every distinct card, compare baseline results, then publish a versioned approval once. Include scheduled refresh and undo. Pass B01–B06. |
| 10 · API compatibility and provenance | 04, 06, 09 | 2–4 | Return authorized evidence, freshness and approval history through the API. Replay saved requests, old results and interrupted streams against the previous response and event formats. Verify that unknown optional fields are safe for existing callers. |
| 11 · Feedback and calibration | 07, 10 | 3–5 | Add a reviewer queue, correction scope, versioning, rollback and linked evals. Pass F01–F02. Calibrate against a held-out split with fresh model responses. |
| 12 · Load and rollout | 08–11 | 3–5 | Run mixed load, verify SLOs, rehearse undo and pause controls, canary by workspace and publish a signed-off release report. |

**Planning checkpoints**

1. After PR 05, demonstrate Metric without any provider credentials. Check one user with North-only access reusing a warm cache after an unrestricted user. Confirm exactly ₹50.
2. After PR 08, compare Auto decisions with explicit Quick and Deep behavior. Cancel and restart jobs while an interactive request is in flight.
3. After PR 10, publish a validated dashboard through the API, fetch it again, export evidence, then revoke access and trigger a scheduled refresh. Confirm last-good content and current authorization rules.
4. After PR 12, compare end-to-end latency, grounded answers, incorrect fast routes, dollars per verified answer and background starvation against the control.

## Required resources

| Area | Reuse | Needed for acceptance |
|---|---|---|
| Runtime | FastAPI, Python 3.11–3.13, SQLAlchemy, Alembic, LangGraph and the restricted Deep Agents profile | One shared orchestration entry point, durable request metadata, injectable clock and reproducible test identities |
| Data | DuckDB, SQLGlot, Arrow, snapshots, connectors and live PostgreSQL | Disposable PostgreSQL for live tests, labeled policies for rights and PII, approved real-world metric examples and freshness rules |
| Jobs | PostgreSQL outbox, Celery, Redis and worker fencing | Separate interactive and background workers with explicit combined concurrency, durable cancellation, retry limits and a dead-job view |
| Models | Existing provider adapters, role routes and cost ledger | Configured low-latency structured model plus stronger fallback, current pricing or explicit unknown-cost policy, bounded evaluation spend |
| Operations | Existing metrics endpoint, OpenTelemetry, usage and incident switches | Lane-level timing, budget and approval metrics. Keep raw rows, prompts, credentials and user IDs out of metric labels. |
| Product | Chat, cards, versioned semantic definitions and existing dashboard approvals | Decision owners for metric definitions, restricted data, schedule identity, review permissions, target traffic and acceptable cost per verified answer |

Keep current file, database and API connectors. Importing continues to validate, stage, profile and approve snapshots. Trigger an analytical run only when requested. The initial build can use scoped document records in PostgreSQL and bounded retrieval. Evaluate a separate search service only if measured retrieval quality or latency demands it.

## Release criteria

- Preserve the existing suites and run [the expanded checks](evals.md). No unauthorized reads, early sensitive content, incorrect released figures, duplicate writes or failed mandatory scenarios.
- Demonstrate targets with representative models, source sizes, cold and warm caches, and concurrent background load. Offline probe timings cannot certify user-facing speed.
- Prefer one opt-in workspace, then 5%, 25%, 50% and 100% of eligible workspaces. Keep a matched control. Advance after a full daily cycle and a sufficient sample at each stage.
- Stop immediately on unauthorized exposure, ungrounded released numbers or unapproved side effects. Pause new admissions for the affected path. Keep the gate and guard active. Revert lane selection for new requests to a tested safe path or return a safe limitation. Resume existing jobs only with their recorded versions and still-valid rights.
- Retain backward-compatible reads throughout the rollout. Remove legacy route writers only after old jobs drain, rollback is rehearsed and historical results render correctly.
