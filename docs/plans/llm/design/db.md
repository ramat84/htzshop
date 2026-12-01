# Product database and CSV importer design

## Source

[Approved database plan](../plans/db.md) and [Docker infrastructure design](docker.md).

## Overview

The importer is a local operator command. Bash dispatches to host Python, which validates the entire CSV before invoking Docker Compose. A MariaDB client inside the running `db` service applies the standalone schema and writes through the local Unix socket.

```mermaid
flowchart LR
  CSV[Catalog CSV] --> Python[Host Python importer]
  CLI[Bash entry point] --> Python
  SQL[Schema and import SQL] --> Python
  Python --> Compose[Docker Compose exec]
  Compose --> Client[MariaDB batch client in db]
  Secret[Mounted root secret] --> Client
  Client -->|Unix socket| DB[(htzshop.products)]
```

## Technology

| Tool | Version | Reason and trade-off |
|---|---|---|
| CPython and standard library | 3.14.10 baseline, matching the repository's Python pin. Accept subsequent 3.14 patch releases. | `argparse`, `csv`, and `subprocess` cover the host workflow without package installation. The host must provide Python 3.14. |
| Bash | Reuse the existing host prerequisite. | Match the repository's launch scripts. Bash only locates and launches Python. |
| Docker Compose | Reuse the Docker design minimum of 2.33.1. | Exec reaches the existing private service through the operator's Docker engine. A host database connector would require a separate socket export or port. |
| MariaDB server and client | Reuse the pinned 12.3.4 image in `Dockerfile`. | The image already provides the client and socket. InnoDB supports transactional writes and both full-text indexes. Batch errors need explicit handling at the host boundary. |

## Files and interfaces

| File | Responsibility |
|---|---|
| `scripts/csv_importer.sh` | Executable Bash entry point. Resolve its colocated Python file, verify Python 3.14 availability and exec it with the original arguments and working directory. |
| `scripts/csv_importer.py` | Parse options and CSV, validate and normalize rows, assemble the SQL batch and invoke Compose. |
| `scripts/csv_importer_client.sh` | Container-side client launcher. This small script is read by host Python and passed as a fixed shell program to Compose exec. It manages credential setup and runs the SQL client. |
| `migration/products.sql` | Standalone application database and product table initialization. |
| `migration/products_import_guard.sql` | Fixed transaction preamble and schema compatibility assertion. |
| `docs/code/db.md` | Document launcher usage, prerequisites, mapping, update behavior, error recovery and local verification. |

The public interface is `scripts/csv_importer.sh [--update] [--id HEADER] [--name HEADER] [--description HEADER] [--image-url HEADER] [--price HEADER] CSV_PATH`. Accept `--image_url` as an alias for `--image-url`. Header overrides are case-sensitive exact names. A relative CSV path is resolved from the caller's directory. Use the repository directory as the Compose subprocess working directory so Compose uses the repository configuration and the operator's existing Docker context and Compose project settings. A stack started in a Docker Sandbox requires execution from a shell that can use the inner engine and see the project and CSV.

Use `main(argv: Sequence[str] | None = None) -> int`, `read_products(csv_path: Path, headers: CsvHeaders) -> list[Product]` and `import_products(products: Sequence[Product], *, update: bool) -> None` as the command, validation and transport boundaries. `CsvHeaders` and `Product` are immutable typed records. The header record contains `id`, `name`, `description`, `image_url` and `price` as strings. The product record contains integer `id` and `price`, with string `name`, `description` and `image`. Use typed input and import exceptions at their respective boundaries.

Exit 0 after successful commit and print the validated CSV data record count, which can include IDs already present. Exit 2 for CLI, file or CSV validation errors. Exit 1 for launch, authentication, schema or SQL errors. Diagnostics go to stderr. Input errors identify the path or CSV record and field, with the reason and expected range or limit where applicable. Database diagnostics identify the failing stage and may include a parsed numeric MariaDB error code, with actions to check the running Compose project, secret or schema. Keep SQL input and raw subprocess output private.

## Data model

Create database `htzshop` if needed and create `htzshop.products` if needed. Use InnoDB and `utf8mb4` with `utf8mb4_unicode_ci` for new objects. This installation currently defines a root secret and no application database. The importer uses the fixed schema name for bootstrap, inspection and writes.

