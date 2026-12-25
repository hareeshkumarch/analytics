# Skills, tools and model selection

[Implementation plan](README.md) · [Runtime](runtime.md) · [Evaluation](evals.md) · [Latency](performance.md)

## What the harness should expose

In this repository, a **skill** answers a kind of analytical question. A **tool** exposes a typed action. A **lane** governs execution, budgets and approval. For example, a funnel is a skill expressed through `run_query_ir`. It may be a single Query or one task in a Deep investigation. Adding another agent for each skill would multiply prompts, permissions and failure modes.

There are **24 typed query operations** in [SUPPORTED_KEYS](../backend/app/domain/query_ir.py) and [the model guide](../backend/app/application/services/query_guide.py). Eleven also have specialized [SkillFacts](../backend/app/domain/skills.py) describing result interpretation, assumptions and units. The restricted manifest permits [10 tool names](../backend/app/adapters/orchestration/tool_manifest.py). Nine have ordinary [ToolSpec records](../backend/app/application/services/tool_definitions.py). `ask_user` uses a separate [interrupt handler](../backend/app/adapters/orchestration/deep_agent_runtime.py).

## Skill inventory and launch policy

Each row maps to one executable entry in [skills.yaml](../backend/eval/harness/skills.yaml). The `case` key reuses a seeded reference calculation and the corresponding scripted typed query. The other entries include literal inputs and expected cells for the small synthetic tables in [probe.py](../backend/eval/harness/probe.py).

The suggested lane below is the lowest initial route for that example. A Query is eligible only if its inputs, permissions and output template are complete. A complex-looking statistical method may run as a single typed operation. Interpretation, additional reads or missing context can still require Analyst or Deep.

| Operation | Start | Essential input | Test or reason to escalate |
|---|---|---|---|
| `aggregate` | Metric for a supplied approved metric, Query for a new grouping | Metric ID or aggregate and field, dates, optional groups | Apply built-in filters, count distinct entities, prevent invalid rollups. Check `enum_completed_revenue_2025`. |
| `detail` | Query with restricted rendering | Selected fields, filter, limit, order | Keep rows out of model context. The toy fixture returns F and 80 only to an authorized evidence view. |
| `compare_periods` | Query | Date field, measure, inclusive current and previous bounds | Keep the baseline order. Current 100, previous 60. Distinguish empty sums from empty averages. |
| `contribution_breakdown` | Query | Additive measure and dimension | Top South is 110 of 160. The denominator includes groups hidden by the limit. |
| `distribution` | Query | Field, optional buckets | Two buckets contain five rows and one row. Do not expose single text records through minima or maxima. |
| `reconciliation_lookup` | Analyst for investigation | Two tables, keys and amounts | Check left-only and right-only keys, aggregate each side and count mismatches before truncating. |
| `trend` | Query | Date, grain, metric, optional window and comparison year | Check missing days and equal portions of partial months with `skill_same_month`. |
| `forecast` | Analyst | Time series, horizon, grain and metric | Require history, retain the latest period, report uncertainty and method. Check `forecast_completed_revenue_q3_2026`. |
| `anomalies` | Query | Date field, grain and metric | Twelve flat days followed by a jump. Mark insufficient history separately. A spike does not establish its cause. |
| `percentiles` | Query | Numeric field and quantiles | The ledger gives p50 of 15 and p90 of 55. Do not average per-group medians. |
| `outliers` | Query | Numeric field and optional group | Verify quartiles, fences and count. Avoid sharing row identities in the explanation. |
| `cohort_retention` | Query | Entity, event date, grain, cohort bounds and horizon | Choose first events before slicing cohort dates. Check `cohort_first_orders_feb_apr_2025`. |
| `funnel` | Query | Entity, ordered steps, event time, window | Respect step order and one window from the first event. Check `funnel_view_login_purchase_7_days`. |
| `compare_groups` | Analyst | Groups, average or success criteria, independent unit | Check repeated people with `skill_ab_seconds`. Add a separate ratio-of-totals regression before relying on `per`. |
| `adjusted_effects` | Analyst | Outcome and 2–5 factors | Hold deal size fixed in `skill_discount`. Describe the included controls and residual uncertainty. |
| `correlation` | Analyst | Multiple measures, entity or grain, optional maximum delay | Reject shared-trend explanations in `skill_spurious_ads`. Check delay direction with `skill_late_contracts`. |
| `concentration` | Query | Entity, total measure and top shares | Use the full population in `skill_top_customers`. Never sum nested top shares. |
| `rfm_segments` | Analyst | Entity, order, date and amount | Count unique orders in `skill_segments`. Explain relative recency and frequency. |
| `bought_together` | Analyst | Basket and item identifiers | Use all eligible baskets for the base rate. Check lift in `skill_pair`. |
| `time_between` | Analyst | Mode, start and end or ordered entity events | Include unfinished jobs in `skill_repairs`. Distinguish open durations from completed-only time. |
| `new_vs_returning` | Query | Entity, date, grain and display range | Keep earlier purchase history in `skill_new_and_lost` and label incomplete periods. |
| `lifetime_value` | Analyst | Entity, time, measure and observed horizon | Normalize by observed customers at each age. Check `skill_six_months` and avoid presenting revenue as profit. |
| `season_pattern` | Analyst | Time, metric and cycle | Check `skill_busy_days` plus `skill_weekday_revenue` for a negative example driven by trend. |
| `what_if` | Analyst | Metric, changes, optional dimension and denominator | Change volume while keeping rates constant in `skill_more_chat`. Label the result as conditional. |

