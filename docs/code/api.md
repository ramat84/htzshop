# Standalone product API

From the repository root, run `./src/product_api/serve.sh <environment>` with exactly one of the following values. On first use, uv creates the project environment from the lockfile.

| Environment | Command | Local address | Behavior |
| --- | --- | --- | --- |
| Development | `./src/product_api/serve.sh dev` | `127.0.0.1:8000` | Reloads when API source files change. |
| Integration | `./src/product_api/serve.sh integration` | `127.0.0.1:8001` | Runs without reload on a separate test port. |
| Production | `./src/product_api/serve.sh production` | `127.0.0.1:8000` | Runs without reload or access logging, on loopback for a local reverse proxy. |

All three modes use one worker and read the MariaDB catalog. Initialize the database and read-only account before running the API. [Database setup](db.md)

The launcher loads the root `.env` via uv when present. Process environment values take precedence over values from that file.

| Setting | Default | Purpose |
| --- | --- | --- |
| `DB_HOST` | `127.0.0.1` | MariaDB TCP host. |
| `DB_PORT` | `3306` | MariaDB TCP port. |
| `DB_USER` | `htzshop_reader` | Account with SELECT on `htzshop.products`. |
| `DB_PASSWORD` | Unset | Explicit password, preferred over the password file. |
| `DB_PASSWORD_FILE` | Unset | Path to a UTF-8 file containing the reader password, with an optional trailing newline. |

In another terminal, check the endpoints. Use port 8001 for integration mode. The search example requires matching catalog data.

```sh
curl --fail http://127.0.0.1:8000/healthz
curl --fail http://127.0.0.1:8000/api/products/random
curl --fail -H 'Content-Type: application/json' \
  --data '{"q":"קומקום Kettle"}' http://127.0.0.1:8000/api/products/search
```

## Endpoints

| Method and path | Request | Results |
| --- | --- | --- |
| `GET /api/products/random` | Empty body | Up to four distinct products sampled uniformly without replacement. The same sequence can recur. |
| `POST /api/products/search` | UTF-8 JSON object with a single field `q`, either a string or an array of up to 20 strings | Up to ten matching products. |
| `GET /healthz` | Empty body | Internal readiness probe. Returns `{"status":"ok"}` with 200 after a bounded read of the real table, even when empty. Read failure returns `{"status":"unavailable"}` with 503. |

Use the exact paths shown. The routes have no URL parameters. For search, send `application/json` with optional `charset=utf-8`. Content encoding may be omitted or set to `identity`. If present, send one `Content-Length` header containing ASCII digits that match the byte count.

Each search string accepts up to 256 decoded Unicode code points. The 4096-byte request body limit applies to the full JSON payload. Array entries are joined with a space and searched together in one lookup. An empty array or an input with no terms after filtering returns 404. Filtering keeps letters as defined by Python's `str.isalpha()`, ASCII digits and ASCII spaces in their original order. The SQL search requires every distinct term to match as a literal substring in the name, description, brand, category, subcategory, attributes, stored keywords or stored English description under `utf8mb4_unicode_ci`. Results rank a name equal to the normalized phrase first, names matching every term next, then matches across the other fields. Equal ranks are ordered by ascending ID.

Catalog responses return `application/json` with `Cache-Control: no-store`. The body contains `status_code`, matching the HTTP status, `status_text` and the `results` array. Each product has integer `id` and `price` and string `name` and `image_url`. The API displays up to 200 Unicode code points of the stored name and uses the string ID when that display name is blank. A blank stored image becomes `/product-image-placeholder`, which the shop displays using its placeholder treatment. Errors return an empty array.

Internal search callers may send `X-HTZShop-Retrieval: 1` to receive `description` (up to 200 code points), `brand`, `category` and `subcategory` (up to 60 each), and `attributes` (up to 160). MariaDB searches the full stored fields.

| HTTP | `status_text` | Condition |
| --- | --- | --- |
| 200 | Found. Products matched the request. | At least one result |
| 400 | Bad Request. Check the request body or headers. | Invalid body, length header or unexpected GET body |
| 404 | Not Found. No products matched the request. | No matches, empty sample or empty filtered query |
| 408 | Request Timeout. The request body did not finish in time. | Body deadline elapsed |
| 413 | Content Too Large. The request body exceeds the size limit. | Search body exceeds the declared or measured limit |
| 415 | Unsupported Media Type. Send UTF-8 JSON. | Unsupported search media type or content encoding |
| 422 | Unprocessable Content. The search query is too long. | A search string exceeds the character limit or the array has more than 20 entries |
| 429 | Too Many Requests. Wait before trying again. | Rate budget exhausted, with `Retry-After` set to whole seconds until another token is available, rounded up |
| 500 | Server error. Product lookup could not be completed. | Lookup failed, exceeded its deadline or returned invalid results |
| 503 | Service Unavailable. Try again shortly. | All slots are occupied, with `Retry-After: 1` |

A disconnected client may receive no response. Unmatched routes and methods use framework errors.

## Limits

Each app instance starts with a 20-request budget and refills ten tokens per second. Catalog admission checks the rate budget before checking the eight processing slots. A catalog request consumes one token after it acquires a slot, including when later validation fails. Readiness uses the same slots without consuming a token. Requests wait up to two seconds for the complete body. Search buffers up to 4096 bytes. The repository has 0.5 seconds to finish and must cooperate with cancellation and finish cleanup promptly.

`create_app(repository=..., limits=..., clock=...)` supports an isolated repository, limits and rate clock for local validation. A repository implements asynchronous `sample(limit=...)` and `search(query, limit=...)`, returning a tuple of up to the requested number of products with unique IDs. IDs and prices are integers. Names and image URLs are nonblank and encode as UTF-8. Names are limited to 200 Unicode code points and image URLs to 2048. Unexpected route failures and repository deadlines log the route and a fixed diagnostic category.

```sh
uv run --project src/product_api --locked python -m py_compile src/product_api/*.py
PYTHONPATH=src uv run --project src/product_api --locked python -m unittest discover -s tests/api -v
```

Each lookup opens and closes its own async MariaDB connection. The server statement limit defaults to 250 milliseconds, within the API's 500-millisecond repository deadline. The repository binds the phrase, JSON term list and response limit through prepared statements.
