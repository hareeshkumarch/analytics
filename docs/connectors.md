# Data Connectors

## Backend families

| Family | Authentication and setup | Consistency | Safeguards and limits |
| --- | --- | --- | --- |
| uploaded_file | No credentials; CSV, TSV, XLSX, JSON, NDJSON, Parquet, Arrow IPC / Feather v2 | static_export | 40 MB upload and Arrow IPC caps; leading-zero IDs preserved; nested JSON array mapping required; JSON is UTF-8 (a BOM is fine), keeps number and true/false fields typed, reads text fields like CSV, and keeps fields with mixed types or integers beyond 64 bits as text with a column note; nested Arrow columns rejected |
| uploaded_sqlite | No credentials; upload a standalone SQLite file | static_export | WAL/journal sidecar rejection; read-only immutable quarantine; SQLite authorizer; ordinary tables only |
| uploaded_duckdb | No credentials; upload a DuckDB database file (saved by DuckDB 0.10 or newer) | static_export | Read-only quarantine copy; opened with external access, extension install/autoload and config changes disabled; base tables only (views ignored); list/struct/map/enum/UUID/interval/blob columns imported as text |
| remote_file | HTTPS link; optional bearer token | static_export | HTTPS only; private, loopback and metadata addresses blocked; connections pinned to the validated IP; up to 5 redirects, each re-validated; the token is never sent after a redirect to another origin; 40 MB streaming cap; only the host is stored, never the URL query (pre-signed signatures) |
| postgresql | Database username/password; use a read-only DB role | repeatable_read | Destination host/port policy (port 5432 unless `POSTGRES_PORTS` lists others); connections pinned to the validated addresses; one read-only repeatable-read transaction; quoted catalog identifiers; each table read with `LIMIT` one row over the row cap; 30-second `statement_timeout` |
| mysql | Database username/password; use a read-only DB role; `tls_mode` disable / require / verify-full | repeatable_read | Port 3306 unless `MYSQL_PORTS` lists others; connections pinned to the validated addresses; InnoDB verification; consistent read-only transaction; each table read with `LIMIT` one row over the row cap |
| google_sheets | Service account JSON; share the sheet with its email as Viewer | best_effort_window | spreadsheets.readonly; quota backoff; formatted values are not requested |
| rest_json | Optional bearer token; documented safe HTTPS GET endpoint | best_effort_window | Redirects and private/link-local IPs blocked; pagination by cursor, next link, Link header or last record id; loop detection; 50-page and 100-attempt caps; 10 MB per response, counted after decompression while it streams; the whole import stops after 5 minutes; `$` as records path means the response is the array |
| airtable | Personal access token (PAT) with data.records:read and schema.bases:read, restricted to one base | best_effort_window | Read scopes only; fixed Airtable API host; offset-loop detection; up to 50 pages / 5,000 records per selected table; waits 30 s (or a longer `Retry-After`, up to 60 s) after HTTP 429 |
| bigquery | Service account JSON, Google Cloud project ID, and one dataset ID | best_effort_window | BigQuery read-only OAuth scope; Data Viewer on the selected dataset; 1,000 tables and 1,000,000 rows maximum, within the 40 MB normalized-source cap |

## Catalog in the UI

The Data page shows 24 connection types. Several are presets of one backend family; the card says "via …" so it is clear they share a connector. They are defined in `frontend/src/lib/connectors.ts`.

| Category | Catalog entries | Backend family |
| --- | --- | --- |
| Files | Upload a file (CSV, TSV, Excel, JSON, NDJSON, Parquet, Arrow/Feather, SQLite, DuckDB) | uploaded_file / uploaded_sqlite / uploaded_duckdb |
| Cloud storage & links | File from a link, Amazon S3 (pre-signed URL), Google Cloud Storage (signed URL), Azure Blob Storage (SAS URL) | remote_file |
| Databases | PostgreSQL, Supabase, Neon, Amazon RDS / Aurora PostgreSQL, Google Cloud SQL (PostgreSQL), Azure Database for PostgreSQL | postgresql |
| Databases | MySQL, MariaDB, Amazon RDS / Aurora MySQL, Azure Database for MySQL | mysql |
| Warehouses | Google BigQuery | bigquery |
| Business apps | Google Sheets (shared link) | remote_file (CSV export link) |
| Business apps | Google Sheets (service account), Airtable | google_sheets, airtable |
| Business apps | HubSpot CRM (cursor), Stripe (last record id), Intercom (cursor) | rest_json |
| APIs | GitHub (Link header), REST JSON API | rest_json |

Overlaps by design: Google Sheets appears twice (a public "shared link" import of one tab without any key, and the service-account import of every tab of a private sheet). Supabase, Neon and the managed Postgres/MySQL entries only pre-fill host hints, defaults and TLS mode.

Not offered on purpose: connections that need a port other than 5432/3306 (Supabase transaction pooler 6543, Redshift 5439, TiDB 4000, CockroachDB 26257), APIs that need POST queries (Notion, GraphQL APIs), and APIs that need a non-bearer auth header (Shopify). An operator can allow more database ports with `POSTGRES_PORTS` and `MYSQL_PORTS`; the rest needs changes to the REST connector.

