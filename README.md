# Stitch

Stitch answers analytics questions using typed queries, collected evidence and answer checks. It works with imported snapshots and live PostgreSQL. Saved cards can rerun their queries on a schedule.

**[Read the backend architecture and delivery plan](docs/README.md)** · [Architecture diagram](final_analytics_agent_harness_architecture.svg)

The backend runs Quick and Deep investigations. The [opt-in Metric endpoint](docs/runtime.md#explicit-metric-runs) returns a cited answer for an approved metric with one typed query and zero model calls. The remaining design includes automatic routing, single-query analysis and tested dashboard specifications.

## Documentation

| Task | Guide |
|---|---|
| Compare the current backend with the five-lane design | [Implementation sequence, dependencies and acceptance checks](docs/README.md) |
| Design admission, execution, verification and delivery | [Runtime contracts](docs/runtime.md) |
| Configure data sources, roles, metrics and providers | [Data and access](docs/data-and-access.md) |
| Understand the 24 analytical skills and 10 permitted tool names | [Skills and tools](docs/skills-and-tools.md) |
| Reproduce the baseline and grade candidate builds | [Evaluation guide](docs/evals.md) and [scenario pack](backend/eval/harness/scenarios.yaml) |
| Review measured latency, proposed budgets and load tests | [Performance and cost](docs/performance.md) and [measurement data](docs/measurements.json) |
| Install, update or restore the stack | [Deployment](docs/deploy.md) |
| Respond to an alert or stop new work | [Incident runbook](docs/runbook.md) |

## Local setup

Use Docker Compose v2 and a shell with Make. For a fresh checkout, copy `.env.example` to `.env`. Set `POSTGRES_PASSWORD` and `APP_MASTER_KEY`. Configure a provider key for interactive model answers. The offline evaluation commands below need no provider key.

```bash
make doctor
make dev
make smoke
```

Open [the local workspace](http://127.0.0.1:8080), import sample data, approve its definitions and ask a question. Keep an installation with sign-in disabled on loopback. Use `make stop` to stop the development stack.

## Quick backend checks

From `backend/`, use Python 3.11–3.13 with [the development dependencies](backend/requirements-dev.lock) installed in a test environment.

```bash
python -m pytest -q tests/test_harness_pack.py tests/test_metric_runs.py tests/test_no_patterns.py
python -m eval.harness.score
python -m eval.harness.metric --out eval/reports/metric.jsonl
python -m eval.harness.probe --samples 1
```

The scorer validates 48 scenario definitions when invoked without traces. The Metric command runs and grades six scenarios through an isolated API. The skill probe exercises typed operations on synthetic tables. See [the evaluation results](docs/evals.md) for the test conditions and remaining coverage.
