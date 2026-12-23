# Incident runbook

This runbook covers the Docker Compose stack in `docker-compose.yml`. Commands run from the repository root.

## Signals

| Where | What |
|---|---|
| `GET /api/v1/health` | Liveness: the API process is up. |
| `GET /api/v1/ready` | Readiness: the database answers and, in Celery mode, Redis answers. Returns 503 with the failing check otherwise. The `api` container's health check uses it. |
| `GET /api/v1/metrics` | Prometheus metrics, computed from the database so they cover the API and every worker. The edge proxy hides this path: scrape `api:8000` on the internal network. |
| Settings → Incident controls (bottom of the page) and Settings → Providers | Pause new questions, or pause a provider from its row; Incident controls also show the change history. Also `GET/PUT /api/v1/ops/switches[/{id}]`. |
| Usage page, `/runs/{id}/model-calls`, `/runs/{id}/tool-executions` | Per-run cost, tokens, prompt versions and tool calls. |
| JSON logs (`LOG_FORMAT=json`) and OTLP traces | Every line carries `request_id` and `run_id`. |

Start Prometheus (`127.0.0.1:9090`, alert rules in `infra/monitoring/alerts.yml`) and Grafana (`127.0.0.1:3001`, dashboard "Stitch SLOs"):

```bash
docker compose --profile monitoring up -d
```

### Metrics

| Metric | Meaning |
|---|---|
| `stitch_runs{status,mode,outcome}` | Runs by current state. |
| `stitch_runs_finished_window{outcome}` | Runs finished in the last hour. |
| `stitch_verified_completion_ratio` | Share of last-hour runs whose outcome is `success`, leaving out cancelled runs and replies with nothing to check. 1 when no such run finished. |
| `stitch_run_duration_seconds{mode,quantile}` | p50 and p95 from creation to finish, last hour. |
| `stitch_model_calls_total{provider,result}` | Model calls, `ok` or `error` (a call that failed or was abandoned). |
| `stitch_queue_depth`, `stitch_queue_oldest_age_seconds` | Runs waiting to start and the age of the oldest one. |
| `stitch_outbox_pending` | Run jobs not yet handed to Redis. |
| `stitch_stuck_runs` | Runs in `running` with no event for 20 minutes (twice the longest time budget). |
| `stitch_switch_paused{switch}` | Paused operator switches. |

## Pause and resume

Pausing is the first step for most incidents. It is reversible and deletes nothing.

- **Pause new questions** (`runs`): new runs, and pinned answers that need the AI to re-run, get `503 service_paused` with your reason. Runs already queued or running continue, and so do cards that re-run their saved queries.
- **Pause a provider** (`provider:<id>`, such as `provider:openai`): routing skips that provider's models from the next model call (within about 5 seconds in every process). Roles with a fallback model on another provider keep working. A run whose only models are paused fails with `provider_paused`.

Every change needs a reason and is stored in `ops_switch_changes`. From the command line:

```bash
curl -X PUT http://127.0.0.1:8000/api/v1/ops/switches/provider:openai -H 'Content-Type: application/json' -d '{"paused": true, "reason": "OpenAI outage, incident 42"}'
```

Resume with `"paused": false` and a reason. `StitchSwitchPaused` reminds you after 4 hours.

## A provider is failing

Alert `StitchModelErrorsHigh`. Also look at the `error_code` of failed runs (`docs/orchestration.md` lists them all). The log of the process that ran the question shows how the provider replied, as "<provider> returned HTTP …".

1. `key_refused`: the key was revoked or rotated. Save a new key under Settings → Providers.
2. `out_of_credit`: add credit or raise the limit in the provider's own console.
3. `provider_unavailable` or `provider_timeout`: check the provider's status page. If it is down or rate limiting, pause `provider:<id>`. Under Settings → Routing, make sure each role has a model from another provider, or turn on fallback.
4. When the provider recovers, resume the switch. Circuit breakers close on their own after the cool-down.

## Runs are stuck in the queue

Alert `StitchQueueBacklog`, or `stitch_queue_depth` keeps rising.

