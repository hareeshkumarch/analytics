# Deploy, back up and restore Stitch

[Backend plan](README.md) · [Sources and access](data-and-access.md) · [Incident runbook](runbook.md)

This guide covers the current Compose stack, including its API and workers. The [proposed routing budgets](performance.md) require future backend work. The settings below are available now.

## Choose the environment

| Environment | Prerequisites | Entry point |
|---|---|---|
| Backend evaluation | A disposable test environment, Python 3.11–3.13 and [locked dev dependencies](../backend/requirements-dev.lock) | [Run the offline checks](evals.md#reproduce-the-offline-checks) without a domain, cloud account or provider key. |
| Local development | Docker Engine or Desktop, Compose v2, Make and Python for the helper scripts | Copy `.env.example` to `.env` once. Configure `POSTGRES_PASSWORD` and a Fernet `APP_MASTER_KEY`. Run `make doctor`, `make dev` and `make smoke` from the repository root. |
| Server | Linux, Git, curl, Docker with Compose 2.24.4 or later, persistent disk and a DNS name | Use [the deployment script](../stitch) and [production overlay](../docker-compose.production.yml). Keep this installation separate from development. |

The development stack serves the application on `127.0.0.1:8080` and the API on `127.0.0.1:8000`. Only use `SIGN_IN=off` on loopback. In Compose the migration job runs before the API and Celery worker. The API records jobs in PostgreSQL and dispatches them to Redis. A standalone test process can set `RUN_EXECUTION_MODE=inline`.

The application needs a provider credential to run current Quick and Deep model calls. The offline scripted evaluator supplies its own test provider. A provider-free Metric request is a proposed milestone.

## Start a server

1. Size the server for the data and concurrency you expect. The earlier deployment guide used 2 CPUs, 4 GB of memory and 40 GB of storage as a starting point. Allow space for image builds, staging, database growth and backup copies. Validate actual capacity with the [load protocol](performance.md#benchmark-and-capacity-protocol).
2. Point the domain's A record at the server and configure AAAA only with working IPv6. Allow HTTP and HTTPS on 80 and 443. Restrict administrative access. Check `nslookup`, `docker info` and `docker compose version` on the target setup.
3. In a fresh checkout on the server, run `./stitch setup analytics.example.com` with the actual domain. Save the generated `.env.production` separately in the installation's secret store. It contains credentials for the database, Redis, Grafana and the application key. Do not regenerate it for an existing installation.
4. Configure an eligible provider key in that file or add a key after the first sign-in. Review private database destinations and daily limits. The production configuration requires sign-in and limits public ingress to the edge service.
5. Run the following in the project root, using the actual owner email.

```bash
./stitch start
./stitch owner owner@example.com
./stitch status
```

Check HTTPS, readiness, sign-in and membership. Import a synthetic dataset, approve the metric definitions, run one bounded question and inspect the evidence. Check that the worker finishes and that a scheduled result can be read by an authorized person. If startup fails, use `./stitch logs edge`, `./stitch logs api` and [the incident guide](runbook.md).

Use `./stitch password EMAIL` to reset an account. Apply future environment changes with `./stitch start`. `./stitch stop` brings the stack down and retains its volumes. Changing `POSTGRES_PASSWORD` in the settings alone does not update an initialized database.

## Settings to verify before rollout

| Setting | Current use |
|---|---|
| `WORKSPACE_DAILY_RUN_LIMIT` and `WORKSPACE_DAILY_COST_LIMIT_USD` | Default workspace allowances are 200 runs and USD 25 daily. Keep a separate provider-side limit for paid model tests. |
| `GLOBAL_DAILY_RUN_LIMIT` and `GLOBAL_DAILY_COST_LIMIT_USD` | Apply the system-wide ceiling as well. A workspace quota alone cannot bound the whole deployment. |
| `MAX_ACTIVE_RUNS` | Combined root-run concurrency needs testing with the worker, database connections and provider rates. The default is one. |
| `PRIVATE_DATABASE_HOSTS`, `POSTGRES_PORTS`, `MYSQL_PORTS` | The production overlay defaults to no private database hosts. List only required destinations. The ordinary database ports are 5432 and 3306. |
| `LIVE_QUERY_TIMEOUT_SECONDS` and `LIVE_QUERY_MAX_ROWS` | Current PostgreSQL read defaults are 30 seconds and 2,000,000 rows. Faster lanes require tighter per-request limits. |
| `BACKUP_HOUR_UTC` and `BACKUP_KEEP_DAYS` | Daily server backups default to 02:00 UTC and 14 days of retention. Verify actual backup health and off-host retention. |

## Backups and updates

The server stores its database dump and artifact archive together under `backups/server/`. Retain the matching settings file separately. Copy backups to protected off-host storage and rehearse recovery on an isolated installation. Verify that the database, files, version and credential key correspond to the same installation.

- `./stitch backup` creates a manual backup. Verify its `SHA256SUMS` and record its timestamp, code version and location. Inspect `./stitch logs backup` for scheduled backup failures.
- `./stitch update` requires tracked files to be clean. It makes a `before-update` backup, pulls a fast-forward update and restarts the stack. Schedule maintenance time and confirm readiness, migrations and a representative run afterwards.
- Development uses `make backup-dev` and `make restore-dev BACKUP_DIR=./backups/<folder>`. Keep development and server backups in their respective workflows.

## Restore or roll back

**Restoring replaces the current database, files and queue state.** Changes after the selected backup will be lost. Verify the target installation, timestamp, outage approval and recovery point first. Keep the current backup and settings available for recovery.

1. Use a compatible checkout. For an update rollback, identify the revision in the selected `before-update` folder's `version` file. On a replacement server, restore the original settings file and start the stack before restoring its data.
2. Copy the backup directory into `backups/server/`. Run `./stitch restore backups/server/<folder>` with the selected folder name. The script validates checksums, requests confirmation and takes a safety copy by default. Keep that protection enabled.
3. The script restores into a temporary database, replaces the application database and artifacts, clears the installation's Redis state, starts the services and runs reconciliation. Inspect the final output and service logs before reopening traffic.
4. Verify a known historical answer, an authorized export, a live-source credential and a scheduled card. Confirm that approvals, evidence, queued runs and accounting agree. If the installation marks disagree, stop cleanup and investigate the database and artifact pairing.

## Credential rotation

Rotate exposed provider credentials at their source and replace the old values in Stitch. For a planned application-key change, save both keys securely, put the new key first in `APP_MASTER_KEY=new,old` and run `./stitch start`. Re-encrypt stored provider keys and live database credentials using the active production configuration.

```bash
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml exec api python -m app.jobs.rotate_credentials
```

Verify the operation and access with the new key before taking the old key out of the active configuration and restarting. Retain the necessary keys for historical backups under the recovery policy. Use `make rotate-keys` only for the corresponding development setup.
