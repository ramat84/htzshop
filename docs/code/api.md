# Standalone product API

From the repository root, run `./src/product_api/serve.sh <environment>` with exactly one of the following values. On first use, uv creates the project environment from the lockfile.

| Environment | Command | Local address | Behavior |
| --- | --- | --- | --- |
| Development | `./src/product_api/serve.sh dev` | `127.0.0.1:8000` | Reloads when API source files change. |
| Integration | `./src/product_api/serve.sh integration` | `127.0.0.1:8001` | Runs without reload on a separate test port. |
| Production | `./src/product_api/serve.sh production` | `127.0.0.1:8000` | Runs without reload or access logging, on loopback for a local reverse proxy. |

All three modes serve the same six synthetic products using a single worker so admission limits apply to the entire process. In another terminal, check both endpoints. Use port 8001 for integration mode.

```sh
curl --fail http://127.0.0.1:8000/api/products/random
curl --fail -H 'Content-Type: application/json' \
  --data '{"q":"קומקום Kettle"}' http://127.0.0.1:8000/api/products/search
```

## Endpoints

| Method and path | Request | Results |
| --- | --- | --- |
| `GET /api/products/random` | Empty body | Up to four distinct products sampled uniformly without replacement. The same sequence can recur. |
| `POST /api/products/search` | UTF-8 JSON object with a single field `q`, either a string or an array of up to 20 strings | Up to ten matching products. |

Use the exact paths shown. The routes have no URL parameters. For search, send `application/json` with optional `charset=utf-8`. Content encoding may be omitted or set to `identity`. If present, send one `Content-Length` header containing ASCII digits that match the byte count.

Each search string accepts up to 256 decoded Unicode code points. The 4096-byte request body limit applies to the full JSON payload. Array entries are joined with a space and searched together in one lookup. An empty array or an input with no terms after filtering returns 404. It keeps letters as defined by Python's `str.isalpha()`, ASCII digits, and ASCII spaces, in their original order. The fixture splits the filtered value on ASCII spaces, discards empty terms and matches every term case-insensitively as a substring of the product name. Results are ordered by ascending ID.

Dispatched calls return `application/json` with `Cache-Control: no-store`. The body contains `status_code`, matching the HTTP status, `status_text` and the `results` array. Each product has four fields: integer `id`, string `name`, integer `price`, and string `image_url`. Fixture prices are synthetic values, and fixture image URLs are copied verbatim from corresponding products in the catalog CSV. Errors return an empty array.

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

Each app instance starts with a 20-request budget and refills ten tokens per second. Admission checks the rate budget before checking the eight processing slots. A request consumes one token after it acquires a slot, including when later validation fails. Requests wait up to two seconds for the complete body. Search buffers up to 4096 bytes. The repository has 0.5 seconds to finish and must cooperate with cancellation and finish cleanup promptly.

`create_app(repository=..., limits=..., clock=...)` supports an isolated repository, limits and rate clock for local validation. A repository implements asynchronous `sample(limit=...)` and `search(query, limit=...)`, returning a tuple of up to the requested number of products with unique IDs. IDs and prices are integers. Names and image URLs are nonblank and encode as UTF-8. Names are limited to 200 Unicode code points and image URLs to 2048. Unexpected route failures and repository deadlines log the route and a fixed diagnostic category.

```sh
uv run --project src/product_api --locked python -m py_compile src/product_api/*.py
PYTHONPATH=src uv run --project src/product_api --locked python -m unittest discover -s tests/api -v
```

## Future MySQL prepared statements

The MySQL 8.4 adapter will project `id`, `name`, `price`, and `image_url` from an InnoDB `products` table with a unique primary key, a nonnull `utf8mb4` name and a `FULLTEXT(name)` index. The adapter must use the driver's prepared-statement API and map the result to the API field constraints.

```sql
SELECT id, name, price, image_url
FROM products
ORDER BY RAND()
LIMIT ?
```

Bind `(limit,)`, with the positive integer limit.

```sql
SELECT id, name, price, image_url
FROM products
WHERE MATCH(name) AGAINST (? IN NATURAL LANGUAGE MODE) > 0
ORDER BY MATCH(name) AGAINST (? IN NATURAL LANGUAGE MODE) DESC, id ASC
LIMIT ?
```

Bind `(filtered_query, filtered_query, limit)`, using `utf8mb4` for the two identical text arguments and an integer for the limit. The deployed adapter needs the same bounds and cancellation behavior. Check the query plans, collation and matching on the intended catalog during database integration.
