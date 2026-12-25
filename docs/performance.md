# Latency, capacity and cost plan

[Implementation plan](README.md) · [Runtime](runtime.md) · [Skills and tools](skills-and-tools.md) · [Evaluation](evals.md)

**Measurement boundary.** Treat 2, 8 and 60 seconds as proposed p95 targets for the interactive lanes. An external API test sends the request and stops the clock on receipt of the first complete guarded result. Include worker queue time. Track acknowledgement, first progress, first model token and final completion separately. Browser rendering falls outside this backend plan, so API results alone cannot establish the time a person waits to see an answer.

## Current measurements

Measurements on 24 December 2026 used repository revision `e04e53e` mounted in the local Linux API image, Python 3.13.18, DuckDB 1.1.3, SQLGlot 26.0.0 and Arrow 23.0.1. Docker reported 8 CPUs and about 7.6 GiB of memory. The machine was shared. Each suite below used a single trial worker, inline execution, a scripted or recorded provider, the FastAPI test client and a disposable SQLite app database. PostgreSQL denotes the analytical source. The two warehouses used seeds 20261223 and 20261224. The larger one contains 200,000 orders across 15 fixture tables in total.

| Source and answer provider | Distinct cases | Trials passed | p50 | p95 | p99 |
|---|---:|---:|---:|---:|---:|
| Imported trap, scripted | 90 | 270/270 | 262 ms | 473 ms | 836 ms |
| Imported subscriptions, scripted | 11 | 33/33 | 236 ms | 444 ms | 488 ms |
| PostgreSQL trap, scripted | 90 | 90/90 | 509 ms | 1,480 ms | 3,021 ms |
| PostgreSQL subscriptions, scripted | 11 | 11/11 | 386 ms | 1,037 ms | 1,037 ms |
| Imported trap, replay | 86 | 92/92 | 441 ms | 897 ms | 1,426 ms |
| Imported subscriptions, replay | 11 | 11/11 | 1,010 ms | 4,502 ms | 4,502 ms |

[run_trial](../backend/app/evaluation/suite.py) times all turns in a case, retrieving the answer, evidence, model-call and usage records, and grading. Dataset generation and import happen before timing. Provider network time, production queues, browser rendering, real model behavior and WAN latency are absent. With 11 observations p95 and p99 are the maximum. These are diagnostic current-harness observations. They cannot establish compliance with a future lane SLO or isolate a causal performance difference.

The most common path in the trap scripted run used three simulated model calls on the final turn in 213 of 270 trials. Removing model calls from the Metric path and combining intent resolution with query planning are the first hypotheses to test. No model speedup or dollar saving is assumed.

### Per-skill timings

Each row represents 50 result-cache misses and 50 immediate hits with identical query, semantic version and scope within a pair. The probe varies the synthetic semantic ID between pairs to force new result-cache entries. File-system, Arrow and profile caches may be warm. A miss is specific to the result cache. Fixtures differ in size and task, so these numbers are unsuitable for ranking algorithms against each other.

The clock wraps `AnalyticsToolbox.execute`. It includes parsing, any auxiliary privacy checks, execution, evidence building and model-safe serialization. It excludes fixture creation, independent grading, model generation, network calls and the proposed new gates. Figures are in **milliseconds**. [Full data](measurements.json) · [Probe](../backend/eval/harness/probe.py)

| Operation | Miss p50 | Miss p95 | Hit p50 | Hit p95 |
|---|---:|---:|---:|---:|
| `aggregate` | 44.9 | 83.8 | 3.9 | 12.7 |
| `detail` | 16.6 | 21.5 | 1.3 | 2.6 |
| `compare_periods` | 25.8 | 38.4 | 4.4 | 6.9 |
| `contribution_breakdown` | 17.3 | 29.8 | 2.0 | 4.5 |
| `distribution` | 23.3 | 31.2 | 5.3 | 9.2 |
| `reconciliation_lookup` | 30.2 | 75.7 | 6.4 | 18.7 |
| `trend` | 57.3 | 93.8 | 21.8 | 42.1 |
| `forecast` | 43.0 | 60.4 | 7.6 | 12.8 |
| `anomalies` | 33.3 | 54.9 | 9.0 | 21.3 |
| `percentiles` | 16.8 | 21.2 | 2.0 | 3.0 |
| `outliers` | 32.0 | 51.2 | 6.8 | 15.3 |
| `cohort_retention` | 63.7 | 87.8 | 10.3 | 19.0 |
| `funnel` | 57.4 | 79.9 | 11.9 | 18.4 |
| `compare_groups` | 46.5 | 76.4 | 7.1 | 14.2 |
| `adjusted_effects` | 73.0 | 118.0 | 14.1 | 30.2 |
| `correlation` | 26.9 | 36.0 | 6.6 | 12.2 |
| `concentration` | 67.3 | 169.9 | 13.0 | 47.0 |
| `rfm_segments` | 62.5 | 77.3 | 16.7 | 27.9 |
| `bought_together` | 53.4 | 76.0 | 14.4 | 23.6 |
| `time_between` | 42.0 | 52.7 | 11.9 | 16.9 |
| `new_vs_returning` | 55.8 | 75.7 | 14.8 | 22.8 |
| `lifetime_value` | 145.9 | 178.4 | 17.8 | 31.5 |
| `season_pattern` | 38.9 | 58.9 | 7.4 | 14.2 |
| `what_if` | 32.6 | 47.9 | 9.4 | 14.4 |

