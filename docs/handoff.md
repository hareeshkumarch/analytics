# Handoff

## What main does today

Stitch is an AI analytics workspace: import files or databases, approve the metric definitions, ask questions in chat, and pin checked answers to dashboards. The backend is FastAPI with DuckDB/SQLGlot queries and a LangGraph deep-agent harness; the frontend is Next.js. Every figure in an answer is checked against query results before it is shown. See the README for the feature list and `docs/` for each part.

## Open branches

| Branch | Pull request | What it holds | Issues | State |
|---|---|---|---|---|
| `claude/stitch-gaps` | #141 | Distinct counts in period comparisons, trend `starting_from` without a year comparison, merged spreadsheet cells, times with offsets, re-uploaded workbooks keep their table names, merged-cell memory guard | #150 | Unit tests green; CI's blind replay fails on three recorded answers (two time-zone cases and the web-by-quarter follow-up) because the tools now behave differently. Re-record those three cases, or merge `claude/trend-window` into it first. |
| `claude/trend-window` | none | On top of #141: a trend with `starting_from` keeps the first periods from that date, and trend takes `starting_to` | #150 | Work in progress, not run in CI |
| `claude/drop-legacy-engine` | #142 | Removes the old analysis engine and the `AGENT_RUNTIME` setting | #151 | One test compares two tool calls in a fixed order and failed in CI; sort before comparing, then rerun |
| `claude/period-split-grading` | none | The grader reads one query per period as a table of periods; the customers-by-quarter blind miss passes on replay | #153 | Ready for a pull request |
| `feat/live-postgres-queries` | | Live, read-only Postgres queries | #143 to #145 | See that branch |

Not started: #152 (end-to-end run in a browser), #154 to #156 (skills), #157 (large files), #158 and #159 (checker calibration, shadow replay).

## Run, test and deploy

- Local: copy `.env.example` to `.env`, then `make dev` (Docker Compose) and open http://127.0.0.1:8080. `make stop` stops it.
- Backend checks: `cd backend && ruff check app tests && mypy app && python -m pytest`.
- Frontend checks: `cd frontend && npx tsc --noEmit && npx vitest run`.
- Evals: `make eval` (scripted seat, trap warehouse), `make eval EVAL_ARGS="--warehouse subscriptions"`, `make eval-faults`. Details in `docs/evaluation.md`.
- Deploy: see `docs/deploy.md` where it exists; otherwise the Compose file is the reference setup.

## Real-model evals

Add a provider key as a GitHub secret (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `GEMINI_API_KEY`), then run `make eval EVAL_ARGS="--seat model"` locally with the same key in `.env`. The scripted, blind-replay and fault runs need no key.

## Only the owner can supply

- A model API key (#160).
- Hosting and a domain (#161).
- An identity provider for single sign-on (#162).
- Credentials for any live warehouse to connect.
