# Security Model

- **Loopback-Only Ingress**: The API has no sign-in, so it must only be reachable from this machine.
  - Docker Compose publishes `edge` (`127.0.0.1:8080`), `web` (`127.0.0.1:3000`), and `api` (`127.0.0.1:8000`) on loopback `127.0.0.1` only. Changing a publish to `8000:8000` exposes every workspace.
  - `python -m app.api.serve` refuses to listen on a non-loopback address. The exception is `API_HOST=0.0.0.0` with `API_PUBLISHED_ON_LOOPBACK=1`, which Compose sets because the container must listen on all of its own interfaces. Running `uvicorn` directly skips this check.
  - Requests from internet addresses are refused with `forbidden_client` (set `ALLOW_PUBLIC_CLIENTS=1` only behind real authentication). Loopback and private networks (Docker's, a LAN) are allowed.
  - Non-local `Host` headers are refused, which stops DNS-rebinding from a browser. It does not stop a script, which can send any `Host`.
- **Spending Limits**: Each workspace is limited to 200 runs and $25 a day by default, scheduled pin re-runs included (`WORKSPACE_DAILY_RUN_LIMIT`, `WORKSPACE_DAILY_COST_LIMIT_USD`; `off` removes one). An invalid value stops startup. The per-run cost ceiling is a workspace setting and may be cleared.
- **No `docker.sock` in Containers**: No service mounts `docker.sock`. (A sandboxed runner container was planned; its stub was removed until there is real work for it.)
- **SSRF & Destination Policy**: `destination_policy.py` blocks cloud metadata (`169.254.169.254`, `fd00:ec2::254`, `::ffff:169.254.169.254`) and link-local ranges unconditionally — local-test flags never override metadata/link-local denials. REST disables redirects and pins each connection to the validated IP while preserving the original Host header and TLS SNI.
- **SQL & DuckDB Isolation**: Models propose typed `QueryIR`, never raw SQL. `SqlGlotQueryCompiler` quotes catalog-resolved identifiers, parameterizes values, and runs full nested AST inspection. DuckDB opens staged snapshots `read_only=True` with `enable_external_access = false` and extensions locked.
- **SQLite Quarantine**: Copies uploads to an immutable `0o444` file, rejects live WAL/journal sidecars, disables `load_extension` and `trusted_schema`, enforces `sqlite3.set_authorizer`, and rejects views/triggers/virtual tables.
- **Encrypted Credentials**: `CredentialCipher` requires `APP_MASTER_KEY` (Fernet) and forbids plaintext persistence.
- **Export Safety**: CSV exports neutralize formula injection (`=`, `+`, `-`, `@`, `\t`, `\r`); HTML exports escape all text.
