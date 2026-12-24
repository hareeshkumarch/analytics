# Operations & Startup Guide

## Prerequisites
- Docker Desktop / Docker Engine with Docker Compose v2 (WSL2 on Windows or Linux host)
- Python 3.11+ on host for `make doctor`

## Quickstart
1. Copy `.env.example` to `.env` and set `APP_MASTER_KEY` (generate via `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
2. Run `make doctor` to verify configuration and limits.
3. Run `make dev` to start `edge` (`127.0.0.1:8080`), `web` (`127.0.0.1:3000`), `api` (`127.0.0.1:8000`), `postgres`, `redis`, and the Celery `worker`. The one-shot `migrate` service applies Alembic migrations before the API and worker start. Background investigations are persisted in PostgreSQL and queued through Redis. Set `RUN_EXECUTION_MODE=inline` in `.env` when running the API without the worker.
4. Run `make smoke` to verify `/api/v1/health`. `/api/v1/ready` also checks the database and Redis; incident steps, metrics and the operator switches are in [`runbook.md`](runbook.md).

## Evaluation
`make eval` runs the trap-warehouse cases (see [`evaluation.md`](evaluation.md)) in an isolated in-process app, three trials each, and writes a JSON and Markdown report to `backend/eval/reports/` with pass^3, pass@3, results per trap and per trial, queries, model calls, tokens, cost and latency. It exits non-zero when a case that passed every trial in the baseline (`backend/eval/baselines/trap_warehouse_<seat>.json`) no longer does.

- Scripted seat, as CI runs it: `make eval EVAL_ARGS="--seat scripted"`
- A provider's model in the seat (needs its key in the environment): `make eval EVAL_ARGS="--seat model --model gpt-6.1-terra"`
- An agent or a person in the seat: `MAX_ACTIVE_RUNS=8 make eval EVAL_ARGS="--seat bridge --bridge /tmp/seat --parallel 8"`, then answer each file in `/tmp/seat/asks/` with a file of the same name in `/tmp/seat/answers/`
- A few cases: `make eval EVAL_ARGS="--only simpson_which_channel tz_events_per_day"`
- The held-out subscriptions warehouse: `make eval EVAL_ARGS="--warehouse subscriptions"`
- Record a run and replay it against a later build: `make eval EVAL_ARGS="--seat bridge --bridge /tmp/seat --record /tmp/run.jsonl"`, then `make eval EVAL_ARGS="--seat replay --replay /tmp/run.jsonl"`
- Save a report that did not regress as the new baseline: `make eval EVAL_ARGS="--update-baseline"`
- Break each part of the app on purpose and check the suite notices: `make eval-faults EVAL_ARGS="--parallel 4"`, or one fault with `--only cohort_bounds_ignored`

CI runs the scripted seat on every push and pull request against the committed baseline; update that baseline in the same change when a fix makes a case pass. The `Evaluation` workflow runs the model seat nightly, on demand, and on pull requests that change prompts, services, orchestration, providers, the query layer, the evaluation code or the model config. Only its runs on `main` update its cached baseline. It is skipped, with a notice, when no provider key secret (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `GEMINI_API_KEY`) is available, which includes pull requests from forks.

## Dependency security
The `Security` workflow runs on every push and pull request and weekly. It fails when `pip-audit` finds a known vulnerability in `backend/requirements.lock` or `requirements-dev.lock`, or `npm audit` finds a high or critical one in the frontend's production dependencies, and uploads CycloneDX SBOMs for both as the `sbom` artifact. To fix a finding, raise the pin in `backend/pyproject.toml` or `frontend/package.json` and run `make lock`.

A finding that has no fixed release yet can be accepted with `--ignore-vuln` in the workflow, only with its reason and a date to look again recorded here. The frontend's `npm ci` is its own step, so one failing audit doesn't stop the other audit or the SBOMs.

| Advisory | Package | Why it is accepted | Review by |
|---|---|---|---|
| PYSEC-2026-4403, -4404, -4405, -4406 | orjson 3.13.0 (no fixed release as of 2026-12-16) | A required dependency of langsmith, langgraph-sdk and langgraph-checkpoint-postgres; the app never imports it. The `PostgresSaver` checkpointer and its serializer don't call it, the LangGraph Postgres store that does is unused, and langsmith only calls it to send traces, which needs LangSmith tracing turned on: keep `LANGSMITH_TRACING` and `LANGCHAIN_TRACING_V2` unset. A run of the whole backend test suite made no orjson call. | 2027-01-15, or as soon as orjson publishes a fix: then raise the pin, run `make lock` and drop the ignores |
| GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940) | pillow 13.0.0 (no fixed release as of 2026-12-23) | Pulled in by fpdf2 for PDF export. The flaw is in `ImageMath` integer divide and modulo on a crafted TIFF; the app never calls `ImageMath` and never reads TIFF files. | 2027-01-15, or as soon as pillow publishes a fix |

## On a server
[`deploy.md`](deploy.md) covers a public server: `docker-compose.production.yml` on top of `docker-compose.yml`, run through `./stitch`. The CI job `server` runs `scripts/server/rehearsal.py`, which starts that setup and tests sign-in, backup and restore.

## Backup & Restore
- Backup PostgreSQL + published artifacts: `make backup-dev`
- Restore from backup directory: `make restore-dev BACKUP_DIR=./backups/<timestamp>`

The web app calls the API at the relative path `/api/v1`, which Caddy serves on the same origin. To run `next dev` on its own, start it with `API_PROXY_ORIGIN=http://127.0.0.1:8000` so `/api` is proxied to the API, or set `NEXT_PUBLIC_API_BASE` to an absolute URL at build time.
