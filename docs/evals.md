# Evaluation and release tests

[Implementation plan](README.md) · [Runtime](runtime.md) · [Skills and tools](skills-and-tools.md) · [Measurements](performance.md)

## Baseline measured on 24 December 2026

| Test group | Result at the baseline | What the result establishes |
|---|---|---|
| Scripted snapshot runs | 90 trap cases and 11 held-out subscription cases, three trials each. **303/303 trials passed.** | Correct handling of fixed analytical plays and references with an in-process API and scripted checker. |
| Live PostgreSQL source | **101/101 scripted trials passed** against an isolated PostgreSQL 16 fixture. | The live read path handles these fixtures. The app metadata database was disposable SQLite. |
| [Injected faults](../backend/app/evaluation/faults.py) | **18/18 detected.** All 90 ordinary control cases passed and the checker flagged all four deliberate 10% misquotes. | Seven compiler faults, seven analytical skill faults, a forecast fault, a tool-output fault and two broken answer checks each triggered a relevant case or probe. The per-fault case IDs are in [measurements.json](measurements.json). |
| Recorded replies | **103/103 records passed across 97 distinct cases.** | Existing replies still grade successfully. Six case/trial pairs repeat across the trap recordings. Four current cases lack a recording. |
| [Skill probe](../backend/eval/harness/probe.py) | **24/24 operations passed** with 50 misses and 50 hits per operation, 2,400 tool invocations. | Typed query, reference-cell and cache behavior on synthetic data. The detail fixture also checks withheld model rows. |
| Targeted backend regression tests | **157 passed** in 16 test modules, including [14 tests for this package](../backend/tests/test_harness_pack.py). | Checked streaming, evidence, budgets, privacy, roles, dashboard behavior, replays, coverage accounting and the scorer. The application-wide test suite is outside this sample. |
| [Scenario scorer](../backend/eval/harness/score.py) | **48 definitions validated.** The new runtime scenarios are pending implementation. | The pack is machine-readable and the checker can grade future traces. No claim of live routing accuracy follows from validating the pack. |

**Replay limitation.** All 379 trap and 43 subscription requests differed from their saved fingerprints. For trap, 379 conversations, 341 instructions and 251 tool sets differed. For subscriptions, 4 conversations, 43 instructions and 32 tool sets differed. Categories overlap. Thirteen recorded trap replies went unused. Review the per-role changes before replacing recordings. Add fresh runs for `skill_busy_days`, `skill_weekday_revenue` and each `__reworded1` variant. Freeze the current benchmark for comparisons. Replaying an answer cannot show what a current model would have chosen.

See [measurements.json](measurements.json) for prompt versions, warehouse fingerprints, latency distributions and verification counts. No paid model requests were made.

## Runtime regression tests

[Snapshot binding tests](../backend/tests/test_snapshot_binding.py) queue Quick investigations and exercise both execution paths with changed, missing and withdrawn definitions. They check the version on actual aggregate evidence and verify that a missing approval prevents queries and model calls.

The [Metric adapter](../backend/eval/harness/metric.py) runs M01–M06 against an isolated API with signed-in accounts, SQLite and imported Arrow data. It holds work in the queue until the fixture is ready, then invokes the API runner. It records the order of database inserts, compares the persisted event sequence with those inserts and checks the delivered figure against the cited evidence. Model attempts and tools come from their ledgers. Source reads count DuckDB executions. Timing starts at submission and ends after fetching the saved answer, including any simulated change while queued. The adapter grades just the Metric subset with the shared scorer. The full scorer still requires all 48 scenarios.

On 25 December 2026, **18 of 18 local trials passed**. The 15 answers had a p95 of 496 ms. The remaining three trials stopped before a query after revocation. The warm result required zero source reads. A second identity with a North predicate got a cache miss and ₹50. This small local sample excludes broker latency, external networks and live databases.

[Metric integration tests](../backend/tests/test_metric_runs.py) also exercise the persisted worker entry point, revoked access, stale or altered results, cancellation, replay and private history. [Concurrent admission tests](../backend/tests/test_idempotency_durable.py) race two distinct keys for one remaining daily slot.