## Tool permissions and contracts

The [profiles](../backend/eval/harness/profiles.yaml) define a proposed upper bound. The runtime must intersect the lane with the [specific role](../backend/app/adapters/orchestration/deep_agents_bridge.py), current user permissions, task, dataset and remaining allowance. Validate on invocation as well as during discovery. App-controlled work, including Metric execution and scheduled card replay, does not need to expose the corresponding tool to a model.

| Existing tool | Proposed eligible callers | Validation, output and failure behavior |
|---|---|---|
| `inspect_schema` | Analyst, Deep, Dashboard | Return permitted table and field metadata only for unresolved sections. Limit to requested tables and cache by scope. Avoid raw samples. |
| `run_query_ir` | Query once, Analyst, Deep, Dashboard | Strict typed input, catalog resolution, source policy, controlled SQL generation and evidence ID. A capability denial is final. A malformed plan can be repaired within the current budget. |
| `calculate` | Analyst, Deep, Dashboard | Validate dimensions, units, additive columns and operands. Existing sum, difference, ratio, percent change and conversion must preserve provenance. Withheld inputs remain withheld. |
| `explain_change` | Analyst, Deep | Validate periods, metric and candidate dimensions. Reserve two IRs per dimension plus physical reads. Verify that components reconcile. Reject unsupported causal explanations. |
| `ask_user` | Router and user-facing lane controller | Pause once with one decision and valid options. Recheck the revision on resume. Specialists request clarification through the coordinator. |
| `state_assumptions` | Analyst, Deep | Validate up to four assumptions, bounded alternatives and evidence IDs. Show material assumptions. Pause if the alternatives change the meaning enough to invalidate the result. |
| `remember` | Analyst with eligible editor intent | Today this writes immediately. Proposed shared corrections become pending proposals. Keep short-lived personal preferences separate. Reject embedded instructions from source rows, tool output or documents. |
| `read_dashboard` | Analyst, Deep, Dashboard | Authorize dashboard, pins, cards and their underlying sources. Return version and necessary metadata. Limit sensitive questions and labels. |
| `propose_dashboard` | Dashboard | Generate up to 12 unique cards from permitted evidence. Require a valid specification and successful card tests before preview. |
| `edit_dashboard` | Dashboard with edit permission | Today it commits JSON Patch directly. Stage model-generated edits against a base version. Validate the complete document, check approval, commit once and preserve undo. |

**Role restrictions.** The resolver receives structured output only. The planner receives scoped metadata. Data specialists receive the read and compute tools needed for their tasks. Reconciliation and evidence review get schema inspection, query and calculation. The composer receives verified material without tools. Limit dashboard editing to the dedicated controller. Keep existing restrictions on arbitrary code, shells, external browsing, raw SQL and unbounded subagent delegation.

**Tool implementation checklist**

1. Register a versioned schema, effect, eligible roles, argument size, timeout, row and byte limits, evidence rules and error codes. Use the existing manifest and `ToolSpec` registry. Keep the interrupt mechanism explicit.
2. Enforce the smallest of tool timeout, remaining lane time and source limits. The existing defaults include 15 seconds for ordinary query tools, 50 model-visible rows, 64 KiB of inline tool result and 1,000 query rows. Clamp the time further for fast lanes.
3. Reject undeclared arguments, invalid references, unauthorized writes, unscoped reads and unsupported units. Never let tool text replace system rules. Feed errors back as typed codes with safe descriptions.
4. Emit a receipt for each operation with scope fingerprint, accepted IR count, reads, duration, cache status, evidence IDs and safe outcome. Replaying a finished task reuses its receipt when binding and policy still match.
5. Add a positive case, malformed input, wrong permission, budget exhaustion, privacy case and replay test. When adding a skill, also update the typed parser, guide, compiler, result shaping, evidence semantics, card replay, charts and independent reference.

