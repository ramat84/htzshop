# Product database and CSV import

Run the importer from a shell with Bash, Python 3.14.10 or a later 3.14 patch release, Docker Compose 2.33.1 or later, and access to the engine where the project's `db` service is running. Follow the local startup instructions and wait for the database to become healthy. [Running locally](docker-local.md)

From the repository root, import the supplied catalog. For a stack started in dev mode, pass the same Compose environment files used at startup:

```bash
COMPOSE_ENV_FILES=docker/modes/dev.env ./scripts/csv_importer.sh migration/catalog_no_prices.csv
```

If startup also used `.env`, set `COMPOSE_ENV_FILES=.env,docker/modes/dev.env`. Outside dev mode, supply the same environment as startup and omit the dev file. The importer resolves a relative CSV path from your current directory. Compose runs from the importer's checkout and uses the current Docker context and Compose project settings. If the stack uses a custom project name, set `COMPOSE_PROJECT_NAME` to match. For Docker Sandboxes, make the importer checkout and CSV available in a shell inside the sandbox with Python and access to the inner Docker engine. [Docker Sandbox mode](docker-sandbox.md#docker-sandbox-mode)

## CSV mapping

The first record supplies the case-sensitive field names. The default names and their overrides are:

| CSV header | Override | Stored value |
| --- | --- | --- |
| `id` | `--id HEADER` | ASCII digits collected from the field, interpreted as an integer from 1 to 2,147,483,647. For example, `P0001` becomes `1`. |
| `name` | `--name HEADER` | Text up to 255 Unicode code points. |
| `description` | `--description HEADER` | Text up to 65,535 UTF-8 bytes. |
| `image_url` | `--image-url HEADER` or `--image_url HEADER` | Text up to 255 Unicode code points, stored as `image`. |
| `price` | `--price HEADER` | Integer from −8,388,608 to 8,388,607. An ASCII sign and surrounding whitespace are allowed. |

For example, to map two renamed headers and update existing products:

```bash
./scripts/csv_importer.sh --update --id productID --image-url 'Image URL' exports/products.csv
```

The importer reads a comma-delimited UTF-8 file with an optional byte order mark. It drops malformed UTF-8 bytes and preserves valid text, including quoted line breaks and surrounding spaces. Empty text fields are allowed. Additional named columns are ignored. Each data record must have the same number of fields as the header.

## Inserts, updates and recovery

The importer validates the full CSV before connecting. It creates `htzshop.products` if needed and checks the schema before writing. A header-only CSV still initializes and checks the schema. MariaDB root authentication uses the running container's mounted secret and local socket. The database service has no published host port.

By default, the importer inserts missing IDs and preserves existing products. With `--update`, it also replaces the name, price, image and description of each existing ID. When an ID occurs more than once in the file, the first record wins in the default mode and the last wins with `--update`.

| Exit status | Meaning and action |
| --- | --- |
| 0 | Commit confirmed. Standard output shows the number of validated data records, including repeated or existing IDs. |
| 2 | CLI or CSV validation failed. Use the error to correct the arguments, file, header or data record and rerun. |
| 1 | The importer could not launch or complete database work. Check the selected Compose project and its `db` service, mounted root secret, or existing table as indicated by the error. A conflicting transaction may require retrying after other writes finish. |

A failed database statement rolls back the product writes in that run. The database and table created during initialization can remain. If the connection fails before the importer can confirm a commit, restore access and rerun the same CSV with the same options.

## Local verification

Use a disposable Compose project with a fresh database volume and a synthetic root secret. Run the supplied catalog command and check that it reports `1000`. In the disposable service, inspect `SHOW CREATE TABLE htzshop.products` for the ID primary key, `utf8mb4` text and separate full-text indexes on `name` and `description`. Compare the rows ordered by ID with the CSV, mapping `image_url` to `image`. Run `docker compose config --format json` with the same project settings and check that `services.db` has no published ports.