The aggregate probe's miss p95 was 83.8 ms and hit p95 was 12.7 ms. Engine time is only part of the two-second path. Measure the full request before adding a distributed result cache. The live trap suite had a slowest case of 3.021 s, so validate the live Metric path separately before enabling it.

## Proposed service levels and hard limits

The diagram supplies the three interactive times and specifies background execution for Deep and Dashboard. Every other limit below is an initial proposal for load testing. [profiles.yaml](../backend/eval/harness/profiles.yaml) supplies the values to the scenario scorer. It does not change current runtime settings.

| Route | Target p50 | Target p95 | Hard deadline | Max model attempts | Max logical IRs | Max source reads | Max tool calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| Metric | 0.6 s | 2 s | 3 s | 0 | 1 | 4 | 0 |
| Query | 3 s | 8 s | 12 s | 3 | 1 | 6 | 1 |
| Analyst | 20 s | 60 s | 90 s | 10 | 8 | 32 | 16 |
| Deep | 120 s | 300 s | 660 s | 36 | 16 | 80 | 64 |
| Dashboard to preview | 45 s | 120 s | 240 s | 12 | 36 | 120 | 32 |
| Ask or reply | 1 s | 3 s | 5 s | 2 | 0 | 0 | 1 or 0 |
| Reject | 0.1 s | 0.25 s | 1 s | 0 | 0 | 0 | 0 |

For Deep and Dashboard, return a durable job ID in ≤1 s p95 from request receipt and measure completion separately. Acknowledge before expensive classification where the channel supports queued execution. For an escalation, preserve the original start time. Report time to escalation, cumulative time to result and the initial target miss. Human wait for clarification or approval is recorded separately. Never reset work already charged.

### Interactive stage allocation

These are design allocations in milliseconds for a representative request, including queueing and retries. They sum to each lane target. Separately measured stage percentiles do not add up to an end-to-end percentile. Test the actual request distribution.

| Critical path stage | Metric | Query | Analyst |
|---|---:|---:|---:|
| Gateway, policy and queue | 150 | 300 | 1,000 |
| Resolve intent and plan | 50 | 2,200 | 3,000 |
| Retrieve and bind context | 150 | 400 | 2,000 |
| Execute reads and any analytical tool loop | 850 | 2,100 | 35,000 |
| Verify evidence and allow bounded repair | 250 | 1,200 | 10,000 |
| Compose, render and guard | 150 | 1,200 | 6,000 |
| Persist, serialize and transfer response | 200 | 400 | 1,500 |
| Remaining headroom | 200 | 200 | 1,500 |
| **Total** | **2,000** | **8,000** | **60,000** |

### Code changes that determine speed

1. **Avoid unnecessary reads.** [Current orchestration](../backend/app/application/services/orchestration_service.py) builds the dataset card before deciding the route. Resolve typed actions first. Cache approved metadata by revision. Precompute safe facts during import. Request only relevant table details for free text.
2. **Protect interactive capacity.** [Celery](../backend/app/jobs/celery_app.py) inherits a default of one active root run. [Outbox publication](../backend/app/jobs/outbox.py) currently submits a single task kind. Put admission and short work on an interactive queue. Route Deep, Dashboard and scheduled work to background workers. Bound worker and per-source concurrency together. Recheck cancellation and actor scope after waiting.
3. **Propagate deadlines.** Current [Quick limits](../backend/app/domain/limits.py) are 120 active seconds plus a 60-second check window. Default query timeout is 15 seconds. Live reads can wait 30 seconds, and the provider timeout can reach 120 seconds. Derive an absolute deadline at admission. Cap provider retries, connection acquisition, source statement, DuckDB, privacy probes and task joins by time remaining after the final guard reserve. Checkpoint remaining work rather than silently extending a deadline.
4. **Bound model round trips.** A clean Query can use one structured planning call, one analytical IR and a deterministic table or chart. Reserve additional attempts for unresolved intent, schema repair or a meaning check. Do not call a second model just to repeat a verified number. Use a constrained response when there is no time for safe synthesis.
5. **Control fan-out.** Deduplicate equal normalized queries per scope. Start with two concurrent Deep specialists and two simultaneous card reads per dashboard. Coalesce refreshes for the same card and version. Keep initial card totals, comparisons and trends inside the counted budget. Return a smaller tested preview if explicitly accepted, otherwise stop.
6. **Keep caching safe.** Measure misses, hits, stale rejections and time saved independently for facts and results. The current snapshot result cache is per process. Start there. For live sources, label read times and use explicit freshness bounds. Disable result reuse where invalidation or rights cannot be proved.

