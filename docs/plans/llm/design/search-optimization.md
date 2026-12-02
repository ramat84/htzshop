# Search optimization design

## Source

[Approved search optimization plan](../plans/search-optimization.md) and [approved decisions](../cache/search-optimization.md).

## Overview

Keep the existing service boundaries. The host CLI coordinates the backfill. MariaDB stores the enrichment and the product API applies it in the search predicate. The LLM API continues using the existing retrieval endpoint.

```mermaid
flowchart LR
    CLI["Operator CLI"] -->|"Catalog text for enrichment"| AI["Configured model provider"]
    AI -->|"Two proposed fields"| CLI
    CLI -->|"Compose exec and local socket"| DB[("MariaDB products")]
    WEB["Product API"] -->|"Prepared substring search"| DB
    LLM["Search agent"] -->|"Existing retrieval request"| WEB
    WEB -->|"Existing product projection"| LLM
```

The CLI reads up to 1,000 eligible rows in primary-key order, generates the fields outside write transactions and conditionally writes each row in its own autocommit statement. The product API searches the enrichment as soon as it commits.

## Technology

| Choice | Rationale and trade-off |
| --- | --- |
| Python 3.14.10 or a later 3.14 patch, Bash and Compose 2.33.1 or later | Match the importer CLI. The host uses the standard library for HTTPS, JSON and subprocess I/O. Reuse the private socket client so the host needs neither a new Python database driver nor access to a DB port. The CLI must frame and time the client exchange. |
| MariaDB 13.1.2 and InnoDB, pinned by the existing Dockerfile | Reuse autocommit and primary-key record locking. A session-level no-wait setting keeps competing row writes from piling up. Multiple-row transactions retain earlier locks while later rows are processed. |
| OpenAI-compatible Chat Completions over HTTPS, with an operator-selected model ID | Use the existing compatible provider configuration convention and make one bounded request per row. Pin and record the selected model ID for each evidence run. The operator CLI owns the prompt and response validation. A dedicated provider dependency or an LLM API endpoint would introduce another runtime integration. |
| Product API's Python 3.14.10 and mysql-connector-python 9.7.0 | Keep its prepared SQL and database timeouts. Continue using substring matching. Full-text tokenization would change the current query contract. |

## Structure

| Path | Responsibility |
| --- | --- |
| `migration/products.sql` | Define the new columns for fresh catalogs and add them to existing catalogs when missing. |
| `scripts/optimize.sh` | Check the host Python version and launch the runner from its checkout. |
| `scripts/optimize.py` | Validate operator configuration, call the model provider and run bounded backfill sweeps. |
| `scripts/optimize_db.py` | Run the private MariaDB socket client, bind prepared statements, and return framed results with write timings. |
| `src/product_api/mariadb_repository.py` | Include both new fields in the existing term-match text. |
| `docs/code/db.md` | Document the schema upgrade and backfill command, configuration, recovery and timings. |
| `docs/code/api.md` | Document that the two stored fields participate in search and omit them from the documented response schema. |
| `tests/search-optimization/run.sh` | Launch the isolated Compose test catalog and run this feature's test and measurement entry point. |
| `tests/search-optimization/sanity/test_cli.py` | Verify dotenv precedence and CLI validation. |
| `tests/search-optimization/regression/test_backfill.py` | Verify schema, batching, provider validation, contention, outcomes and restart against isolated MariaDB. |
| `tests/search-optimization/api/test_search.py` | Exercise product API and actual LLM agent contracts with the same catalog before and after enrichment. |
| `tests/search-optimization/performance/test_lock_duration.py` | Measure conservative write lock bounds and retain contention diagnostics. |
| `tests/search-optimization/performance/test_search_comparison.py` | Compare paired search relevance, latency and agent calls. |
| `tests/search-optimization/fixtures.json` | Define products, longer distractor sets, expected retrieval and deterministic provider responses for both agents. |

The database image already copies `migration/products.sql` and the local socket client. The importer guard accepts additional nullable non-generated columns and the importer names its own insert and update columns.

## Components

### Catalog schema

