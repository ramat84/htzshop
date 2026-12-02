# Product database and CSV import

MariaDB applies the schema at every startup. A fresh database volume has an empty catalog. Existing product rows are preserved across restarts. Load a CSV explicitly with the importer after the database becomes healthy.

The database service has no published host port. A fresh volume generates a private root password in its data directory if no root credential is supplied. To use a root credential you already manage, put it in `${SECRETS_DIR:-./secrets}/db_root_password` or set `DB_ROOT_PASSWORD` for the DB service. An existing volume initialized with an external password still needs its original credential. The DB creates `htzshop_reader` with only `SELECT` on `htzshop.products`. It shares the reader password with the product API via a separate volume. Set `DB_PASSWORD` for the DB service if you need to supply the reader password.

## Explicit import

Run the importer with Bash, Python 3.14.10 or a later 3.14 patch release, Docker Compose 2.33.1 or later and access to the running project. Wait for its DB service to become healthy first. [Running locally](docker-local.md)

```bash
./scripts/csv_importer.sh migration/catalog_no_prices.csv
```

The importer resolves a relative CSV path from your current directory. Compose runs from the importer's checkout and uses the current Docker context and Compose project settings. Supply the same Compose environment files and project name used at startup. For Docker Sandboxes, copy the CSV to a readable location in the sandbox and run the importer from the launcher’s checkout with Python and access to the inner Docker engine. [Docker Sandbox mode](docker-sandbox.md#docker-sandbox-mode)

## CSV mapping

The first record supplies the case-sensitive field names. The default names and their overrides are:

| CSV header | Override | Stored value |
| --- | --- | --- |
| `id` | `--id HEADER` | ASCII digits collected from the field, interpreted as an integer from 1 to 2,147,483,647. For example, `P0001` becomes `1`. |
| `name` | `--name HEADER` | Text up to 255 Unicode code points. |
| `description` | `--description HEADER` | Text up to 65,535 UTF-8 bytes. |
| `image_url` | `--image-url HEADER` or `--image_url HEADER` | Text up to 255 Unicode code points, stored as `image`. |
| `price` | `--price HEADER` | Integer from −8,388,608 to 8,388,607. An ASCII sign and surrounding whitespace are allowed. |
| `brand`, `category`, `subcategory` | Optional exact names | Text up to 255 Unicode code points each. |
| `attributes` | Optional exact name | Text up to 65,535 UTF-8 bytes. |

For example, to map two renamed headers and update existing products:

```bash
./scripts/csv_importer.sh --update --id productID --image-url 'Image URL' exports/products.csv
```

The importer reads a comma-delimited UTF-8 file with an optional byte order mark. It drops malformed UTF-8 bytes and preserves valid text, including quoted line breaks and surrounding spaces. Empty text fields are allowed. Additional named columns are ignored. Each data record must have the same number of fields as the header.

## Inserts, updates and recovery

The importer validates the full CSV before connecting. It creates `htzshop.products` if needed and checks the schema before writing. A header-only CSV still initializes and checks the schema. The container path uses the same root credential as startup and connects through the local socket.

By default, the importer inserts missing IDs and preserves existing products. With `--update`, it also replaces the name, price, image, description and any metadata with a corresponding header. An omitted metadata header preserves the stored value. An empty value under a present metadata header clears the field. When an ID occurs more than once in the file, the first record wins in the default mode and the last wins with `--update`.

| Exit status | Meaning and action |
| --- | --- |
| 0 | Commit confirmed. Standard output shows the number of validated data records, including repeated or existing IDs. |
| 2 | CLI or CSV validation failed. Use the error to correct the arguments, file, header or data record and rerun. |
| 1 | The importer could not launch or complete database work. Check the selected database, root credential or existing table as indicated by the error. A conflicting transaction may require retrying after other writes finish. |

A failed database statement rolls back the product writes in that run. The database and table created during initialization can remain. If the connection fails before the importer can confirm a commit, restore access and rerun the same CSV with the same options.

## Search enrichment