1. Check `docker compose ps`. The worker must be running, and `redis` and `api` must be healthy.
2. If `stitch_outbox_pending` is rising, the API cannot reach Redis. Look at `/api/v1/ready` and restart `redis`. The outbox re-dispatches when it is back.
3. If the worker is up but idle, restart it with `docker compose restart worker`. A restart doesn't redeliver anything by itself: the API queues a run again when its job reached Redis but no worker took it within 10 minutes (Redis can lose recent messages in a crash), or when the worker that took it stopped renewing its 2-minute lease. It checks every 30 seconds, logs "Queued ... again", and after 3 tries marks the run failed. A run that was already stuck before this check has no lease: cancel it from the Ask page and ask again.
4. To shed load while you recover, pause `runs`.

## A run is stuck

Alert `StitchStuckRuns`.

1. Find the run: `docker compose exec postgres psql -U postgres analytics_poc -c "select run_id, created_at from runs where status='running'"`.
2. Read its events (`GET /api/v1/workspaces/{ws}/runs/{run_id}/events`) and the worker logs filtered by `run_id`.
3. Cancel it from the Ask page, or restart the worker. If the worker died, the run is queued again about 2 minutes later (see above). Redelivery is fenced, so a stale worker cannot finish a run that a newer one owns.

## Runs are slow

Alert `StitchRunLatencyHigh`.

1. On the Usage page, compare model latency and look for one slow model or provider.
2. Under Settings → Routing, switch the preset to Latency, or move the slow model down a role's list.
3. If DuckDB queries are slow (`tool-executions` latency), look for very large snapshots and for the query timeout in the logs.

## Answer quality dropped

Alert `StitchVerifiedCompletionLow`.

1. Look at recent runs with outcome `needs_review`, `partial_success` or `unchecked`, and at their criteria. `unchecked` means that no model could check the answer: look for failing or busy providers, and for models without structured output under Settings → Routing.
2. Check whether a prompt version changed (`GET /api/v1/prompts`, `/runs/{id}/model-calls`) or a model was re-routed.
3. Run `make eval` against the current routing and compare it with the baseline (see `docs/operations.md`).
4. Roll back the routing or prompt change. Pause the provider if a model update caused the drop.

## API down or not ready

Alert `StitchApiDown`, or `/api/v1/ready` returns 503.

1. `docker compose ps` and `docker compose logs api --tail 200`.
2. If the database is unavailable, check `postgres` health and disk space. Restore from `make backup-dev` output only if the data is damaged (`make restore-dev BACKUP_DIR=...`). The restore then runs `python -m app.jobs.reconcile`, which prints what it repaired:
   - datasets with missing files are marked unavailable (runs on them get a 409 until they are re-imported)
   - exports whose file is gone are removed
   - in Celery mode, runs that were queued or running are re-queued and resume from their finished tasks
   - files that nothing references are set aside in `discarded/` and removed for good after a week; reading one brings it back

   Running it again is safe and should report nothing to do.

   The database and the data folder (`ARTIFACT_ROOT`) share an installation mark (the `installation` table and the `installation` file). The hourly clean-up and this job remove nothing when the marks differ, when the folder has a mark the database lacks, when the database has a mark but the folder holds unmarked files, when the database knows none of the stored files, or when most stored files would go at once. They log "Artifact sweep skipped" or report "Kept every stored file" with the reason. That usually means the app was started with the wrong `DATABASE_URL` or an old backup: point it at the right database. If the pairing is really new (a deliberate move to a fresh database), import the datasets again; the old files stay until you remove them yourself.
3. If Redis is unavailable, restart `redis`. Runs created meanwhile wait in the outbox.
4. On shutdown, the API stops its background tasks, and Compose gives it 30 seconds. In inline mode, runs that were active resume when the API starts again. In Celery mode, the worker owns runs, and they are redelivered after a restart.

## Secrets leaked

1. Rotate the provider key with the provider, then save it under Settings → Providers.
2. If `APP_MASTER_KEY` leaked, put a new key first and keep the old one after it (`APP_MASTER_KEY=new,old`), restart `api` and `worker`, run `make rotate-keys`, then remove the old key and restart again.
3. Logs are redacted, but search them for the key prefix and purge any copies.

## Authentication

With `SIGN_IN=required`, incident controls and provider pauses need a signed-in workspace owner, and workspace routes check the member's role (see `docs/security.md`). Metrics stay open to scrape, so keep `/api/v1/metrics` behind the private network. With `SIGN_IN=off`, keep the stack bound to `127.0.0.1` (the Compose default).
