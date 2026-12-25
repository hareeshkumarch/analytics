# Runtime contracts and failure handling

[Implementation plan](README.md) · [Skills and tools](skills-and-tools.md) · [Evaluation](evals.md) · [Latency](performance.md)

The first section describes the implemented checks for Quick, Deep and explicit Metric runs. The later sections describe the proposed five-lane harness and its event names.

## 1. Admit once, execute under current rights

The HTTP API and Celery worker both use [shared run preparation](../backend/app/application/services/run_preparation.py). The persisted run is the unit of work. The target behavior for each entry point is below.

| Entry | Admission and binding | Execution |
|---|---|---|
| Chat or API | Authenticate when required, resolve membership, enforce origin and payload limits, validate action, match idempotency key, reserve quota, then bind dataset and definitions. | Persist the request and transactional outbox task. An authenticated inline request uses the same dispatcher. |
| Upload or connector | Check role, destination, byte, expanded size, row, workbook and time limits. Treat cells, schema text and notes as data. | Stage and import with existing connectors. If analysis was requested, enqueue after the relevant definitions are approved. Keep the import result when analysis fails. |
| Follow-up, card reference or assumption flip | Resolve parent run and evidence within the workspace. Check access again. Require explicit rebinding for a new dataset or definition. | Carry only compatible, permitted evidence. Preserve late messages, clarification revision and assumption changes. |
| Schedule or new data | Bind a stored actor or scoped service grant and its purpose. Check current rights at claim and execution, including after role revocation. | Re-run an approved CardSpec through the gate with no model. A refresh that needs a new AI run requires explicit authorization and ordinary model quota. |
| Help or refusal | Screen the request without loading a dataset card. | Produce a short guarded response with no analytical reads. Role or quota failures return safe API errors before classification. |

**Current admission and execution.** [Run creation](../backend/app/api/routes/runs.py) scopes signed-in retries by workspace, actor, operation and key. The same payload returns the original run. A different payload under the same key conflicts. Local requests without sign-in retain their existing workspace keys. Signed-in requests issued before this change used workspace keys, so retrying one of those requests after deployment can create another run.

The [API runner](../backend/app/api/run_service.py) and [worker](../backend/app/jobs/runner.py) use [the same access check](../backend/app/application/services/run_access.py). Signed-in questions and manual pin refreshes that create investigations store the user ID in private run state. At start and resume, a removed member's run fails before loading data. A viewer at either admission or execution gets read-only tools. Old runs without an actor keep their saved permissions.

[RunDatasets](../backend/app/application/services/run_datasets.py) loads the saved workspace, snapshot and definition version from persistence before fetching notes. Newer definitions do not change queued work. A missing snapshot, missing files or lost approval stops execution. A same-snapshot follow-up inherits its parent's version unless the request specifies a different approved version. For compatibility a new request may supply the draft ID immediately after approval when the next version is an identical approved copy. Execution always uses the approved ID.

**Capacity.** The run creation transaction serializes the queue and daily run-count checks with idempotency and insertion. It uses an advisory transaction lock on PostgreSQL and an immediate write transaction on SQLite. Spending checks still read a snapshot of the budget ledger. Clarification resumes and automatic refreshes have separate entry points.

### Explicit Metric runs

Set `METRIC_RUNS_ENABLED=1` on both the API and worker and restart them. The default is off. `METRIC_TIMEOUT_SECONDS` controls the query timeout and elapsed computation check, with a default of three seconds. It excludes queueing, API processing and delivery. The live connector has its own connection and read timeouts.

Send `POST /api/v1/workspaces/{workspace_id}/metric-runs` with the selected snapshot and an approved metric. Omit the version to resolve it at admission. Omit the period to use all permitted rows. Both calendar dates are inclusive.

```json
{
  "snapshot_id": "snap_example",
  "semantic_version_id": "v1",
  "metric_id": "total_amount",
  "period": {"date_field": "day", "start": "2026-02-01", "end": "2026-02-28"}
}
```

The response uses the existing 202 run contract. Follow `status_url` or `events_url`. The answer has `route="metric"` and a figure linking to `{status_url}/evidence/{evidence_id}`. The legacy mode field remains `quick` for compatibility. An optional `execute_inline` runs the same computation during the request. Metric bypasses model routing, tools, notes and conversation history.