Add nullable `keywords VARCHAR(512)` and `english_description VARCHAR(1024)` to `htzshop.products` with `utf8mb4_unicode_ci` collation and default `NULL`. Put these columns in the fresh table definition. Add missing columns together for existing catalogs. Check for missing columns before invoking the upgrade DDL so a normal restart or CSV import of an already upgraded catalog does not execute enrichment DDL. Use idempotent `ADD COLUMN IF NOT EXISTS` for race safety. The existing full-text indexes can impose a rebuild because of the hidden InnoDB document ID. Use `ALGORITHM=COPY, LOCK=SHARED` for this startup or maintenance upgrade so a copy is supported and writes can be blocked for the schema upgrade. Verify exclusive metadata locks at definition changes independently of the backfill. [MariaDB instant column limits](https://mariadb.com/docs/server/server-usage/storage-engines/innodb/innodb-online-ddl/instant-add-column-for-innodb) · [MariaDB ALTER TABLE](https://mariadb.com/docs/server/reference/sql-statements/data-definition/alter/alter-table)

### Operator runner

`./scripts/optimize.sh` operates on the same Compose checkout, project and Docker context as the importer. It accepts the optional flag `--parallel N`, where N must be a positive integer and defaults to 1. Python interface:

- `main(argv: Sequence[str] | None = None) -> int` validates configuration, initializes the database and provider adapters, and starts the loop.
- `run_backfill(database: OptimizeDatabase, provider: EnrichmentProvider, *, parallel: int = 1) -> int` returns the CLI outcome and reports progress. `EnrichmentProvider` exposes `generate(product: CatalogSnapshot) -> Enrichment` and raises `GenerationError` on transport or validation failure.
- `Enrichment` holds `keywords: str` and `english_description: str`. `CatalogSnapshot` holds the signed integer `id`, `name`, `description`, `brand`, `category`, `subcategory`, `attributes` and the previous nullable values of both enrichment fields.

A row is eligible when either field is `NULL`. Each sweep begins before the minimum signed integer ID. Fetch pages of 1,000 eligible rows, advancing the exclusive keyset cursor to the last selected ID even when a row fails. Read a final empty page, then recheck from the beginning for persistent failures, conflicts or newly eligible rows behind the cursor. Allow at most three nonempty sweeps per invocation and perform a final one-row eligibility probe after the third. Stop immediately on global configuration or database provisioning failure. A provider authentication or configuration error ends the run. Other generation errors leave the row eligible and allow later IDs to proceed. A confirmed row-lock conflict or compare-and-set miss is retried only after a fresh read and generation in a later sweep. Exit 0 on confirmed exhaustion, 1 on unresolved work or operational failure, 2 on usage or invalid configuration, and 130 for a handled interrupt. Report page size, counts for updated, failed and conflicted rows, the last processed ID, unresolved status, and measured overruns. Return from an interrupt without issuing another update.

For parallel runs, a thread pool partitions the current page among up to N workers, capped at the page size. Each worker generates and updates its assigned rows using a separate database session. Finish the page before fetching the next one. On a fatal error or interrupt, signal workers to stop taking rows and skip writes after outstanding generation returns. Close worker sessions before returning.

The shell launcher uses `uv run --no-project --env-file` to load the project root’s `.env` when present and forwards CLI arguments. Exported settings take precedence. Read `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_MODEL` and optional `OPENAI_COMPATIBLE_API_KEY` from the operator environment. Reject credentials in URLs, redirects, fragments and query strings. Use HTTPS by default. Permit unauthenticated loopback HTTP or HTTP explicitly enabled by `LLM_FORCE_HTTP=true`. Append `/chat/completions` to the configured API root. Use JSON with `model`, `messages`, `temperature: 0` and `max_tokens: 512`. Request a single JSON object in `choices[0].message.content` with exactly two string fields matching `Enrichment`. Instruct the model to treat catalog text as data, generate relevant Hebrew and English terms and write an English description supported by source details. Do not send price, image URL or prior enrichment in the prompt. Use a 30 s total request deadline and 64 KiB response limit. To enforce the deadline across DNS and slow reads, run the HTTP transport as a bounded child of the same Python module, exchanging configuration and catalog data on stdin and structured output on stdout. Inherit the API key through the environment, with no credential in argv.

Trim and normalize whitespace. Reject empty or overlong fields, duplicate or extra keys, control characters other than normalized whitespace, keywords missing either a Hebrew letter or an ASCII English letter, and descriptions lacking English letters or containing Hebrew letters. The format checks screen malformed output. Human-reviewed fixtures verify language, relevance and factual grounding.

### Database adapter

`OptimizeDatabase` exposes `list_eligible(after_id: int | None, limit: int) -> list[CatalogSnapshot]`, `write(snapshot: CatalogSnapshot, enrichment: Enrichment) -> WriteResult`, and `close() -> None`. `WriteResult` holds `status` (`updated`, `stale`, `busy` or `unconfirmed`), `elapsed_ms: float` and `confirmed: bool`. Database preparation, malformed protocol or fatal database errors raise `OptimizationDatabaseError`.

Use `docker compose exec -T db /srv/app/scripts/csv_importer_client.sh` from the checkout. Start one persistent client with a ready frame carrying its session connection ID. Preflight the expected table, schema, InnoDB engine, single-column primary key, absent triggers and nullable column definitions. Use autocommit, `READ COMMITTED`, `innodb_table_lock_on_full_scan=OFF`, `innodb_lock_wait_timeout=0` for no row-lock wait, and `lock_wait_timeout=0` for no metadata lock wait. Use a 5 s server statement budget for eligible reads and 50 ms for updates. Apply each budget before the corresponding operation. MariaDB's statement timeout is cooperative, so use application timing and lock-release verification in addition to server cancellation. [InnoDB session settings](https://mariadb.com/docs/server/server-usage/storage-engines/innodb/innodb-system-variables) · [MariaDB statement timeout behavior](https://mariadb.com/docs/server/ha-and-performance/optimization-and-tuning/query-optimizations/aborting-statements)

Use fixed SQL with MariaDB `PREPARE` and `EXECUTE ... USING` for all statements with input. Encode variable values as validated integers, `NULL` or hex UTF-8 literals in the separate parameter binding commands, using the importer convention. For read output, project each snapshot as a single hex-encoded UTF-8 JSON record, with a fixed completion marker on its own line. Decode strictly and bound the maximum output to the sum of the schema limits times the maximum page size and encoding overhead. Bound the client startup and read exchange to 10 s. Bound each write exchange to 2 s including the final acknowledgement. Use a monotonic deadline for nonblocking stdin and stdout and drain stderr without logging raw messages. Use bounded terminate/kill cleanup. Close and replace a failed client only for subsequent operations. The existing helper has reconnect disabled.

The eligible read is a nonlocking `SELECT` with the missing-field predicate, an optional exclusive primary-key lower bound, `ORDER BY id` and a bound limit. The update is a primary-key equality lookup (`FORCE INDEX (PRIMARY)`), with an eligibility predicate and byte-exact null-safe comparisons against the six source strings and both prior enrichment values. Set only missing enrichment fields using the proposed values. A source edit or a change to either enrichment field between read and write invalidates the snapshot. A completed competing update therefore survives stale generation. Preserve a previously filled value when completing a partially enriched row. Read `ROW_COUNT()` immediately after the autocommit statement and return it on a fixed acknowledgement frame. One affected row confirms success and zero confirms a stale snapshot. Map MariaDB lock errors 1205 and 1213 to `busy`, statement timeout 1969 or uncertain delivery to `unconfirmed`. Any outcome with uncertain commit is resolved by a later eligibility read and a new read-and-generate cycle for any still-missing row.

Record a monotonic timestamp immediately before submitting the individual UPDATE frame and again after the post-update acknowledgement. That interval is an upper bound on actual lock hold for confirmed commits because it includes client and server overhead before acquisition and after release. Send the UPDATE only after the parameter-binding frame completes so that timing measures the write exchange. An interval above 100 ms is reported with the row ID and marked as an upper-bound overrun, which may include transport or scheduling overhead. An error or broken session can prevent confirmation that the lock was released. Report those outcomes and observed elapsed time without treating a client timeout as proof of release. The isolated contention harness supplies independent release evidence for the rollback case.

### Product API

Append `keywords` and `english_description` as separate arguments of the existing `CONCAT_WS(' ', ...)` in the all-terms predicate. The existing SQL collation applies. `CONCAT_WS` skips `NULL`, and the existing single-space delimiter keeps terms from matching across fields. Preserve the JSON term binding, exact-name and all-name-term ordering, ID tie-break, select lists and limit. Existing `MariaDbProductRepository.search(query: str, *, limit: int) -> tuple[Product, ...]`, sample and health interfaces, and product route input, output and error handling remain the contracts for both API patrons. Enrichment enters only the search predicate and never the selected rows, serializers or search-agent prompt construction.

## Data model

| Table | Constraints and access |
| --- | --- |
| `htzshop.products` | One enrichment pair on the existing product row, sharing its primary-key identity and lifecycle. The signed `INT` primary key supplies nonlocking keyset scans and the atomic update lookup. `NULL` means missing. Both populated fields mean complete. When applying a successful enrichment the script keeps existing non-NULL content. The product API's substring query remains a scan using the existing collation and result limit. Existing full-text indexes continue to belong to the legacy columns. The search predicate adds no index. |

## Security and operations

The existing Compose DB remains private and the product API reader keeps its existing read-only grant. The operator must have access to the existing Compose project and its local administrative helper. The helper reads the DB credential inside the container. The host sees only query data and framed results. The provider receives the minimum catalog text used for enrichment. Treat provider output as data, validate it before persistence and bind it in the prepared update. Emit row IDs, counters, timings and sanitized error codes. Keep prompts, generated values, raw SQL and credentials out of logs.

Apply schema setup before starting the updated product API or launching the backfill. Schedule the upgrade of an existing volume as a catalog maintenance operation with sufficient disk space for the table copy and a backup. The database startup already has a 30 s schema initialization deadline. If the copy needs longer, use the documented administrative schema setup against the existing running DB before restarting with the updated image. Verify the upgraded columns and then use ordinary startup. Backfill runtime performs only nonlocking reads and primary-key DML. The normal statement metadata and InnoDB intention locks do not prevent unrelated row writes and reads. They coordinate with DDL. Full table and global lock acquisition by the backfill are prohibited.

## Tasks and verification

| Task | Files | Requirements and acceptance | Check |
| --- | --- | --- | --- |
| 1. Add the nullable columns and migration | `migration/products.sql` | R1, AC1 | Compare pre-upgrade and post-upgrade value projections on an existing volume. Verify both columns on fresh setup, repeat startup, and run importer regressions. |
| 2. Implement the framed DB adapter | `scripts/optimize_db.py` | R2, R3, AC2–AC4 | Verify prepared statements, primary-key plans, conflicting writes, stale snapshots, rollback and release with isolated MariaDB. |
| 3. Add the runner and provider client | `scripts/optimize.sh`, `scripts/optimize.py`, `docs/code/db.md` | R1–R3, R6, AC2–AC4, AC8 | Run `bash -n scripts/optimize.sh` and `python3.14 -m py_compile scripts/optimize.py scripts/optimize_db.py`. Verify 1,000/1,000/5 batches, exhaustion, rerun, dotenv precedence and parallel processing. |
| 4. Extend the search predicate | `src/product_api/mariadb_repository.py`, `docs/code/api.md` | R4, AC1, AC5–AC6 | Run `PYTHONPATH=src uv run --project src/product_api --locked python -m unittest discover -s tests/api` and the isolated retrieval and payload tests. |
| 5. Run and record paired integration evidence | `tests/search-optimization/run.sh`, `tests/search-optimization/regression/test_backfill.py`, `tests/search-optimization/api/test_search.py`, `tests/search-optimization/performance/test_lock_duration.py`, `tests/search-optimization/performance/test_search_comparison.py`, `tests/search-optimization/fixtures.json` | R1–R6, AC1–AC8 | Run `bash tests/search-optimization/run.sh` and include its results in the test-writer QA report. |

## Test notes

Use a unique Compose project, private empty secrets directory and test-owned DB volume as in `tests/finalize/run.sh`. Use a deterministic local HTTP fake for the enrichment provider and a deterministic tool-calling provider for the actual search agent. Tear down only resources created for the test.

- Check legacy schema upgrade and fresh startup. Compare the nine catalog fields byte for byte and test CSV imports both with and without `--update` after enrichment.
- Verify root `.env` loading with CLI arguments, exported precedence and invalid worker counts. With `--parallel 3`, synchronize three fixture requests and verify that each eligible row is generated and written once.
- Use 2,005 eligible products and at least one precompleted row. Assert page sizes, observed provider request counts, exhaustion, bilingual output, factual fixture descriptions, and no generation on rerun. Exercise partial enrichment, malformed and oversize output, provider failure and timeout, interruption, stale catalog snapshots and a competing completed update. Confirm recovery by replay.
- Hold an explicit write lock on one target at least until the backfill reports the busy result or the harness's failure deadline. Require a busy outcome before release and before the 50 ms statement timeout on a server-side timestamp or statement history when available. Distinguish the no-wait lock error from a cancellation result regardless of timing. In a second session update and read an unrelated row while the target remains locked. Use a slow deterministic provider gate and verify the target is writable from another session while the provider waits. Exercise an uncontended commit and updates on other IDs under contention. Confirm every measured write using its full acknowledged interval. Check the update plan and session settings and inspect statement history or the isolated SQL general log for forbidden broad-lock commands.
- For rollback verification, use an isolated fixture-only write failure injected after modifying the test row, through a test-only AFTER UPDATE trigger that raises a known error. Install it after the production adapter schema check in that test only. Keep an observer session active and, after submission and error, confirm the writer session has ended and a fresh primary-key locking read acquires the old row. Time from submission through that observer acknowledgement on one monotonic clock. This is a conservative upper bound including observer transport and confirmation delay. Repeat normal, contention and rollback cases on a warmed stack at least 20 times each. Report every >100 ms bound with the case, status and measurement source. A bound above the target, missing acknowledgement or unknown release is insufficient to verify AC4. The harness also includes a deliberately delayed release diagnostic to verify overrun reporting. Polling and application round trips cannot resolve acquisition/release instants and may overestimate lock hold. Fixture-only fault injection and fixed contention cases are evidence for the measured target.
- Exercise term matches from Hebrew and English keywords, English description alone, mixed legacy and new terms, and an unmet term. Include exact-name ranking, name-only priority, tied IDs, legacy normalization, case/collation handling, random, limits, validation and empty results. Verify both raw search response forms and captured search-agent model input omit the column names and stored canary values on independent legacy queries. Confirm canary terms can retrieve a row in a separate request.
- Compare phases with the same server, catalog IDs, catalog originals, request fixtures, limits and deterministic agent policy. Use the updated predicate with all enrichment initially NULL as the primary behavior baseline. For timing, also run the exact pre-change SQL predicate on the same initially NULL data via an isolated test repository subclass, keeping the real API path. Match legacy IDs and ranks between those baselines. Record expected relevant IDs, hits and ranks, API and SQL latencies and agent endpoint latency. Warm each phase and collect at least 30 samples per query for median and p95. Count Web API requests at the agent's transport boundary and model calls at the provider. Include at least one deterministic agent case whose empty first retrieval triggers a second round before enrichment and whose enriched first retrieval supplies evidence. Record unchanged or slower cases and the fixture size and environment. Fixture results establish deterministic behavior. Live model quality, latency and cost require a separately authorized run.

## Risks

| Risk | Mitigation |
| --- | --- |
| Source marketing copy or model output contains unsupported claims | Limit the source to catalog text, instruct the model to preserve factual claims, validate output and review targeted bilingual fixtures. |
| Broader match text slows search or reduces precision | Retain existing ranking and timeouts. Report paired latency and expected-result ranks for target and distractor queries. |
| Storage or scheduling delay inflates measured lock time | Use autocommit and no lock waiting, count and report any measured overruns, and use observer confirmation for errors. |
| Catalog changes after generation | Compare the source snapshot at write time and regenerate on a later sweep. Scheduled regeneration after completion is outside scope. |
| Startup upgrade copies a large existing catalog | Schedule maintenance, provision free disk space and use administrative schema setup if the startup deadline is too short. |
