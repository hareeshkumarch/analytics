# Handoff

## What main does today

Stitch is an AI analytics workspace: import files or databases, approve the metric definitions, ask questions in chat, and pin checked answers to dashboards. The backend is FastAPI with DuckDB/SQLGlot queries and a LangGraph deep-agent harness; the frontend is Next.js. Every figure in an answer is checked against query results before it is shown. See the README for the feature list and `docs/` for each part.

## Merged on Dec 24

- #168, #171, #175: live, read-only PostgreSQL. Connect a database live from the Data page, ask without importing it, and see on cards and answers that the data is live and when it was read (#143, #144, #145).
- #169: a server setup with HTTPS, secrets, backups and a deploy guide ([`docs/deploy.md`](deploy.md)) (#146, #149).
- #142: the old analysis engine and its `AGENT_RUNTIME` setting are removed (#151).
- #172: the grader reads one query per period as a table of periods, so the customers-by-quarter blind miss passes (part of #153).
- #141: distinct counts in period comparisons; trend `starting_from` and `starting_to` on their own; merged spreadsheet cells, kept as bounds; times with offsets; re-uploaded workbooks keep their table names (#150).
- #170: this file.

## Not yet proven

- Live PostgreSQL: the whole path in a browser against a real database, hosted databases, TLS connections, and versions other than 16. Live MySQL and BigQuery are not built.
- Production setup: the restore drill (#147) and the CI job that starts the production stack (#148) are partly done.

## Open pull requests

| Branch | Pull request | What it holds | Issues | State |
|---|---|---|---|---|
| `claude/ratio-ab-test` | #174 | `compare_groups` with `per`: a ratio of two totals such as revenue per session, tested with the delta method over entities | #155 | Unit tests pass; the eval case is still to add |
| `claude/live-walk` | #176 | A CI job that starts the real app with the scripted seat and walks one person's path in a browser at desktop and phone size, screenshots kept; viewers no longer see editing the server refuses | #152 | The owner's path passed at both sizes; viewer fix pushed |
| `claude/season-test` | none yet | `season_pattern`: is a weekly or yearly pattern real, with the trend out and neighbouring periods allowed for | #156 | Tests and four eval cases pass; three eval-suite tests still need the new table and cases |

Not started: #154 (what-if over several columns), #157 (large files), #158 and #159 (checker calibration, shadow replay), #163 (checks against real services), #164 (verified example questions). #153 still wants tests for a missing and a swapped quarter.

## Run, test and deploy

- Local: copy `.env.example` to `.env`, then `make dev` (Docker Compose) and open http://127.0.0.1:8080. `make stop` stops it.
- Backend checks: `cd backend && ruff check app tests && mypy app && python -m pytest`.
- Frontend checks: `cd frontend && npx tsc --noEmit && npx vitest run`.
- Evals: `make eval` (scripted seat, trap warehouse), `make eval EVAL_ARGS="--warehouse subscriptions"`, `make eval-faults`. Details in `docs/evaluation.md`.
- Deploy: follow [`docs/deploy.md`](deploy.md).

## Real-model evals

Add a provider key as a GitHub secret (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `GEMINI_API_KEY`), then run `make eval EVAL_ARGS="--seat model"` locally with the same key in `.env`. The scripted, blind-replay and fault runs need no key.

## Only the owner can supply

- A model API key (#160).
- Hosting and a domain (#161).
- An identity provider for single sign-on (#162).
- Credentials for any live warehouse to connect.