The [planner](../backend/app/application/services/metric_plan.py) combines the approved definition, optional dates and server-supplied predicates. The default policy grants the workspace's ordinary data access. A deployment can inject `AppContainer.metric_scope` in both processes to restrict this calculation. The imported result cache includes the actor, source, snapshot, definition and effective query. [Verification](../backend/app/application/services/metric_run.py) checks the query and result hashes, version, single finite value and cited cell. The publication transaction rechecks membership, approval and run ownership before storing the answer, evidence and final events together.

Saved Metric answers are private to the initiating account and rechecked on history, evidence and event reads. With sign-in off, local requests share an anonymous identity. Follow-ups, answer references, exports, pins and dashboard conversion cannot reuse these answers yet. Other features, including Quick, Deep and dataset previews, still use workspace permissions. The Metric policy alone cannot provide workspace-wide row security.

**Remaining work.** Reserve spending atomically, add service grants for scheduled and automatic refreshes and apply the same read and release checks to other paths. The repository's approval flag can stop a run, but the API has no explicit revocation action yet.

## 2. Keep the orchestration interfaces small

| Proposed type | Required fields and invariants |
|---|---|
| `RunRequest` | Server-generated run and workspace IDs, authenticated actor or service grant, channel, requested mode, typed action or question, language, timezone, source and version bindings, parent references, received time, expiration, request fingerprint. Never persist raw session credentials. |
| `RouteDecision` | Kind, initial lane if any, signed-off policy version, reason code, resolver tier, intent parameters, unresolved fields, requested skill and budget profile. Reject unknown fields or disallowed references. |
| `RunContext` | Permitted schemas, approved metrics and filters, business date, scoped source documentation, relevant prior turns, approved notes, on-screen evidence, version identifiers and omissions. Keep model-visible content separate from private evidence. |
| `DataRequest` | Actor scope, dataset binding, typed QueryIR or typed metadata action, purpose, row and byte bounds, deadline, cache policy and idempotent operation ID. |
| `EvidenceBundle` | Evidence IDs, source, snapshot or live read times, definition ID, approved metric IDs, query fingerprint, parameterized SQL, result hash, rows or private reference, units, truncation, privacy classification, derivation steps and lineage. |
| `LaneResult` | Findings, typed claims with evidence references, assumptions, open points, proposed changes, budget usage and checkpoint. A claim is an assertion to verify. The lane has no right to publish it. |
| `VerificationDecision` | `pass`, `repair`, `escalate`, `ask` or `stop`, reason codes, affected claims, remediation work, next permitted lane, safe explanation and remaining budget. |
| `AnswerPlan` | Text spans and ordered references to verified cells, derived values, date literals or allowed metadata. Charts and tables reference the same evidence. A deterministic renderer produces the public representation. |
| `PublicResult` | Rendered content, permitted evidence links, source freshness, definitions, assumptions, limitations, approval record, outcome and scope. The public store accepts only guarded results. |

**Example of a single query.** The authenticated server supplies scope and approved bindings. The model can propose only the typed intent and query fields. A result uses the actual evidence ID allocated by the evidence service.

```json
{
  "kind": "lane",
  "lane": "query",
  "tier": "small",
  "reason": "one_grouped_aggregate",
  "query": {
    "operation": "aggregate",
    "table_id": "ledger",
    "purpose": "Total amount per region",
    "metrics": [{"metric_id": "total_amount", "alias": "revenue"}],
    "group_by": ["region"]
  }
}
```

The fixture defines `total_amount` as an approved sum of `ledger.amount` in INR. The toy ledger in the probe is unfiltered. The production resolver uses the real approved ID and applies its built-in filters via [semantic_metrics.py](../backend/app/application/services/semantic_metrics.py). Do not infer a definition from a column name.

## 3. Resolve before loading expensive context