| Column | Contract | Source |
|---|---|---|
| `id` | Signed `INT NOT NULL AUTO_INCREMENT PRIMARY KEY`. Import accepts 1 through 2,147,483,647. | Resolved ID header. |
| `name` | `VARCHAR(255) NOT NULL`, utf8mb4. | Resolved name header. |
| `price` | Signed `MEDIUMINT NOT NULL`, −8,388,608 through 8,388,607. | Resolved price header. |
| `image` | `VARCHAR(255) NOT NULL`, utf8mb4. | Resolved image URL header. |
| `description` | `TEXT NOT NULL`, utf8mb4, maximum 65,535 UTF-8 bytes. | Resolved description header. |

Use separate `FULLTEXT` indexes `products_name_fulltext` and `products_description_fulltext`. The primary key arbitrates ID conflicts. There are no relationships or caches. The standalone API design uses a logical `image_url` field. Its future database adapter can project `image AS image_url`.

## Input component

Read a regular file with newline translation disabled, decode as `utf-8-sig` and omit malformed UTF-8 sequences. This preserves valid encoded characters, strips a leading byte order mark and allows the CSV reader to preserve embedded line breaks. Use the standard comma-separated dialect and strict CSV parsing. Set the reader field-size limit to the platform maximum so the application can check its field-specific bounds and ignore surplus values without imposing the CSV module’s default field-size limit. The first record is the header. Reject missing required mappings, repeated header names, empty header names, multiple required fields mapped to one name, parser errors and records whose width differs from the header. Ignore surplus named columns. A valid header alone is a successful zero-record import that still initializes and checks the schema.

Collect ASCII digits from the ID, remove leading zeroes for range checking and parse the resulting positive number. For price, strip surrounding whitespace and require an optional ASCII sign followed by ASCII digits. Check significant digit length before integer conversion and then enforce the signed range. Preserve text and spacing after UTF-8 cleanup, including empty text fields. Check name and image lengths in Unicode code points and description length in encoded bytes. Validate every record, including duplicates, before connecting. Process valid duplicates in CSV order, so the first occurrence wins by default and the last wins in update mode.

## Database component

1. Run a single `docker compose exec -T db sh -c` subprocess with the fixed client launcher as its shell program and the SQL batch on stdin. Request no TTY. Use the configured `MARIADB_ROOT_PASSWORD_FILE` inside the container and socket-local `root`; existing Compose secret and network settings provide these.
2. The launcher disables shell tracing, checks the configured secret, then creates a unique option file under container `/tmp` with mode 0600 and removes it on exit and catchable termination. Read the credential with the same trailing-newline handling as the image's file-based entrypoint. Write a quoted `[client]` password value, escaping backslash, double quote and option-file control escapes for tab, backspace, carriage return and newline. Reject an unusable secret with a fixed diagnostic. Use `--defaults-file` as the first client argument to select this file, then explicitly select the Unix socket protocol, utf8mb4, batch and binary input modes and disable reconnect. Keep credentials out of argv, output, SQL, the host environment and the host filesystem. The existing secret creation script uses hexadecimal values. Verify quoting separately with disposable credentials.
3. Send `migration/products.sql` first, before the transaction. Its idempotent DDL creates the database and table when absent. Apply a strict session SQL mode and start one transaction. Open `htzshop.products` with a zero-row `SELECT` against the table to hold a metadata lock through commit. Run the same-session schema guard using a fixed anonymous SQL conditional and a fixed `SIGNAL` message on incompatibility. Check `information_schema` for an InnoDB base table, required columns and types, signed numeric columns, ID auto-increment and single-column ID primary key, compatible utf8mb4 string definitions and distinct single-column full-text indexes. Accept different index names and utf8mb4 collations. A nullable description column is compatible because every imported description has a string value. Reject additional unique keys, product triggers, auto-updating extra columns and required extra columns lacking defaults. An optional extra column is compatible if it can be omitted on insert and has no side effects on update. The metadata lock prevents concurrent DDL from invalidating the guard.
4. Prepare one of two static parameterized insert statements. Both bind the five values in a fixed order using `EXECUTE ... USING`. The default duplicate-key clause assigns ID to itself. The update clause assigns the incoming `name`, `price`, `image` and `description`. Since the ID primary key is the only unique key, a duplicate resolves against the corresponding product. Both variants use InnoDB locking to arbitrate concurrent imports. Deadlocks and lock timeouts may fail a run atomically, with a diagnostic that allows a rerun. Preserve per-file row order.
5. Build bindings using only validated canonical decimal integers and hex-encoded UTF-8 bytes in `X'…'` literals, including `X''` for empty strings. Convert the binary literal using utf8mb4 before binding. CSV headers, filenames and raw field text never enter SQL syntax. Run the client without `--force`; a failing statement terminates the batch before `COMMIT` and connection closure rolls back uncommitted product writes. Place a fixed success marker after `COMMIT` and require both a zero process exit and the marker before reporting success. The schema bootstrap may remain after a failed write. If the connection breaks after commit but before acknowledgment, report the uncertain outcome and document that either operation can be safely rerun.

