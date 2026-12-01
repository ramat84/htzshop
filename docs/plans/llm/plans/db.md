# Product database and CSV import

## Source

- [Database requirement](../../user/requirements/db.md)
- [Docker requirement](../../user/requirements/docker.md) and [Docker plan](docker.md)
- Repository catalog at `migration/catalog_no_prices.csv` and service definition at `docker-compose.yml`

## Problem and intent

A catalog operator needs to load the supplied CSV or a custom export into the shop's existing database service and rerun imports without overwriting existing products by default.

## Scope

Create the product schema and a host-side import command. Website and API integration, importing unrelated catalog fields, and production deployment are outside this requirement.

## Requirements

1. **R1** Provide executable `scripts/csv_importer.sh` as the entry point for a Python importer running on the host. Require an explicit readable CSV path. Accept individual CSV header overrides for every required field, including `--id productID`.
2. **R2** Use the existing MariaDB service through Docker Compose with the database port private. Obtain database access through the existing container configuration. Keep credentials out of command output.
3. **R3** Before inserting data, apply a standalone SQL file with `CREATE TABLE IF NOT EXISTS`. The `products` table has an auto-increment integer primary key `id`, non-null UTF-8 `VARCHAR(255)` columns `name` and `image`, non-null `MEDIUMINT` `price`, a UTF-8 `description` column, and separate full-text indexes on `name` and `description`.
4. **R4** Read the header from the first CSV record. Require `id`, `name`, `description`, `image_url`, and `price` after resolving overrides. Ignore extra columns. Keep only digits of the product ID and convert them to an integer, so `P0001` becomes `1`. Preserve valid UTF-8 in `name`, `description`, and `image_url` while discarding invalid UTF-8 bytes. Store `image_url` in `image` and store the supplied price as an integer.
5. **R5** Insert missing IDs. Leave existing rows untouched by default. With `--update`, update the imported fields of existing IDs and insert missing IDs. Honor this rule across reruns and concurrent imports.
6. **R6** Fail with a nonzero exit status and an actionable message for missing or unreadable files, invalid headers or malformed rows, IDs without digits or outside the supported range, missing or out-of-range prices, oversized bounded text fields, and database failures. Reject invalid input without changing product rows. Roll back product writes if a database error interrupts an import. Handle product text as data, including quotes and line breaks.

## Decisions and assumptions

- Use the existing MariaDB container as the MySQL-compatible target. The operator approved Compose-mediated access, which requires access to the Docker engine and preserves the private database port. Direct TCP would require changing the Docker requirement.
- Require `price` by default and support a header override for it. The supplied catalog has 1,000 rows with integer prices. Preserve the numeric values as provided.
- Interpret “first column” as the first record containing headers, consistent with the supplied CSV. Allow quoted CSV values and an optional UTF-8 byte order mark.
- Use full Unicode support and a text column for descriptions. The longest current description is 264 characters. Use the standard signed `MEDIUMINT` range for prices and positive signed integer IDs.
- Preserve existing compatible database tables and rows. An incompatible existing schema should produce an actionable failure. Automatic schema migration is outside this requirement.

## Done when

- **AC1 (R1, R4)** Given the supplied catalog or a CSV whose headers are mapped through CLI options, running the host-side entry point imports the expected numeric IDs, prices, valid text, and image URLs. A fixture with invalid UTF-8 and quoted values confirms cleanup and preservation.
- **AC2 (R2, R3)** Given a fresh local database service, running the importer initializes the schema and imports rows through Compose. Schema inspection confirms the types, character set, primary key, auto-increment and both full-text indexes. The service configuration exposes no database port to the host.
- **AC3 (R3, R5)** Given an existing product and an input that changes it and adds another, running the importer normally leaves the original row intact and inserts the new ID. Running with `--update` applies the changes and still accepts new IDs. Reruns and concurrent imports preserve one row per ID.
- **AC4 (R1, R4, R6)** Given missing, unreadable or malformed input, missing required headers, or invalid field values, the command fails with a useful diagnostic and existing product rows are preserved.
- **AC5 (R2, R6)** Given a stopped database or a database error, the importer reports failure without disclosing credentials. A write failure rolls back product changes from that run.

Use a disposable local database for verification. The requirement specifies no additional test restrictions.