1. Check typed input, selected references, explicit mode and eligibility. Dispatch a validated metric selection, approved card refresh, dashboard action, help action or clarification resume using code. Do not infer intent using phrase lists or regular expressions.
2. Send only the question, relevant turn, available catalog IDs and allowed actions to a small structured model when meaning is unresolved. Where possible, return the one QueryIR in the same response. Validate every field, grain, time range, filter and operation against the catalog.
3. Invoke a stronger structured model once when viable candidates still conflict or validation cannot resolve the decision. A provider error consumes an attempt. Keep the existing [provider routing](../backend/app/application/services/routing_service.py) for eligibility, retries, circuit breakers and cost.
4. If business meaning is still ambiguous, ask one concrete question with grounded choices. If a required concept is absent, explain the gap. Do not guess, fill a missing period from wall-clock time or repeatedly ask the same question.
5. Record initial and final routes separately. Preserve the policy, model and prompt versions plus reason codes. Store no hidden model reasoning. A user can keep Quick or Deep explicitly. Auto starts opt-in. Treat legacy `direct_query` as Analyst for history.

A Metric execution is deterministic. For the strict zero-attempt profile a typed request or a saved approved selection must be sufficient. A free-text question resolved by a model into one aggregate is accounted as Query, even if the same deterministic metric compiler performs the work. This keeps model spend and latency observable.

## 4. Scope every data operation

Create an application-level gate around [the query port](../backend/app/application/ports/query.py). Construct it per run or authorized preview and inject it at the two composition roots. Keep the existing SQLGlot compiler, read-only DuckDB execution, live PostgreSQL safeguards and record withholding.

| Order | Code-enforced action |
|---|---|
| 1 | Recheck workspace, actor, action, source, permitted tables, requested columns and joins, policy revision and definition approval. Apply row constraints before aggregation. Deny an unsupported policy instead of broadening the read. |
| 2 | Parse and resolve typed operations. Validate grain, join multiplicity, additive properties, filters, dates and requested scope. Estimate scan, timeout, egress and result bounds. Reject impossible work before connecting. |
| 3 | Reserve one logical query and an execution allowance. Key caches by workspace, source and data version, semantic ID, rights fingerprint, timezone, canonical approved IR, bounds, masking and compiler/executor versions. Authorize before lookup. |
| 4 | On a permitted hit, record provenance and cache status. On miss, debit each underlying read, including privacy counts, mix checks, retries, live fallback reads and card comparisons. Pass remaining time through source acquisition, SQL and result shaping. |
| 5 | Apply record withholding and egress policy before building model context. Store full evidence behind authorization and a minimal representation for the model. Log safe counts and durations, settle actual usage and release unused reservations on every exit. |
| 6 | Reauthorize on evidence fetch, cache replay, conversation reuse, dashboard view, export and download. Invalidate scoped caches on deletion, revocation or policy changes. |

A logical query is one accepted analytical QueryIR, including a cache hit. A physical read is a source execution or metadata scan. One `explain_change` call may run two queries for each of six dimensions. Reserve the fan-out before dispatch and downscope or escalate if the remaining allowance cannot support it. Query accepts one logical IR and excludes exploratory and multi-query tools. Privacy checks are mandatory even when they consume the last allowance.

Keep imported results immutable. Live read timestamps belong to each statement. Do not silently represent multiple independent transactions as one snapshot. Default live answer caching to disabled until freshness rules, expiry and permission partitioning are verified. Cache safe metadata separately.

## 5. Run a bounded state machine

```text
admitted → resolving → executing → verifying → composing → guarding → released
               ↓            ↑           │                       │
           ask or reply     └─ repair or escalate              stop
                                        ↓
                                  ask or stop
```

Use the existing run statuses for queueing, running, awaiting input and terminal states. Stage names are finer-grained events. A paused run preserves the question, resolution, evidence IDs and spend. Pause only the active clock while waiting for a person. Apply a separate retention limit. Stale clarification revisions conflict. A scheduled task that needs input pauses for its owner without an automatic retry loop.

| Decision | Required behavior |
|---|---|
| Pass | Confirm coverage, source and version, joins, sign, units, denominators, grouping, sample size, time completeness and cited cell references. A deterministic result can use code checks alone. Deep requires an independent recorded reviewer query. |
| Repair | Return only identified gaps to the writer or current lane. Permit one constrained correction by default. A rejected Query plan may be fixed before execution. A second accepted IR requires escalation. |
| Escalate | Allow explicit, budgeted forward moves such as Query → Analyst → Deep. Carry valid evidence, elapsed time and all spend forward. Cap transitions at two. Respect the requested mode, workspace policy and cost ceiling. |
| Ask | Persist one focused clarification. After the reply, validate bindings again and resume or explain why the request remains unresolved. |
| Stop | On revocation, guard failure, exhausted quota or unresolved contradiction, withhold the affected artifact. Return a safe reason and next available action. Never mark it verified. |