Client and server details used by this design are documented in [MariaDB client options](https://mariadb.com/docs/server/clients-and-utilities/mariadb-client/mariadb-command-line-client), [prepared statement execution](https://mariadb.com/docs/server/reference/sql-statements/prepared-statements/execute-statement), [standalone compound statements](https://mariadb.com/docs/server/reference/sql-statements/programmatic-compound-statements/using-compound-statements-outside-of-stored-programs) and [transaction behavior](https://mariadb.com/docs/server/reference/sql-statements/transactions/start-transaction).

## Security and operations

Only operators with access to the Compose project's Docker engine can run the write command. Root authentication stays inside the existing container with its local socket and mounted secret. Run one client per import against the already-running service. There is no service startup or network publication in the importer. Batch input is stdin only. Suppress raw client, shell and Compose output from user diagnostics because error messages can include values. Use fixed stage markers on internal stdout after schema initialization and compatibility validation so the host can classify failures without printing raw client output. At the CLI, print only the validated count on success.

## Tasks and verification

| Task | Files | Plan mapping | Verification |
|---|---|---|---|
| T1. Add CLI and validate records | `scripts/csv_importer.sh`, `scripts/csv_importer.py` | R1, R4, R6, AC1, AC4 | Run `bash -n scripts/csv_importer.sh`, Python byte compilation and `--help`. Use a valid mapped fixture, a BOM, mismatched row width, malformed quotes, invalid bytes, field bounds and missing or unreadable paths. Confirm invalid input never calls Compose. |
| T2. Add database schema and guard | `migration/products.sql`, `migration/products_import_guard.sql` | R2, R3, R6, AC2, AC5 | Use a disposable project with a fresh volume and synthetic secret. Inspect `SHOW CREATE TABLE`, `information_schema` and the resolved Compose port settings. Run against a compatible existing table and an incompatible table. |
| T3. Add transport and transactional writes | `scripts/csv_importer_client.sh`, `scripts/csv_importer.py` | R2, R4, R5, R6, AC1, AC2, AC3, AC4, AC5 | Run `sh -n scripts/csv_importer_client.sh`. Exercise default, update, repeated IDs and concurrent overlapping input. Verify exact prepared text round trips. Simulate a SQL failure after an earlier valid insert in the same batch and check rollback. Stop the disposable service and verify error redaction. |
| T4. Document operation and verify end to end | `docs/code/db.md` | R1–R6, AC1–AC5 | Run the documented command against the supplied catalog in a disposable project and compare all imported fields, including the mapped image, with the CSV. Verify no host DB port and confirm startup and recovery instructions apply to the selected Compose context. |

The test writer should exercise the public command against the disposable database, including duplicate IDs within one file, duplicate IDs across separate runs, concurrent writers, SQL metacharacters, Unicode and newline preservation. To exercise rollback without altering product schema, a test can append a fixed failing SQL statement after a valid product write and before commit in a test-only batch, then use the production launcher against the disposable service. Check for credential exposure outside the container using a synthetic distinctive password, and check its option file permissions and cleanup inside the container. The plan sets no throughput target, and the catalog smoke test covers 1,000 rows.

## Risks

| Risk | Design response |
|---|---|
| Existing schema differs from the product contract | Inspect metadata within the write transaction and fail before DML. Any schema changes remain an operator action. |
| Multiple imports overlap on IDs | Use atomic duplicate-key handling. The client stops on transactional failures and the operator may retry the full CSV. |
| Compose or the container exits mid-write | Disable reconnect and require the post-commit marker. An interrupted acknowledgment can be resolved by rerunning the same operation. |
| Large CSV uses host memory | Keep normalized records in memory for one validated snapshot and build the stdin batch from that snapshot. The intended catalog has 1,000 rows. |
| The option file survives an uncatchable process kill | Keep the file private on the container's tmpfs. Container shutdown clears it. |
