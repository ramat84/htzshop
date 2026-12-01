# Standalone product API design

## Source

[Approved API plan](../plans/api.md) and [API requirements](../../user/requirements/api.md). Requirement and acceptance IDs below refer to the approved plan.

## Overview

One FastAPI application with a request boundary, response formatter, and asynchronous repository interface. Each application instance owns a small immutable synthetic catalog and its admission state.

```mermaid
flowchart LR
    Client --> Routes[FastAPI product routes]
    Routes --> Guard[Admission, body limits and deadlines]
    Routes --> Repository[Product repository protocol]
    Repository --> Fixture[Read-only synthetic fixture]
    Routes --> Response[JSON envelope]
    Response --> Client
```

The route admits the call before reading its body. Search validates and filters the decoded query before looking up products. Random requests read an empty body and sample available products. The route bounds repository work, validates the bounded result, and formats the response. The MySQL interface is a documented future integration.

## Technology

| Choice | Version and rationale |
| --- | --- |
| CPython | **3.14.10**, the maintained interpreter already selected in the repository's [Docker design](docker.md). Its standard library provides async cancellation, monotonic timing, Unicode classification, JSON, sampling and unit testing. Sharing the existing pin avoids a second Python baseline. [Python release](https://www.python.org/downloads/release/python-31410/) |
| FastAPI | **0.165.0**, plain package, MIT. Use its typed routing, request and JSON response interfaces. Routing with Starlette or Flask would change the required framework. FastAPI's optional dependency bundles add features this service does not use. [FastAPI release metadata](https://pypi.org/project/fastapi/0.165.0/) |
| Uvicorn | **0.55.0**, plain package, BSD-3-Clause, for local standalone launching. Its base install provides an ASGI runner without optional accelerator dependencies. In-process ASGI calls cover automated validation. [Uvicorn release metadata](https://pypi.org/project/uvicorn/0.55.0/) |
| Synthetic repository | Immutable in-memory records using the pinned interpreter. Files and drivers are unnecessary for the selected fixture. Search behavior is intentionally simple and deterministic. |
| SQL target | **MySQL 8.4 LTS** syntax for the future prepared-query contract. Use the database's native indexed full-text search. The adapter, driver, server version pin and migration belong to database integration. [MySQL full-text manual](https://dev.mysql.com/doc/refman/8.4/en/fulltext-natural-language.html) |

Pin Python and the direct dependencies in the API project. Commit the uv lockfile so local runs resolve to the same dependency versions.

## Structure

| Path | Responsibility |
| --- | --- |
| `src/product_api/__init__.py` | Package marker. |
| `src/product_api/app.py` | App factory, two FastAPI routes and shared route orchestration. |
| `src/product_api/contracts.py` | Immutable product and limits types, error categories and JSON envelope construction. |
| `src/product_api/request_guard.py` | Admission, bounded body reads, and deadline and cancellation handling. |
| `src/product_api/query.py` | Decode and validate search JSON and filter the query. |
| `src/product_api/repository.py` | Asynchronous product lookup protocol. |
| `src/product_api/fixture.py` | Immutable synthetic records and fixture repository. |
| `src/product_api/pyproject.toml` | uv project metadata and direct dependency pins. |
| `src/product_api/uv.lock` | Resolved dependency versions and artifact hashes. |
| `src/product_api/.python-version` | Exact Python version selected by uv. |
| `src/product_api/serve.sh` | Select a local Uvicorn launch mode through the locked uv project. |
| `docs/code/api.md` | Local launch, endpoint and error reference, limits and future prepared-query contract. |

The test-writer owns the future `tests/api/` suite. No existing application entry point needs a change.

## HTTP contract

| Method and path | Request | Successful response |
| --- | --- | --- |
| `GET /api/products/random` | Empty body, no request parameters | Up to 4 distinct products, sampled uniformly without replacement. A sequence can recur. |
| `POST /api/products/search` | UTF-8 JSON object with exactly one field, `q`, a string or an array of up to 20 strings, each of at most 256 Unicode code points | Up to 10 matching products. |

Both routes use exact paths with slash redirects disabled. The routes take their inputs from the body where specified and have no query-string parameters. Disable FastAPI's OpenAPI and documentation HTTP routes for this standalone app. Client documentation lives in `docs/code/api.md`. The table defines responses for calls dispatched to the two routes. Other paths and methods use framework routing errors.

Every response from a dispatched API route uses `application/json` and `Cache-Control: no-store`. The JSON object has exactly `status_code` (integer equal to HTTP status), `status_text` (fixed string below) and `results` (array of objects with exactly integer `id`, string `name`, integer `price`, and string `image_url`). Every error has `results: []`.

| HTTP | `status_text` | Condition |
| --- | --- | --- |
| 200 | Found. Products matched the request. | Repository returned products. |
| 400 | Bad Request. Check the request body or headers. | Invalid JSON, UTF-8, request shape, length header, or unexpected GET body. |
| 404 | Not Found. No products matched the request. | Empty sample, unmatched query or empty filtered query. |
| 408 | Request Timeout. The request body did not finish in time. | Absolute body deadline elapsed. |
| 413 | Content Too Large. The request body exceeds the size limit. | Search body exceeds the declared or measured byte limit. |
| 415 | Unsupported Media Type. Send UTF-8 JSON. | Search media type or content encoding is unsupported. |
| 422 | Unprocessable Content. The search query is too long. | A string exceeds the character limit or an array has more than 20 entries. |
| 429 | Too Many Requests. Wait before trying again. | Rate budget exhausted, with integer `Retry-After`. |
| 500 | Server error. Product lookup could not be completed. | Repository timeout, exception, invalid result or other unexpected route error. |
| 503 | Service Unavailable. Try again shortly. | All processing slots are occupied, with `Retry-After: 1`. |

## Components

### Application and contracts

- `create_app(repository: ProductRepository | None = None, limits: ApiLimits | None = None, *, clock: Callable[[], float] = time.monotonic) -> FastAPI` creates independent admission state and uses the default fixture only when the repository is `None`. `app: FastAPI` is the local ASGI entry point.
- The async endpoints are `random_products(request: Request) -> JSONResponse` and `search_products(request: Request) -> JSONResponse`. They share `handle_lookup(request: Request, *, search: bool) -> JSONResponse` inside the app factory to use its own repository and guard. Acquire admission, validate headers and body, decode and filter search when applicable, run repository work if needed, then serialize and return. Catch documented rejections and the explicit disconnect signal separately. Catch unexpected `Exception` once at the route boundary, log a fixed diagnostic category, and return the generic 500. Let task cancellation propagate.
- `Product` is a frozen dataclass with `id: int`, `name: str`, `price: int`, and `image_url: str`. IDs are unique. Names and image URLs are nonblank and UTF-8 encodable, with limits of 200 and 2048 Unicode code points respectively. Check repository results before serialization. Require a tuple conforming to the repository contract, within the requested limit, with valid fields and unique IDs. An invalid result becomes a 500.
- `ApiRejection` carries a documented HTTP status and optional integer `retry_after`. `ClientDisconnected` signals a caller that can no longer receive a response. Map a detected disconnect to an internal 408 envelope if framework response machinery still runs, with no guarantee of delivery to a disconnected client. Disconnect must never be counted as a 500.
- `api_response(status_code: int, results: tuple[Product, ...] = (), *, retry_after: int | None = None) -> JSONResponse` supplies the exact text, headers and fields. For admitted calls, catch and format route outcomes inside the admission context so serialization is part of bounded work. Catch admission rejections outside that context.
- `ApiLimits` is a frozen dataclass containing the fields and defaults below. Inject limits and clock for deterministic validation. Accept positive bounds and finite positive durations and refill rate. Allow a smaller random or search cap for tests, up to the documented maximum. No runtime environment keys or secrets.

| Setting | Default |
| --- | ---: |
| `max_body_bytes` | 4096 |
| `max_query_chars` | 256 |
| `random_limit` | 4 |
| `search_limit` | 10 |
| `max_in_flight` | 8 |
| `rate_capacity` | 20 requests |
| `rate_per_second` | 10 requests per second |
| `body_timeout_seconds` | 2.0 |
| `repository_timeout_seconds` | 0.5 |

### Request guard

- `RequestGuard(limits: ApiLimits, clock: Callable[[], float])` owns the shared token balance, last refill time and in-flight count. `admission() -> AbstractAsyncContextManager[None]` checks the token bucket, then slot availability. Refill from elapsed monotonic time up to capacity. A full bucket is available on startup. Reject depleted tokens with 429 and `Retry-After` equal to seconds to the next token rounded up, minimum one. Reject exhausted slots with 503 before consuming a token. Deduct a token on slot acquisition even if validation later fails. The event-loop admission mutation has no await and the context releases the slot once in a `finally` block. No queue or per-client map.
- `read_body(request: Request, *, search: bool) -> bytes` is async. Validate the media type and declared length before awaiting the first body event. Accept search media type `application/json` case-insensitively with no parameter or a single `charset=utf-8` parameter, accepting normal case, quotes and whitespace in that parameter. Accept absent or `identity` content encoding. Require at most one expected header of each type and reject unsupported media or encoding with 415. Accept an optional single `Content-Length` consisting of ASCII digits. Compare its normalized digit count to the limit before integer conversion. Return 400 for malformed length or mismatch with actual bytes. Return 413 for a search length over the byte limit and 400 for a nonzero GET length. Treat absent length as unknown, and compare against the actual byte count when present. Require a zero-byte GET body even when length is absent.
- Read ASGI body events through `request.receive` under one absolute deadline, including the first event. Count actual bytes for each event before appending to the buffer, then require the last event before returning. Exceeding the search cap returns 413 immediately, a nonempty GET body returns 400, and a disconnect before completion raises `ClientDisconnected`. Do not drain rejected bodies. ASGI supplies dechunked bytes and a disconnect event. [ASGI HTTP specification](https://asgi.readthedocs.io/en/latest/specs/www.html)
- `run_lookup(request: Request, lookup: Callable[[], Awaitable[tuple[Product, ...]]]) -> tuple[Product, ...]` is async. After body completion, run the repository coroutine and a watcher of `request.receive` concurrently. The watcher waits for disconnect. Wait for the first completion under the repository deadline, giving a concurrent disconnect priority. On timeout raise a server error. In `finally` cancel and await pending children, also retrieving any completed child outcome, before releasing admission. The repository must cooperate with cancellation and complete cleanup promptly. This contract prevents detached work from surviving a returned 500 or parent cancellation.

### Query and repository

- `decode_query(body: bytes, *, max_chars: int) -> str` explicitly decodes strict UTF-8 and parses JSON with the standard library. Reject duplicate object keys, nonstandard numeric constants, malformed or too deeply nested input, unpaired surrogates, a top-level value other than an object, extra or missing keys, and a `q` value other than a string or array of strings with 400. Check each decoded string length and the array size before filtering and return 422 when over either limit. Join array entries with one ASCII space to produce one lookup query. An empty array decodes to an empty string.
- `filter_query(query: str) -> str` retains each code point for which Python `str.isalpha()` is true, the literal digits `0` through `9`, or U+0020. Preserve order, spelling and all retained spaces. No transliteration, normalization, or separators inserted for removed characters. If the result is empty or contains only U+0020, return 404 before calling the repository.
- `ProductRepository` is a typed protocol with async methods `sample(*, limit: int) -> tuple[Product, ...]` and `search(query: str, *, limit: int) -> tuple[Product, ...]`. Route code supplies a validated positive integer limit and search supplies a nonblank filtered query. Methods return at most `limit` unique products and raise an exception on failure. Implementations must avoid blocking the event loop, bound their own work, propagate task cancellation and close resources promptly.
- `FixtureProductRepository(products: tuple[Product, ...] = SYNTHETIC_PRODUCTS)` implements the protocol. Reject invalid or duplicate records at construction. Sample `min(limit, count)` rows without replacement using `random.sample`. For search, split the query on ASCII spaces, discard empty pieces and case-fold each term. Include a row only if every term is a substring of its case-folded name. Use ascending numeric ID order and stop at `limit`. Sorting and case-folded names may be computed at construction.

## Data model and access

The fixture is read-only and process local. Use these six synthetic products, with image URLs copied from corresponding products in CSV rows `P0009`, `P0162`, `P0201`, `P0357`, `P0145`, and `P0066`:

| `id` | `name` | `price` | `image_url` |
| --- | --- | --- | --- |
| 1 | קומקום Kettle Teal 2 | 129 | `https://placehold.co/600x600/f4f4f5/27272a/png?text=Electric%20Kettle` |
| 2 | קומקום Kettle Coral 3 | 139 | `https://placehold.co/600x600/f4f4f5/27272a/png?text=Electric%20Kettle` |
| 3 | Aurora Vacuum 4 | 249 | `https://placehold.co/600x600/f4f4f5/27272a/png?text=cordless%20vacuum` |
| 4 | מנורת Atlas | 89 | `https://placehold.co/600x600/f4f4f5/27272a/png?text=desk%20lamp` |
| 5 | Élan Travel Mug | 59 | `https://placehold.co/600x600/f4f4f5/27272a/png?text=Travel%20Mug` |
| 6 | Orbit Mixing Bowl | 49 | `https://placehold.co/600x600/f4f4f5/27272a/png?text=Salad%20Bowl` |

The downstream database contract uses a single logical `products` collection. Its required projection is `id` (integer primary key), `name` (nonnull UTF-8 product name), `price` (nonnull integer), and `image_url` (nonnull UTF-8 string). The natural-language access path requires a `FULLTEXT(name)` index on an InnoDB table using `utf8mb4`. Search has no relationships, writes, or cache. The table, index, collation validation and migrations are deferred.

### Future prepared-query contract

The prepared statement text and positional parameters are fixed. `?` denotes a server-side parameter marker. The eventual driver must use its actual prepared-statement execution API. Use the same filtered query value for both search placeholders and bind the positive integer limit. [MySQL prepared statements](https://dev.mysql.com/doc/refman/8.4/en/sql-prepared-statements.html) [Connector/Python prepared cursor semantics](https://dev.mysql.com/doc/connector-python/en/connector-python-api-mysqlcursorprepared.html)

```sql
SELECT id, name, price, image_url
FROM products
ORDER BY RAND()
LIMIT ?
```

Random parameters are `(limit,)`. Uniqueness follows from the primary key.

```sql
SELECT id, name, price, image_url
FROM products
WHERE MATCH(name) AGAINST (? IN NATURAL LANGUAGE MODE) > 0
ORDER BY MATCH(name) AGAINST (? IN NATURAL LANGUAGE MODE) DESC, id ASC
LIMIT ?
```

Search parameters are `(filtered_query, filtered_query, limit)`. Use `utf8mb4` text parameters. Application limits and cancellation obligations carry through to the adapter. Check performance and the language corpus before rollout because indexed matching, term size, stopwords and collation affect which rows match. Fixture ordering and substring behavior are defined independently of MySQL ranking.

## Security and operations

- Both routes are public, read-only catalog lookups. The API has no credentials, auth state, cross-origin middleware, or outgoing requests. Treat headers and body as untrusted and accept only the request contract. Apply admission and byte limits before JSON parsing, and query bounds before filtering or repository access.
- Serialize results as JSON with application-owned field names. Return fixed errors and omit user data, addresses, raw headers, raw exception text and stack traces from application logs. Log route and fixed failure category at error level for unexpected exceptions and repository deadlines. The response codes and error log categories support standalone diagnostics.
- Local launch is a single process using the package entry point. The app limits processing from FastAPI dispatch through response construction. Production infrastructure must address connection admission, header deadlines, transit and response backpressure, TLS, public traffic filtering, and coordinated rate limits across worker processes. The Docker design's website API runtime currently assumes PHP, so container integration must resolve the runtime mismatch separately.
- Live SQL, schema deployment, Docker, Python server configuration, browser integration, LLM integration and project catalog dependencies are outside this design.

## Tasks and traceability

| Task | Files | Coverage | Verification |
| --- | --- | --- | --- |
| T1. Define types and implement fixture lookup | `__init__.py`, `contracts.py`, `repository.py`, `fixture.py` | R1, R2, R3, R6 and AC1, AC2 | Import modules and use controlled async fixture calls to check stable keyword order, result cap, unique sample IDs and empty fixture behavior. |
| T2. Implement query parsing and filtering | `query.py` | R2, R5 and AC2, AC5, AC7 | Check scalar and array shape, term count and length, mixed-language filtering, and empty filtered output. |
| T3. Implement admission, body and lookup deadlines | `request_guard.py` | R3, R5, R6 and AC5 | Drive with local ASGI events and cooperative async stubs. Check fixed rate, burst and slot bounds, timeout, disconnect and reuse of capacity. |
| T4. Wire the app and runtime dependencies | `app.py`, `pyproject.toml`, `uv.lock`, `.python-version` | R1, R2, R3, R4, R5, R6 and AC1, AC2, AC3, AC5, AC6, AC7 | Call both routed methods in process. Check status, headers, envelope, repository calls and generic errors. Verify the package entry point by launching locally and making a loopback smoke call. |
| T5. Document standalone operations and SQL | `src/product_api/serve.sh`, `docs/code/api.md` | R2, R4, R5, R6 and AC4, AC5, AC6 | Inspect SQL text, placeholder counts and bindings. Verify the documented launch commands and review the change set for scope. |

## Test notes

From the repository root, launch with `./src/product_api/serve.sh dev`, `./src/product_api/serve.sh integration`, or `./src/product_api/serve.sh production`. See the API run instructions for port and reload settings. For syntax, run `uv run --project src/product_api --locked python -m py_compile src/product_api/*.py`. Run the suite with `PYTHONPATH=src uv run --project src/product_api --locked python -m unittest discover -s tests/api -v`. Use standard-library `IsolatedAsyncioTestCase` and an in-process ASGI driver with controlled receive events, captured sends and synthetic repositories. The local smoke call uses loopback. The automated suite requires no sockets.

- **AC1 and AC2** cover full route-to-fixture calls, bounded distinct sampling without assumptions about specific draws, filter order and allowed characters, stable fixture ordering and a repository spy confirming that an empty filtered query bypasses lookup. Use a larger injected fixture to check the search cap and the default fixture to check ordinary cases.
- **AC3** checks failure mapping on each endpoint and `no-store` on success, empty, failure and rejection envelopes. Check HTTP and payload codes agree and all errors have an empty array.
- **AC4** inspects the fixed SQL and bindings only. No test runs live SQL.
- **AC5** uses isolated tests for content type, shape, size, simulated delayed body delivery, synthetic repository deadlines, rate refill, slot exhaustion, client disconnect and cancellation. Use an injected monotonic clock for the rate bucket, events to coordinate concurrent calls, and short configured deadlines with scheduling tolerance. Assert a valid follow-up can acquire released capacity. Test against the app only.
- **AC6** checks the launch command, direct dependency pins, and the change set for the standalone boundary.
- **AC7** submits mixed-language array entries and checks that the repository receives one filtered, space-separated query in input order. Verify that 20 entries and 256 code points per entry are accepted within the body cap, exceeding either limit returns 422, a non-string entry returns 400, and empty or fully filtered arrays return 404. Assert that failures and empty queries skip the repository.
- Resource acceptance targets are at most 8 in-flight admitted calls, a 20-request bucket replenishing 10 tokens per second, 4096 buffered request bytes per active body, and 4 random or 10 search results. The application deadlines are 2 seconds for the complete body and 0.5 seconds for repository work, with cooperative cleanup. No wall-clock production throughput target is specified.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A global process-local rate budget admits no fairness across callers and resets on restart. | Keep it bounded and independent of caller headers. Require public traffic filtering and coordinated budgets when deploying. |
| A repository that blocks or ignores cancellation defeats cooperative deadlines. | Keep fixture work small and synchronous within its coroutine. Require a cancellable adapter and bounded backend operations before integration. |
| Fixture results differ from full-text results, especially for multilingual terms. | Keep the contract explicit and verify collation, tokenization and ranking with representative records at database integration. |
| `ORDER BY RAND()` can scan and sort catalog rows. | Measure the query plan and latency against the real catalog before connecting it. |