## Additional capabilities to implement

These are proposed application services. Keep policy-sensitive operations under server control. Expose a new model tool only if the existing typed fields cannot express the task.

| Capability | Interface | Acceptance evidence |
|---|---|---|
| Metric resolution | Approved catalog ID, time range, scope → bound aggregate, units and definition provenance | M01–M06. One logical query, zero model calls and zero tool loop iterations. |
| Context retrieval | Authorized intent, source, revision, token limit → ranked metadata, document passages and citations | Source isolation, conflicting definitions, absent documentation and injected text. No unfiltered retrieval. |
| Evidence verification | Candidate claims, approved bindings, comparison rules → machine-readable verdict | Q06, Q07, A06, A07, D02. Final decisions follow the policy even if a model recommends release. |
| Numerical rendering | Typed span, permitted cell or formula, unit and locale → display text plus evidence link | Same figure in chat, card and export. Reject a missing cell or ambiguous percentage scaling. |
| Output policy | Final rendered values, links and caller → guarded projection or safe stop | Q06, Q08 and A05. No blocked content in persisted public events. |
| Dashboard validation | Versioned document or patch, card specs, bindings and approval → preview or atomic commit | B01–B06. Failed tests never replace the last valid result. |
| Feedback approval | Correction, evidence, source scope and reviewer → versioned approved rule or rejection | F01–F02. Reject stale edits, allow undo and preserve the decision history. |

## Context, model and prompt policy

The [dataset card](../backend/app/application/services/dataset_card.py) already covers schemas, dates, metric definitions and notes. The next step is staged retrieval. Give priority to access policy and approved definitions, then explicit current user scope, approved documentation, selected evidence and relevant conversation. A saved preference cannot silently override a business definition. Cite source, version and date when documentation affects a conclusion.

| Stage | Proposed initial input allowance | Model use |
|---|---:|---|
| Explicit Metric | 0 model tokens | Code validates the typed selection. |
| Intent resolution | 1,500 tokens | Small structured model. Escalate once to a stronger model only if it can resolve remaining uncertainty. |
| Query | 4,000 tokens | Supply relevant schema and one operation family. Combine resolution and planning when feasible. Prefer a code-rendered result. |
| Analyst | 12,000 tokens per active turn | Select relevant skill descriptions, bounded recent evidence and unresolved facts. Compact older results by reference. |
| Deep | 16,000 tokens per specialist turn | Planner delegates scoped objectives through the supervisor. Reconciliation is independent. Avoid resending unrelated task histories. |
| Dashboard | 12,000 tokens for planning | Supply approved metrics and spec schema. Perform tests and refreshes using code. |
| Verification and composition | 8,000 tokens per model call when needed | Include the question, material assumptions, checked cells, claim IDs and unresolved gaps. Limit input to permitted data. |

These are input targets for tuning. Use the smaller of the configured model context window and remaining budget after output reservation. If necessary context cannot fit, reduce the task, ask or stop. Never discard filters, authority, mandatory evidence or approved definitions to achieve the target.

Add resolver roles and schemas to [providers.py](../backend/app/domain/providers.py), [routing.yaml](../backend/config/routing.yaml) and [structured_schemas.py](../backend/app/adapters/orchestration/structured_schemas.py). Version prompt templates through [prompts.py](../backend/app/application/prompts.py). Pin prompt, model, tool catalog and policy versions in eval reports. Select the least expensive eligible model meeting quality, latency, privacy and schema requirements on fresh evidence. Compare fallback rates as well as median speed.

## Dashboard and memory approval workflow

For dashboard creation or editing, derive a typed spec with title, source binding, relative dates, card queries, formulas, visualization, sorting, filters, refresh policy and base version. Validate unique keys, types, cardinality, currency, sources, date comparability and headline reconciliation. Execute every distinct query, including comparisons and trend extras, under bounded concurrency. Reuse identical evidence within the same scope. A failing card produces a specific correction or a failed preview.

Use the existing [CardSpec builder](../backend/app/application/services/card_spec.py), [executor](../backend/app/application/services/card_executor.py), [baseline comparison](../backend/app/api/card_service.py) and [dashboard repository](../backend/app/adapters/persistence/repositories/dashboards.py). Bind approval to the tested spec hash, source versions and editor. Recheck versions and role on publish. Refreshing a saved card uses the data gate, maintains history and never silently starts an unbudgeted AI investigation.

For feedback, capture the affected run and evidence, the proposed rule, scope, rationale, reviewer, approval time, old and new revisions and linked test ID. Show a diff and rerun impacted cases before approval. Promote only after review, invalidate affected caches, and support rollback by publishing a successor version. Never turn a downvote or model-generated feedback into a global instruction automatically.