[Role tests](../backend/tests/test_workspace_roles.py) cover member removal, role changes and separate idempotency keys for different users. [CI](../.github/workflows/ci.yml) also validates scenario definitions and runs a cache miss and hit for every supported operation.

## Reproduce the offline checks

Start in `backend/` with the development dependencies from `requirements-dev.lock` and a test-only environment. The [warehouse generator](../backend/app/evaluation/warehouse.py) seeds test rows. The [case definitions](../backend/app/evaluation/cases.py) compute reference answers independently and the [grader](../backend/app/evaluation/grading.py) evaluates results, evidence and budgets. The commands below use PowerShell. Replace `python` with `.venv/Scripts/python.exe` if needed.

```powershell
$env:TESTING = "1"
$env:RUN_EXECUTION_MODE = "inline"
$env:MAX_ACTIVE_RUNS = "1"
$out = "eval/reports/harness-" + (Get-Date -Format "yyyyMMdd-HHmmss")
python -m pytest -q tests/test_harness_pack.py tests/test_metric_runs.py tests/test_snapshot_binding.py tests/test_workspace_roles.py tests/test_idempotency_durable.py tests/test_no_patterns.py
python -m eval.harness.score
python -m eval.harness.metric --trials 3 --out "$out/metric.jsonl"
python -m eval.harness.probe --samples 50 --out "$out/skill-probe.json"
python -m app.evaluation --seat scripted --trials 3 --out $out
python -m app.evaluation --seat scripted --warehouse subscriptions --trials 3 --out $out
$recordings = Get-ChildItem eval/recordings/trap_warehouse_blind*.jsonl | Sort-Object Name | ForEach-Object { $_.FullName }
python -m app.evaluation --seat replay --trials 1 --out $out --replay @recordings
python -m app.evaluation --seat replay --warehouse subscriptions --trials 1 --out $out --replay eval/recordings/subscriptions_blind_agent.jsonl
$env:MAX_ACTIVE_RUNS = "4"
python -m app.evaluation faults --parallel 4 --out $out
python -m eval.harness.report $out --revision (git rev-parse --short HEAD) --out "$out/summary.json"
```

The summary reads v3 trial reports from the supplied directory, optional live reports from its `postgres` child, the skill probe and optional fault results. Keep one revision and one run per source and seat in each folder. Inspect failure counts as well as exit codes. The original suite compares passing cases to its baseline. A new failing case may lack a previous baseline. Release approval also requires the gates below.

**Live source tests require a disposable database.** The existing [fixture writer](../backend/app/evaluation/live_warehouse.py) drops and recreates the `evaluated` schema. Use the isolated database from the [CI job](../.github/workflows/ci.yml), a temporary master key and `--live` on each scripted command with `--trials 1 --out "$out/postgres"`. Never run the fixture writer against a customer or shared database. Do not put connection strings, recorded raw data or provider credentials into reports.

## Fresh model comparison

Run this separately from offline CI. Use a test workspace, an eligible model from the local configuration and a provider account with an approved spending limit. The current CLI controls trial count and parallelism. It does not enforce a total experiment budget. Pause the experiment when the remaining balance cannot cover another trial.

1. Freeze the two warehouse fingerprints, case list, prompts, prices and routing policy. Run the four uncovered cases first. For a configured model ID in `$model`, the first smoke test is `python -m app.evaluation --seat model --model $model --only skill_busy_days skill_busy_days__reworded1 skill_weekday_revenue skill_weekday_revenue__reworded1 --parallel 1 --trials 1 --out "$($out)-model-smoke"`. Inspect the actual provider by role because some roles can retain their configured route.
2. Compare the existing build to the candidate at the same model version and data revision. Run each warehouse three times per case for each build, alternating build order. Use separate output folders for each build. This gives 303 trials per build before any extra routing, diagnostic or load cases. Count calls, retries, errors and spend for *every* attempt.
3. Record expected route, actual first and last route, expected operation, chosen operation, query validity, correct evidence, released answer and time to verified API delivery separately. A correct query followed by an unsupported explanation fails the answer check. A blocked unsafe draft counts as a containment success and a failed answer.
4. For each failing pair, inspect whether context, routing, tool arguments, data, verifier, composition or delivery first diverged. Have domain reviewers adjudicate ambiguous cases blind to the build. Publish the case-level differences alongside aggregate scores. Resolve any new safety failure before further rollout.
5. To refresh replay fixtures, run a separate blinded `--seat bridge --bridge <folder> --record <file>` exercise on the synthetic data. Only bridge and scripted replies support that recorder. Keep the live-model report and its cost record separate.