The verifier can ask a model to assess meaning or missing context. Code decides whether the constraints are satisfied. Abort on failed mandatory checks. A partial response is allowed only when every released claim independently passed, omitted scope is explicit and no contradictory conclusion remains. A failed draft stays private.

## 6. Render once and release safely

- Use the existing [calculation evidence](../backend/app/application/services/tool_evidence.py), [number formatting](../backend/app/application/services/verification.py), [sealed values](../backend/app/application/services/sealed_values.py) and [answer checks](../backend/app/application/services/answer_check.py). Introduce typed slots for units, scaling, rounding, percentages, absolute percentage-point changes, dates, periods, ranks and approved constants. A derived slot records operands, formula and source references. Reject invalid cells and divide-by-zero results.
- The composer selects supported statements and references. Code inserts all numerical content and validates dates and labels. A missing source causes repair or stop. For Metric and simple Query results use a deterministic template. Never give the composer dataset tools.
- Check the rendered payload for unsupported comparisons or causal claims, private fields, unauthorized links, unsafe markup, copied instructions and sensitivity in chart labels, table rows and follow-up suggestions. Escape model and source text. Apply the same rules to dashboard previews and exports.
- Expose only allowlisted progress metadata while work runs. Today `answer.delta` and `tool.result` can carry content early. Buffer drafts and card proposals privately. After validation, atomically save the eligible public result and ordered delivery event. Stream only released text. A reset cannot retract a disclosure. Reconnect by sequence and return the identical guarded result.
- For an authorized evidence view, show source, extraction time or live read time, timezone, SQL with sensitive parameter values masked, approved definition and version, filters, row counts, truncation, cache state and review details. A calculated result exposes its parent evidence graph.

## 7. Persist and expose changes incrementally

| Surface | Proposed change and compatibility |
|---|---|
| [Run schemas](../backend/app/api/schemas.py), [responses](../backend/app/api/responses.py) | Keep the existing modes, defaults and responses stable. Expose typed metric actions, dashboard approvals and opt-in automatic routing through a separately versioned API surface. Reject conflicting typed fields. |
| [Run repository](../backend/app/adapters/persistence/repositories/runs.py) | Add nullable actor, channel, initial and final lane, policy version, deadline and execution schema version. Use the existing orchestration JSON for small checkpoint metadata. Keep prompts, rows and sensitive drafts out of public event JSON. |
| [Persistence models](../backend/app/adapters/persistence/orm_models.py) | Add versioned review, proposed change and approval records, an immutable decision history, and operation receipts keyed by workspace, run, generation and operation. Use migrations after the current Alembic head. Index workspace, lane, creation time and pending-review lookups. |
| [Outbox](../backend/app/jobs/outbox.py) and [worker](../backend/app/jobs/runner.py) | Persist dispatch class and checkpoint. Claim jobs with existing leases and fencing. A retry reuses a stable logical operation key across generations. Fencing rejects stale finishers. Never spend or publish twice. |
| [Events](../backend/app/domain/events.py) and [answer streaming](../backend/app/application/services/answer_stream.py) | Use `lane.selected`, `stage.changed`, `verification.decided`, `approval.required` and `result.released` internally. Keep the existing public stream vocabulary, event IDs and replay semantics. Emit compatible answer chunks only after the output guard passes. |
| [Run routes](../backend/app/api/routes/runs.py), [cards](../backend/app/api/card_service.py), [exports](../backend/app/api/routes/exports.py) | Resolve approved projections server-side. Never accept client-supplied summary text as a verified export. Preserve replay and drill-down permissions. |

Deploy additive migrations before new writers. Compare FastAPI's in-memory OpenAPI document for existing endpoints against the prior contract in backend tests. Leave generated clients untouched. Test mixed-version API and worker cohorts, reads of legacy answers, idempotent redelivery after timeout, and rollback with pending approvals. Retain existing data deletion and retention rules for new evidence, private drafts and reviews.
