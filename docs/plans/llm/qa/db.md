# Product database and CSV importer verification

[Plan](../plans/db.md) · [Design](../design/db.md) · [Operator documentation](../../../code/db.md)

## Run

Use a fresh, healthy disposable Compose `db` service. Set `DB_IMPORT_TEST_PROJECT` and `COMPOSE_PROJECT_NAME` to the same unique name starting with `htzshop-db-verify`. Set `SECRETS_DIR` to a directory with the synthetic root secret, `SUBNET_PREFIX` to a free test subnet prefix, and `COMPOSE_PROFILES=dev`. The sanity import expects a fresh volume. Run the types in this order:

```bash
for type in syntax unit sanity regression; do
    python3 -B -m unittest discover -s "tests/db/$type" -v || exit 1
done
```

## Results

| Type | Passed | Failed | Skipped | Evidence |
|---|---:|---:|---:|---|
| Syntax | 2 | 0 | 0 | Python source and both shell entry points parsed |
| Unit | 13 | 0 | 0 | Headers, invalid bytes, malformed CSV, field and price limits, missing and unreadable files, and validation before transport |
| Sanity | 2 | 0 | 0 | Fresh MariaDB 12.3.4 schema and exact comparison of all five stored fields for 1,000 catalog records. Compose publishes no DB port. |
| Regression | 7 | 0 | 0 | Custom mapping, Unicode and line breaks, skip and update behavior, concurrent imports, incompatible schema, invalid later rows, and rollback |
| Performance | 1 | 0 | 0 | Measured by the catalog sanity test. Full 1,000-row import took 0.574 seconds on the disposable local instance. No target was specified. |

Browser automation, visual snapshots and HTTP API tests do not apply to the importer. Mutation checks caught disabled strict CSV parsing, an added host port and replacement of skip behavior with updates.

## Acceptance criteria

- **AC1** The full catalog matched after import. Unit and live fixtures verified header overrides, invalid UTF-8 cleanup, quoted values and Unicode text.
- **AC2** A fresh volume initialized through the host script. Database metadata confirmed the types, InnoDB, utf8mb4, auto-increment, primary key and both single-column full-text indexes. Compose config showed no published DB port.
- **AC3** Live reruns preserved existing rows by default, inserted new IDs, applied updates when requested and handled overlapping writes without creating duplicate IDs. A repeated ID in update mode used the last record.
- **AC4** Validation tests checked exit status and diagnostics for invalid paths, headers, row shapes and bounds. A live invalid second record left its valid predecessor unwritten.
- **AC5** A synthetic SQL failure before commit rolled back the preceding write. A stopped disposable service produced exit 1 and a fixed diagnostic. A disposable secret containing quotes, backslashes, spaces and a comment character authenticated successfully. Launcher checks with synthetic input confirmed mode 0600 and cleanup, including catchable termination.

## Other repository suites

- Product API passed all 71 tests.
- Shop browser tests passed all 45 checks with local network access. The shop Python suite passed 30 of 31 tests. Its existing catalog test expects the sample CSV to have no price, but the current CSV has a populated price column. The failure reproduced before implementation.
- The broad Docker discovery run encountered daemon and socket restrictions, existing import and build-context failures, and a timing assertion. Full image rebuild and all-stack verification were outside this run. The importer itself was verified on the cached project DB image with the existing sandboxed Compose configuration.
- The LLM API discovery run encountered local socket restrictions and missing test dependencies. No unrelated application or test code was changed.

No importer bugs required a fix round. All importer acceptance criteria were verified.