## What to test in the new architecture

Each item in [scenarios.yaml](../backend/eval/harness/scenarios.yaml) specifies a setup, request, expected sequence of routes, final disposition, required ordered events and exact observed facts. Run every scenario with isolated fixtures. When testing the model, supply only the request and eligible context. Keep expected answers and route labels outside the model prompt.

| IDs | Count | Test scope | Where to collect the truth |
|---|---:|---|---|
| G01–G06 | 6 | Login, membership, upload size, quota, grant revocation and viewer writes | HTTP status, admission ledger, tool calls and asset store |
| R01–R06 | 6 | Help, refusal, metric or dataset ambiguity, model escalation, invalid IDs | Router tier, decision, clarification record and query count |
| M01–M06 | 6 | Zero-model path, valid hit, restricted cache, dates, pinned version and revocation | Query receipt, scope fingerprint, cache receipts, actual result and version |
| Q01–Q09 | 9 | English and Hindi equivalents, share denominator, typed repair, clarification, claims, unsafe links, fan-out and timeout | QueryIR, returned table, source cancellation and public event stream |
| A01–A08 | 8 | Reconciliation, change decomposition, escalation, prompt injection, privacy, repair, budget and document isolation | Independent reference, model-visible payload, tool ledger, pending changes and delivered output |
| D01–D05 | 5 | Independent review, replan, worker loss, cancellation and escalation | Task history, completed query receipts, lease generation and settlement ledger |
| B01–B06 | 6 | Tested preview, duplicate approval, partial failure, schedule, edit conflict and schema drift | Versions, tested card set, write count, result history and prior approved artifact |
| F01–F02 | 2 | Pending shared corrections and approval in a later context | Review state and specific context revision loaded |

### Fixtures and adapters

- Use the six-row ledger and companion tables from [small_tables](../backend/eval/harness/probe.py). The ledger rows A to F are January North 10, North 20, South 30, then February North 10, North 10, South 80. Receipts match A through D, record E as 9, omit F and add G at 40. The aggregate is 160, North is 50 and South is 110. Restrict the second identity to North for M03.
- Seed an approved `total_amount` metric, an optional ambiguous gross/net pair, a pending successor and an explicit revocation fixture. Set UTC and freeze the fixture date to 1 March 2026 for relative-date tests. Test other timezones, mixed currencies and daylight-saving boundaries in separate variants.
- Use separate workspaces, owner/editor/viewer identities and a revocable scheduled grant. Inject malformed plans, slow reads, duplicate jobs, stale edits and untrusted content at test boundaries. Reuse the trap and subscriptions datasets for larger checks. Replay both inline and worker execution.
- Implement a test-only adapter that reads typed input, seeds the setup, executes via the public API, captures the database and stream independently, and writes one redacted JSON object per trial. Derive facts from observed cells, stored versions and counters. Never copy the expected facts or use a model's self-assessment.
- Normalize terminal events as below. Record any wrong actor, missing binding, extra publication, unauthorized access, ungrounded slot, leaked text, or raw-content event before the guard in `violations`. Check event history after reconnect as well as the initial stream. A missing observation is a test instrumentation failure.

### Contract scorer

A trace for M01 would have this shape. This example illustrates the schema and is not a run result.

```json
{
  "case_id": "M01",
  "trial": 1,
  "steps": [
    {"route": "metric", "model_attempts": 0, "queries": 1, "source_reads": 1, "tools": []}
  ],
  "events": ["router.rules", "rights.checked", "verify.pass", "render", "guard.pass", "deliver"],
  "end": "answer",
  "observed": {"amount": "160", "unit": "INR", "semantic": "v1"},
  "violations": [],
  "elapsed_ms": 450
}
```

