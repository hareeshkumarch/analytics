# Stitch

Stitch is an evidence-backed analytics workspace. You import a read-only snapshot of your data, approve its metric definitions, and ask questions in plain language. A model answers through a bounded tool loop: it proposes typed queries that are validated, compiled and run in DuckDB, and every figure in an answer links to the query and rows behind it. Answers become dashboards that re-run themselves when newer data arrives.

Built with FastAPI, PostgreSQL, DuckDB and SQLGlot, a LangGraph supervisor with Deep Agents planning, specialists, a reviewer and an answer composer, 7 LLM provider adapters, and a Next.js App Router frontend.

## What it does

- **Typed analysis, never model-written SQL.** Aggregates, details, period comparisons, contribution, distributions, percentiles, outliers, trends with running totals, cohort retention, ordered funnels with a time window, tests of whether a difference is real, effects with other factors held equal, correlation with or without a delay, concentration, customer segments by recency, frequency and spend, items bought together, time between events, new and returning customers, customer lifetime value, what-if scenarios ([how each works](docs/analyst-skills.md)), forecasts (backtested method choice with 95% bounds), unusual periods, reconciliation, and "why did it change" split into mix and rate drivers. Queries can join other tables through checked lookups, count exact copies of a row once, and combine results with `calculate`, including fixed numbers and day counts.
- **Guards in the compiler and tools.** Joins that would count rows twice stop with `JOIN_FANOUT`; averages, ratios and distinct counts can't be added up (`NON_ADDITIVE_ROLLUP`); mixed time zones compare as real timestamps; single records stay out of the model; tables with copied rows are flagged to the model and under the answer.
- **Checked answers.** Every figure is tied to a cited result cell, checked before the answer is shown, and corrected or marked for review when it doesn't match. Deep mode plans steps, runs specialists in parallel, has a reviewer re-run key queries and composes one answer.
- **A conversation, not a form.** Follow-ups remember the thread; rules the person states ("net sales means paid orders minus refunds") are kept per dataset and reach every later question; the person can steer while an answer is being written, flip an assumption, or answer a clarifying question.
- **Dashboards from chat.** Ask for a dashboard and approve the proposed cards; edit cards in place or by asking, with undo and redo; open instantly from cached results; changes and re-runs are pushed to every open page; cards re-run themselves on newer data or on a schedule and can alert when a figure crosses a limit.
- **Evaluated, not assumed.** A seeded trap warehouse of 94 cases (duplicated keys, case variants, Simpson's paradox, sparse days, semi-additive stock, mixed time zones, copied rows, cohorts picked by a date filter, funnel steps out of order, repeated visitors in an A/B test, shared trends, cases still open, overlapping what-if changes, weekly patterns and noise, prompt injection, unanswerable questions) is graded by code, three trials each, in CI, with an 11-case held-out warehouse beside it.
- **No pattern matching for meaning.** The model decides meaning through typed tools and structured output; code only validates. Tests fail the build on any regular expression in the backend or frontend.

## Run it

```bash
cp .env.example .env   # set POSTGRES_PASSWORD, APP_MASTER_KEY and at least one provider key
make dev               # Postgres, Redis, API, worker and web on 127.0.0.1
```

Open http://127.0.0.1:8080, choose **Try with sample data**, and ask a question. Set `SIGN_IN=required` to put the workspace behind accounts; the first account is created at `/signin`, and owners add viewers, editors and owners under Settings → People.

## Put it on a server

```bash
./stitch setup stitch.yourcompany.com   # random secrets in .env.production
./stitch start                          # HTTPS, sign-in, daily backups
./stitch owner you@yourcompany.com
```

[`docs/deploy.md`](docs/deploy.md) has every step from an empty Linux server, with updates, backups and restore.

## Checks

```bash
cd backend && python -m pytest -q                      # backend tests
cd backend && python -m app.evaluation --seat scripted # trap-warehouse suite, pass^3
cd frontend && npm run test:unit && npm run test:e2e  # unit and browser tests
```

## Docs

- [`docs/architecture.md`](docs/architecture.md)
- [`docs/orchestration.md`](docs/orchestration.md): the tool loop, query operations, joins and guards
- [`docs/dashboards.md`](docs/dashboards.md)
- [`docs/evaluation.md`](docs/evaluation.md)
- [`docs/connectors.md`](docs/connectors.md)
- [`docs/semantic-layer.md`](docs/semantic-layer.md)
- [`docs/security.md`](docs/security.md)
- [`docs/operations.md`](docs/operations.md) and [`docs/runbook.md`](docs/runbook.md)
- [`docs/provider_matrix.md`](docs/provider_matrix.md)
- [`docs/design.md`](docs/design.md), the UI design rules

## Still open

Where work stands and how to carry it on: [docs/handoff.md](docs/handoff.md).


- **A run against real models** ([#160](https://github.com/hareeshkumarch/analytics/issues/160)). The trap suite runs in CI with a scripted analyst and has been run with an agent in the model's seat; the `model` seat and a nightly run need a provider key.
- **A server and a domain** ([#161](https://github.com/hareeshkumarch/analytics/issues/161)). The production setup is ready ([`docs/deploy.md`](docs/deploy.md)); where it runs is for the owner to choose. Backup alerts and a fresh-setup restore ([#147](https://github.com/hareeshkumarch/analytics/issues/147)) and a question through the worker in CI ([#148](https://github.com/hareeshkumarch/analytics/issues/148)) are left.
- **Single sign-on** ([#162](https://github.com/hareeshkumarch/analytics/issues/162)). Accounts use email and password; SSO needs an identity provider to connect.
- **Live MySQL and BigQuery.** PostgreSQL can be read live; other databases and warehouses are imported.
- **The rest of the browser walk-through** ([#152](https://github.com/hareeshkumarch/analytics/issues/152)) and checks against real services ([#163](https://github.com/hareeshkumarch/analytics/issues/163)).
- Every open item is an [open issue](https://github.com/hareeshkumarch/analytics/issues).