The products table stores optional `keywords` (up to 512 characters) and `english_description` (up to 1,024 characters). Both use `utf8mb4_unicode_ci` and default to `NULL`. Apply the schema before starting the updated product API or running the backfill. Existing products stay searchable during the backfill, including rows with neither field filled.

For an existing volume, schedule the schema upgrade during catalog maintenance. Back up the catalog and reserve disk space for a table copy. The upgrade permits reads during the copy, can block writes and takes exclusive metadata locks when updating the table definition. If the upgrade might exceed the 30-second startup schema deadline, apply it through the running DB service before restarting with the updated image:

```bash
docker compose exec -T db /srv/app/scripts/csv_importer_client.sh < migration/products.sql
```

Use the same checkout, Docker context and Compose project as the importer. Verify the two columns from an administrative session with:

```sql
SHOW FULL COLUMNS FROM htzshop.products
WHERE Field IN ('keywords', 'english_description');
```

Run `./scripts/optimize.sh` when the database is healthy. Use `./scripts/optimize.sh --parallel 4` to generate and write up to four products concurrently. The default is one at a time. Each worker uses its own database session, and all workers finish the current page before the next page is read. It uses Python 3.14.10 or a later 3.14 patch and Docker Compose 2.33.1 or later. The script uses `uv` to load the project root's `.env` when present. Exported settings take precedence. Set `OPENAI_COMPATIBLE_BASE_URL` to the provider's API root and `OPENAI_COMPATIBLE_MODEL` to the chosen model ID. Set `OPENAI_COMPATIBLE_API_KEY` if required. Use HTTPS by default. Unauthenticated loopback HTTP is supported, and `LLM_FORCE_HTTP=true` enables other HTTP endpoints. Each eligible row sends its name, description, brand, category, subcategory and attributes to the configured provider. Each call has a 30-second deadline and a 64 KiB response limit.

The backfill reads pages of up to 1,000 products with at least one missing field. It generates both proposed values outside write transactions. Each write fills only missing fields if the catalog text and prior enrichment still match the original read. Conflicts are eligible for a fresh read and generation on a later sweep. The command makes up to three sweeps and runs an eligibility check before reporting unresolved work. Rerun it after fixing an operational error or to retry eligible rows. Completed rows are skipped.

| Exit status | Meaning |
| --- | --- |
| 0 | Exhaustion confirmed. |
| 1 | Rows remain eligible or an operational error ended the run. |
| 2 | Usage or local provider configuration was invalid. |
| 130 | The operation was interrupted. |

Each write uses a single autocommit primary-key update with no row or metadata lock wait. The server update budget is 50 ms. The end-to-end acknowledgement interval for a confirmed write is a conservative bound on lock hold and includes client and server overhead. The runner reports confirmed intervals over 100 ms and gives elapsed time for writes with unconfirmed release. An interrupted or unconfirmed write can be resolved by rerunning the command, which rereads eligibility before generating or writing.

## Native MariaDB

Install MariaDB 12.3 and initialize and start it through your distribution's MariaDB service. Bind TCP to `127.0.0.1` on your chosen port and leave administrative access on the local socket. Configure a private MariaDB options file for the administrative client with a `[client]` group and the service's usual socket and administrative credentials. Use that file to run the same schema SQL:

```bash
mariadb --defaults-file="$DB_ADMIN_DEFAULTS_FILE" < migration/products.sql
./scripts/csv_importer.sh --host --defaults-file "$DB_ADMIN_DEFAULTS_FILE" migration/catalog_no_prices.csv
```

`--host` without `--defaults-file` uses the native client's usual defaults. In an administrative MariaDB session, create the loopback reader account with a private password and grant catalog reads:

```sql
CREATE USER 'htzshop_reader'@'127.0.0.1' IDENTIFIED BY '<reader password>';
GRANT SELECT ON htzshop.products TO 'htzshop_reader'@'127.0.0.1';
```

Configure the standalone product API with `DB_HOST=127.0.0.1`, the native `DB_PORT`, and the same reader password using `DB_PASSWORD_FILE` or `DB_PASSWORD`. [Product API settings](api.md)