Credentials are submitted for connection checks and extraction and are not written into the source configuration or snapshot manifest. A live PostgreSQL dataset is the one exception to not keeping them: its connection details and login are stored encrypted with `APP_MASTER_KEY`, never returned by the API, and removed when the last live version of that source is deleted. Uploaded file bytes and URL query strings are removed before the source configuration is stored (migration 0002 also cleans existing rows). The connectors only perform read operations.

Setup references: [Airtable personal access tokens](https://support.airtable.com/articles/9934989703-creating-personal-access-tokens), [Airtable Web API](https://support.airtable.com/articles/6292134965-getting-started-with-airtable-s-web-api), and [BigQuery IAM roles](https://docs.cloud.google.com/bigquery/docs/control-access-to-resources-iam).

## Import and analysis flow

1. Pick a connection type from the catalog (search and category filters).
2. Enter its details. Database and API connectors test the connection first; files and links go straight to reading their tables.
3. Select tables to import.
4. Import them into one immutable snapshot. Credentials are cleared from the page afterwards.
5. Review the proposed metric definitions and approve them. Ask only accepts approved snapshots (the API returns 409 for an unapproved one).

PostgreSQL, MySQL and SQLite columns are typed from their values: UUIDs, network addresses and JSON objects are stored as text, NaN or infinite decimals and MySQL `0000-00-00` dates are left empty, and a column whose values can't share one type (an INTEGER column holding `N/A`) is kept as text. Each case adds a note to the column. BigQuery JSON fields are stored as JSON text.

Excel, Google Sheets and REST keep the numbers and true/false values the source already typed: a column of only numbers becomes whole numbers or exact decimals (a double only when a value needs more than 18 decimal places), and a column of only true/false becomes a boolean. Columns that hold text go through the same rules as CSV. In a CSV that separates fields with semicolons, values like `1,500` could use a decimal comma, so the column is kept as text with a note unless a value such as `1,500,000` or `1,500.25` shows the comma groups thousands.

Every source's column names are cleaned the same way before the model sees them: control and invisible characters are removed, whitespace runs become one space, names are cut to 128 characters, a blank name becomes `column_N`, and names that repeat, ignoring case (DuckDB resolves `Amount` and `amount` to the same column), get a `_2`, `_3`... suffix.

Each extraction creates one snapshot. Imports from different sources remain separate, and an Ask run selects one snapshot ID. There is no automatic cross-source join. Source IDs are namespaced by workspace so a source pointer cannot be reused to update a different workspace's record.

## Live PostgreSQL datasets

A PostgreSQL source can be connected live instead of imported. Nothing is copied: every question, dashboard card and analyst skill reads the database when it runs, and the answer goes through the same checks as one on imported data.

How a question is answered:

1. The compiled query runs in DuckDB, as for an import, so both kinds of dataset share one calculator.
2. For totals, trends, forecasts, anomalies, comparisons, contributions, lists and cohorts, PostgreSQL does the grouping or cutting first and sends only the groups. Everything else reads the needed columns, with the filters applied in the database where that can't change the result.
3. Each question reads in one read-only repeatable-read transaction. The evidence shows when it was read and the statements PostgreSQL ran.

Limits, per question: `LIVE_QUERY_TIMEOUT_SECONDS` (30), `LIVE_QUERY_MAX_ROWS` (2,000,000) and 256 MB; four connections per source; one retry after a dropped connection. A read over the row or size limit is refused, never cut short.

Tables are described when they are connected. If a column a question needs is gone or has another type, the question stops and says so. **Check tables** (`POST /snapshots/{id}/live/check`) reads the current shape and saves it as a new version to approve.

What to know:

- Use a login that can only read. Stitch opens read-only transactions either way and warns when the login can write.
- `bytea` columns and columns the login may not read are left out, with a note. `numeric` columns without a declared scale are read to 9 decimal places.
- Row counts of very large tables are the database's own estimates and are marked as such. Tables of more than 100,000 rows without a primary key aren't checked for exact copies.
- Two queries behind one answer can read the database a moment apart.
- A dashboard card on live data runs again when it is opened and its figures are more than a minute old.
- Connect to PostgreSQL directly or through a session pooler; a transaction pooler (such as Supabase's port 6543) isn't supported.
- Live reading of MySQL and BigQuery isn't built; they can be imported.

## Current maturity

The system supports read-only batch ingestion, schema discovery, table selection, source version history, and snapshot-pinned analysis. PostgreSQL and MySQL use repeatable-read transactions; uploads and links are static exports; Sheets, REST, Airtable and BigQuery use a best-effort extraction window. No adapter supports incremental extraction yet.

Imports are a controlled snapshot workflow, not live sync or CDC, and are refreshed by hand. PostgreSQL can also be read live. With `SIGN_IN=off`, the default for a local app, there is no login and workspaces only organize work; with `SIGN_IN=required`, each workspace route checks the signed-in member and their role (see `security.md`).
