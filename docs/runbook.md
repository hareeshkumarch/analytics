# Backend incident runbook

[Deployment and restore](deploy.md) · [Data and access](data-and-access.md) · [Evaluation](evals.md) · [Latency and cost](performance.md)

These instructions follow the [current alert definitions](../infra/monitoring/alerts.yml) and [metrics code](../backend/app/application/services/ops_metrics.py). The five proposed lanes have their own future thresholds in the performance plan. Today's alerts still use Quick and Deep.

## Triage

Capture the affected time window, deployment revision, request or run ID, current status, provider, data source type and recent policy changes. Protect prompts, evidence, credentials and personal information. Use a redacted incident record.

| Signal | How to inspect it |
|---|---|
| API process and dependencies | `GET /api/v1/health` and `GET /api/v1/ready`. A 503 readiness response identifies an unavailable dependency. |
| Services | On the server, use `./stitch status` and `./stitch logs api` or `./stitch logs worker`. In development use `docker compose ps` and `docker compose logs --tail 200 api worker`. |
| Metrics | Scrape `/api/v1/metrics` on the internal API network. Start the server monitoring profile with `./stitch monitoring`. Use a private connection to server-local Grafana on port 3001. |
| Run details | From `/api/v1/workspaces/{workspace_id}/runs/{run_id}` inspect authorized `/events`, `/model-calls` and `/tool-executions`. Compare timestamps, outcomes, provider attempts and evidence. |
| Intervention history | An authorized owner can read `GET /api/v1/ops/switches`. Record who changed the system, the reason and the planned review time. |

## Pause and resume

Use the existing operator control or an authenticated `PUT /api/v1/ops/switches/{switch_id}` request. For example, the body `{"paused":true,"reason":"Incident 42, investigating answer quality"}` records why the switch changed. Use `paused=false` and an updated reason after recovery.

- `runs` pauses new questions and AI reruns. Previously queued work, work in progress and deterministic saved-card refreshes can continue. Cancel affected runs or disable the affected schedule separately.
- `provider:<id>` removes that provider from eligible calls after the switch state refreshes. Check alternate routes before resuming normal volume.
- `StitchSwitchPaused` fires after four hours. Confirm ongoing need and assign a next review. A pause cannot retract content already delivered.

## API down or not ready

`StitchApiDown` means metrics scrapes have failed for two minutes. Check reachability from the monitoring network, then compare health, readiness and edge logs.

1. If health fails, check API startup, the migration job, memory, disk space and configuration.
2. If readiness names PostgreSQL, check database health and connections. If it names Redis, check broker availability and credentials. In Celery mode, PostgreSQL holds unsubmitted jobs until dispatch recovers.
3. Use [restore procedures](deploy.md#restore-or-roll-back) only for verified damage or a planned rollback. A database outage alone does not establish corruption.
4. After recovery, check readiness and a synthetic question through the affected path. Confirm that the oldest queue age falls.

## Answer quality dropped

`StitchVerifiedCompletionLow` tracks a verified fraction below 70% for 15 minutes when at least 10 relevant runs finished in the window. Check `stitch_runs_finished_window` as well as `stitch_verified_completion_ratio`. An empty window cannot establish quality.

1. Sample affected runs with `needs_review`, `partial_success` and `unchecked` outcomes. Compare the exact approved version, requested dates, units, returned cells and public answer.
2. Compare prompt versions, model routes, schema changes, live read times and any shared notes. Determine where the first discrepancy occurs.
3. Reproduce using the [offline suites](evals.md#reproduce-the-offline-checks). Check fresh model behavior separately for model, prompt or routing changes. Add a regression case before promoting a correction.
4. If a wrong figure or restricted record reached a public result, contain the affected path immediately. Check delivered events, exports, caches and saved cards. Roll back the responsible version and validate permissions before resuming.

## Runs are slow

`StitchRunLatencyHigh` uses the current mode p95 limits of 120 seconds for Quick and 600 seconds for Deep sustained for 15 minutes. Compare `stitch_run_duration_seconds` with queue age, model-call latency and tool durations.

- High queue time indicates capacity, dispatch or worker problems. Check the queue procedure below.
- High provider time calls for a check of retries, rate limits, availability and fallback eligibility. Test any alternate model against the same answer cases.
- High query time calls for a comparison of source type, data size, grouping, physical reads and cache status. Respect source timeouts and privacy checks.
- A delay after the last query may be in review, correction, output delivery or persistence. Preserve answer checks. Use the [timing breakdown](performance.md#interactive-stage-allocation) when instrumenting the new paths.

## A provider is failing

`StitchModelErrorsHigh` fires when the per-provider error rate exceeds 0.2 calls per second for ten minutes, using a ten-minute rate window. The expression in the current rule measures errors per second even though the alert summary refers to a percentage. To estimate an error fraction, divide that rate by the matching total call rate and check traffic volume.

Check the failure code and the affected role. For `key_refused` verify the configured credential. For `out_of_credit` check billing and the approved spending limit. For `provider_timeout` or `provider_unavailable` check retries, circuit state and rate limits. Pause the provider if needed. Confirm that a fallback supports the same tool, structured response, privacy and price requirements. Resume after a bounded successful test.

## Runs are stuck in the queue

`StitchQueueBacklog` indicates the oldest queued job has waited over five minutes for five minutes. Compare `stitch_queue_depth`, `stitch_queue_oldest_age_seconds` and `stitch_outbox_pending`.

1. Confirm that the API dispatcher, PostgreSQL, Redis and worker are running. Inspect [outbox dispatch](../backend/app/jobs/outbox.py) errors separately from task execution failures.
2. A rising pending count points to dispatch. An empty outbox with rising queue age calls for checking the worker, its Redis destination, active run slots and long investigations.
3. Let the existing [lease and recovery code](../backend/app/adapters/persistence/repositories/runs.py) handle redelivery. Do not submit copies of the same logical job. Check the retry count and inspect the failed run if recovery is exhausted.
4. Verify one new question and one recovered job. Check for duplicate model charges, evidence, notifications or dashboard writes.

## A run is stuck

`StitchStuckRuns` signals a run with no recent progress. Read the last event and distinguish a run waiting for human input from a running task with an expired worker lease. Check the last completed task, current owner generation and open reservations.

The current worker lease lasts 120 seconds. A lost delivery and a lost worker have separate recovery checks. At most three requeues are allowed. For a run that must stop, use the authorized `POST /api/v1/workspaces/{workspace_id}/runs/{run_id}/cancel` endpoint. Verify the terminal event and settlement after cancellation. Preserve completed task results and check that stale workers cannot publish.

## Close the incident

Record the affected scope, time to contain, detected cause, corrective change, owner and regression case. Confirm expected measurements on representative traffic and reconcile any remaining reservations. Record the state of each paused switch. Promote a change to shared analytical context only after it has been reviewed against the affected data and definitions.
