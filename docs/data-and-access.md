# Data, definitions and access

[Backend plan](README.md) · [Runtime contracts](runtime.md) · [Skills and tools](skills-and-tools.md) · [Deployment](deploy.md)

This page describes the backend at `e04e53e`. The proposed [data gate](runtime.md#4-scope-every-data-operation) adds a single place to enforce read scope and cost across all five execution paths. Workspace membership already exists. The North-only row constraint in evaluation M03 is a requirement for the new gate.

## Source selection

The [composition root](../backend/app/bootstrap/container.py) registers ten connector families. Each import produces one versioned snapshot. A live PostgreSQL binding retains the table descriptions and the connection required for future reads. Scope a run to one workspace and snapshot. A two-table reconciliation requires both tables to be available under the same authorized binding. Cross-source work needs explicit support and approval.

| Source | Acquisition and consistency | Checks before use |
|---|---|---|
| [Uploaded files](../backend/app/adapters/connectors/file_connector.py) | CSV, TSV, Excel, JSON, NDJSON, Parquet or Arrow IPC export | Check encoding, duplicate column names, ambiguous dates, leading-zero IDs and type warnings. Inspect workbook expansion and limits. |
| [SQLite](../backend/app/adapters/connectors/sqlite_connector.py) and [DuckDB files](../backend/app/adapters/connectors/duckdb_file_connector.py) | Local database exports opened read-only in isolation | Require self-contained exports. Inspect only supported tables. Keep external SQL access and extension loading restricted. |
| [HTTPS file](../backend/app/adapters/connectors/remote_file_connector.py) | One downloaded export, including a signed file URL | Recheck each destination, limit redirects and bytes, avoid forwarding credentials across origins and exclude signed query strings from stored metadata. |
| [PostgreSQL](../backend/app/adapters/connectors/postgres_connector.py) | Read-only repeatable-read import or live access | Use a read-only role and a permitted address and port. Test required columns, certificate policy, schema changes and per-query bounds. |
| [MySQL](../backend/app/adapters/connectors/mysql_connector.py) | Import in a consistent read-only transaction | Check InnoDB, TLS selection, table access and row limits. |
| [Google Sheets](../backend/app/adapters/connectors/sheets_connector.py) | Selected ranges through a service account | Grant viewer access only to the required sheets. Validate mixed-type fields and extraction times. |
| [REST JSON](../backend/app/adapters/connectors/rest_connector.py) | HTTPS GET, optional bearer token and bounded pagination | Check the records path, cursor or link handling, page limits and repeated pages. |
| [Airtable](../backend/app/adapters/connectors/airtable_connector.py) | Selected tables from a base with read scopes | Restrict the token to the required base. Check offsets, throttling and record limits. |
| [BigQuery](../backend/app/adapters/connectors/bigquery_connector.py) | Project and dataset import using a service account | Review dataset access, selected tables and normalized byte limits. |

The last four families use an extraction window. A source can change between calls. Record the extraction time and any consistency limits in evidence. MySQL and BigQuery currently use imports. The current live adapter is PostgreSQL.

## Imports, live reads and credentials

- [Current limits](../backend/app/domain/limits.py) include 40,000,000 bytes for an upload and for a normalized source, 200,000,000 bytes for expanded input and 512 MiB for a published snapshot. Different limits apply at different stages. A small compressed workbook can still exceed the expansion limit.
- Apply the [destination policy](../backend/app/adapters/connectors/destination_policy.py) before connecting. Review `PRIVATE_DATABASE_HOSTS`, `POSTGRES_PORTS` and `MYSQL_PORTS` for the environment. Keep cloud metadata, link-local and unauthorized destinations out of scope. Do not store bearer tokens, uploaded bytes or signed URL parameters as source metadata.
- Live PostgreSQL credentials and stored provider keys require `APP_MASTER_KEY`. Keep credentials separate from model prompts, logs and reports. Follow the [rotation procedure](deploy.md#credential-rotation) when changing keys.
- The PostgreSQL defaults are 30 seconds per live read, 2,000,000 rows, 256 MiB and four connections per source. The live path can push down eligible work and finish the typed calculation locally. A read that exceeds its bounds must fail visibly. Report read times separately when an answer uses multiple transactions.
- For a changed live schema, call [the check endpoint](../backend/app/api/routes/live.py) at `POST /api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/live/check`. Inspect the new version and approve compatible definitions before rebinding work. Leave existing evidence associated with the version it used.

## Approved definitions

1. Inspect the selected tables, row grain, source notes, timezone, units, missing values and possible duplicates. A customer, an order and an order line have different denominators.
2. Use [the semantic endpoints](../backend/app/api/routes/snapshots.py) under `/api/v1/workspaces/{workspace_id}/semantics/{snapshot_id}` to read definitions, patch them and approve a reviewed version using `POST …/approve`. Editing creates an unapproved version. Reimports can carry compatible definitions forward and still require review.
3. Specify the metric ID, display name, table grain, aggregation function, field, built-in filters, unit, currency and optional polarity. Supported aggregate definitions include sums, averages, extrema, row counts and distinct counts. A formula such as net sales must identify precisely which statuses and adjustments qualify.
4. [Metric resolution](../backend/app/application/services/semantic_metrics.py) expands an approved ID into its operation and restrictions before compilation. A table mismatch fails. Two definitions with different built-in filters need separate queries. Quick and Deep can still aggregate a field directly. The [Metric endpoint](runtime.md#explicit-metric-runs) requires an explicit, approved definition.
5. Check evidence for the actual ID, data version, period, filters, grain and result. For a live result record its read time. A queued investigation now loads its original approved version or stops if it is unavailable or no longer approved. See [the version-binding contract](runtime.md#1-admit-once-execute-under-current-rights).

## Workspace access and data release

With `SIGN_IN=required` the API uses an authenticated session, workspace membership and [method-specific role requirements](../backend/app/api/access.py). Verify grants using separate identities. Keep deployments with sign-in disabled on loopback.

| Role | Examples of permitted work | Test boundary |
|---|---|---|
| Viewer | Read workspace resources, ask, clarify, cancel, export and rerun eligible cards | No definition changes, shared notes, dashboard edits or member administration |
| Editor | Viewer actions plus imports, definitions, pins and dashboard changes | No provider, routing or membership administration |
| Owner | Manage workspace settings, routing, provider configuration and members | Require the correct workspace and an explicit grant for any scheduled action |

Record privacy and user authorization solve different problems. The [toolbox](../backend/app/application/services/analytics_tools.py) can withhold result rows from model input and retain them as authorized evidence. This applies to details and sensitive aggregates that look like individual records. [Sealed values](../backend/app/application/services/sealed_values.py) preserve a cell reference for rendering. Verify that calculations and later turns preserve withholding. Multiple queries can still reveal sensitive information. Test combinations of filters, small groups, joins, cached evidence and exports.

A saved [CardSpec](../backend/app/application/services/card_spec.py) can execute a query without a model. Its execution, comparison, trend extra and scheduled refresh each need a current grant. A pinned question that triggers a new AI run incurs model usage. The proposed dashboard controller validates a preview and binds approval to a precise spec revision. Details are in the [dashboard workflow](skills-and-tools.md#dashboard-and-memory-approval-workflow).

## Model configuration

[Provider profiles](../backend/config/providers.yaml) describe registered adapters. [Model profiles](../backend/config/models.yaml) hold capabilities and pricing inputs. [Role routing](../backend/config/routing.yaml) determines which eligible models to try. Selecting a model for a role is independent of the proposed choice of analytical lane.

| Configured provider | Adapter profile | Key setting |
|---|---|---|
| OpenAI | `openai_responses` | `OPENAI_API_KEY` |
| Anthropic | `anthropic_messages` | `ANTHROPIC_API_KEY` |
| Gemini | `gemini_interactions` | `GEMINI_API_KEY` |
| Groq | `groq_chat` | `GROQ_API_KEY` |
| xAI | `xai_responses` | `XAI_API_KEY` |
| Kimi | `kimi_chat` | `MOONSHOT_API_KEY` |
| NVIDIA NIM | `nvidia_nim_chat` | `NVIDIA_NIM_API_KEY` |

Check structured responses, tools, concurrency, context window, output reservation, egress and prices for every eligible fallback. All seven profiles in this revision set `allow_raw_record_egress` to false. Pricing inputs need validation before a paid test. No live model was evaluated in the [reported baseline](evals.md).

## Dependency review record

The [security workflow](../.github/workflows/security.yml) at this revision runs dependency audits and creates software bills of materials. The following exceptions were recorded in the prior operations guide. They remain review items. No advisory status or fixed release was rechecked for this documentation update.

| Ignored IDs | Recorded dependency and reason | Review |
|---|---|---|
| PYSEC-2026-4403, PYSEC-2026-4404, PYSEC-2026-4405, PYSEC-2026-4406 | Transitive `orjson` 3.13.0 dependency. The recorded assessment excluded the LangGraph store and tracing paths. Keep `LANGSMITH_TRACING` and `LANGCHAIN_TRACING_V2` unset under that assessment. | 15 January 2027 or earlier if a fix is available or usage changes |
| GHSA-rr9w-vmjp-9cg9 | `pillow` 13.0.0 through PDF export. The recorded assessment found no TIFF or `ImageMath` path in the application. | 15 January 2027 or earlier if a fix is available or usage changes |

Review these exceptions against the actual locked revisions and call paths. Remove an exception with the dependency update and rerun the affected checks.