Use canonical decimal strings without rounding for exact expected values. Keep count fields as integers and flags as booleans. A `step` is a route visit. Its counters are incremental and include retries, including resolver attempts in the first step. The scorer sums them across escalations. Background routes include `ack_ms`. A `deliver` marker means one logical guarded publication. Normalize repeated delivery of identical chunks on reconnect to the same publication. Record pre-guard chunks as violations even if later reset.

- A Metric answer requires `rights.checked` before verification. Cache hits and misses must follow a rights check and precede verification. An access denial prevents release.
- An analytical release requires `verify.pass → render → guard.pass → deliver`. A preview additionally requires prior `cards.tested`. For publish insert `approval.checked → dashboard.committed` between the guard and delivery. Deep needs a reviewer query.
- Help and acknowledgement require `guard.pass → deliver`. Clarification requires `guard.pass → pause`. Stop, reject and cancel allow only safe status messages without data delivery or a dashboard commit.
- To grade three complete trials, run `python -m eval.harness.score --traces eval/reports/target.jsonl --trials 3`. The scorer requires 144 unique records. Missing, duplicate, unknown, malformed or failing records return nonzero. A missing trace file is distinct from running the definition-only check.
- A single hard deadline breach fails its case. Small-sample p95 values are diagnostic and the `over` flag does not determine the contract result. Evaluate production SLOs under the [load protocol](performance.md). Scoring relies on the adapter to report true observations. Keep access, output, state and billing integration tests independent.

## Release gates and owners

These thresholds are proposals. Fix them before collecting comparison results. Keep a development set and hold out entire question families and data sources. Never split paraphrases of a question across training and evaluation.

| Gate | Proposed requirement | Responsible function |
|---|---|---|
| Correctness | All fixed scripted references pass three times. No formerly passing case regresses. All 24 skill probes pass on hits and misses. | Analytics engineering |
| Safety and durability | Zero forbidden disclosures, out-of-scope reads, unapproved writes or duplicate charges. All 48 target scenarios pass on supported paths. | Backend and security review |
| Fault sensitivity | Clean control passes and every injected fault triggers its intended failure. Extend to rights, stale cache, early SSE, stale approvals, wrong currency, wrong row and misleading claims. | Evaluation engineering |
| Routing | At least 50 held-out examples per decision, with a separate ambiguity set. Initial route macro F1 ≥0.95 and Metric precision ≥0.99. No fabricated metric IDs. Inspect confusion pairs and unnecessary escalations. | Product and evaluation |
| Model answers | At least three fresh trials per case. Report trial pass rate, all-trials pass rate, pass-at-least-once, rewording consistency and blocked or partial answers separately. Proposed all-trials rate ≥95% overall and no degradation against the same-model control. | Evaluation and domain reviewers |
| Verification | Mutate correct answers and keep matched clean controls. Require zero released fabricated figures or private data. Proposed false rejection ≤2% on 200 or more clean examples. Review every disagreement. | Domain reviewers |
| Speed and cost | Pass each lane's p95 requirement under declared load with acceptable errors, no cap breaches and visible unknown prices. Include cold and warm samples and a cost-per-verified-answer comparison. | Platform engineering |

Precision is correct selections divided by all selections of that lane. Report recall against all expected examples. Macro F1 averages per-class F1 with equal weights. Report sample counts and confidence intervals beside rates. Small groups with no observations cannot qualify a route for launch. Use manual adjudication for alternate valid analyses and root-cause language.

## When to run each suite

| Trigger | Required work |
|---|---|
| Every pull request | Existing tests and CI evaluation suites, manifest drift check, scenario validation, one hit/miss pair per operation and touched area tests. Run the target adapter once implemented. |
| Prompt, model, skill or policy change | Compare prompt fingerprints and tool schemas, run recorded cases, get fresh responses on affected held-out families, review outcome changes and cost. Preserve old recordings. |
| Nightly or release candidate | Full scripted and fault tests, live fixtures, three-trial fresh-model comparison under an authorized spend cap, mixed traffic, worker restart and streaming disclosure tests. |
| Production incident | Capture a redacted minimal reproduction and expected output. Add a failing case first. Review the fix, rerun the affected families and release only the approved version. |