## Benchmark and capacity protocol

| Test | Workload | Pass condition |
|---|---|---|
| Cold and warm | Restart API and workers for cold starts. For warm runs repeat permitted IDs. Measure ordinary unique questions separately from hot repeated requests. | Publish p50, p95, p99, error rate, sample size and hit rate by lane and source. No cached answer crosses scope. |
| Data scale | Imported data at 10k, 200k and up to 1M rows within configured file and byte limits. Live PostgreSQL with actual indexes, slow connections and variation in cardinality. Include wide schemas and multi-table joins. | Stay within policy, report refused or unsupported sizes, compare all results against independent references. |
| Steady load | Start at 0.25 requests/s and double until saturation. Example mix 40% Metric, 30% Query, 20% Analyst, 5% Deep and 5% Dashboard. Run 5 minutes of warm-up and 30 minutes of measurement per step. Repeat three times. | Find the largest sustainable arrival rate with no queue growth, at least 99% technical success and all lane targets met. Report refusals, clarification and escalation separately. |
| Burst and contention | Five times the sustainable rate for 60 seconds, simultaneous dashboard refresh and long-running Deep jobs. Include two tenants and a hot metric. | No interactive starvation, duplicate work or unbounded retries. Backpressure has a stable, safe reason. Confirm queues return to steady state. |
| Failure and recovery | Kill a test worker after checkpoint, slow a live source, simulate a provider 429 and verify a broken stream, revoked role and failed guard. | No double settlement, late release or unsafe data. Resume only under a valid lease. Measure time to recovery. |

Use a fixed arrival schedule so slow responses do not reduce offered load. Run this on a separate synthetic test stack. Tune high-volume runs with a deterministic latency simulator calibrated against authorized fresh model samples. Set explicit caps before any paid run. Distinguish simulated from real provider results. Capture at least 200 completed observations per interactive lane and source for p95, aim for 1,000 for p99, and publish background sample sizes. Report the full distribution including slow failures separately. These sample counts are acceptance proposals.

For first-pass sizing, estimate worker slots as arrival rate × observed **mean** service time ÷ target utilization, rounding up. For example, 2 short requests/s at 1.5 s mean service and 65% utilization imply 5 slots. This is illustrative. Measure provider concurrency, database pool usage, CPU and memory before selecting capacity. Limit combined specialist and card concurrency across worker processes.

## Cost and observability

- Keep [provider cost accounting](../backend/app/domain/providers.py) and the [budget ledger](../backend/app/adapters/persistence/repositories/budgets.py). Reserve potential input and output tokens before each attempt. Reconcile actual input, cached reads, cache writes and output prices. Track provider charges separately from database bytes, elapsed time and infrastructure. Unknown prices remain unknown.
- Proposed model-cost ceilings per request are $0 for Metric, $0.05 for Query, $0.40 for Analyst, $2.00 for Deep, $1.00 for Dashboard creation and $0.02 for model-assisted help or clarification. The strictest workspace, global, provider and lane policies win. Saved-spec refresh incurs no model charge. Count its data cost. Calibrate these ceilings against actual provider billing.
- Keep limits on model attempts, tokens, spend, reads and elapsed time independent. Never bypass checks because of a low cost ceiling. If model pricing is unknown under a mandatory cap, select a priced eligible model or stop. Escalation must remain within the request's authorized ceiling.
- Report model dollars per verified answer as total billed spend including failures and retries divided by verified delivered analytical answers. With no verified answer report unavailable. Also report total spend, rejected requests, partial results and spend per lane. Synthetic seats' usage is unsuitable for pricing decisions.
- Extend [ops metrics](../backend/app/application/services/ops_metrics.py) and [tracing](../backend/app/bootstrap/tracing.py) with lane, stage, outcome, source type and cache state. Time admission, queue wait, resolver tier, context, provider wait, query, verifier, render, guard, first public event and completion. Correlate by trace ID in protected traces. Never put questions, SQL, names or identifiers in Prometheus labels.
- Alert when interactive p95 exceeds target over two consecutive 15-minute windows with at least 50 completions, technical errors exceed 1%, queue age rises continuously, or cost per verified answer rises 20% against matched control. A confirmed rights, release or approval breach triggers an immediate stop and review independent of volume.
