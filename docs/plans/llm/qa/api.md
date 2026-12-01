# Standalone product API QA

## Run

Run from the repository root. uv creates the locked project environment on first use.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src uv run --project src/product_api --locked python -m unittest discover -s tests/api -v
```

The locked suite passed all 71 tests on CPython 3.14.10 and FastAPI 0.165.0 using in-process ASGI requests. A loopback check with Uvicorn 0.55.0 verified that random lookup returned four products and equivalent scalar and array searches returned the same two products. Empty arrays returned 404, mixed-type arrays returned 400, arrays above 20 entries returned 422, and oversized request bodies returned 413. The server shut down cleanly.

| Type | Passed | Failed | Skipped | Notes |
| --- | ---: | ---: | ---: | --- |
| API | 36 | 0 | 0 | Both routes and all documented responses, controlled ASGI input, deadlines and cancellation. |
| Unit | 25 | 0 | 0 | Query decoding and filtering, repository behavior, product model and limits. |
| Performance | 7 | 0 | 0 | Application resource bounds using isolated calls, a controlled clock and repository stubs. |
| Regression | 1 | 0 | 0 | Fixed future SQL statements and parameter bindings match the approved design. |
| Sanity | 1 | 0 | 0 | Published ASGI entry point returns fixture products. |
| Syntax | 1 | 0 | 0 | Compilation of every Python module in the product API. |
| Browser automation | 0 | 0 | N/A | No browser flow in this standalone API. |
| Visual | 0 | 0 | N/A | No UI in scope. |
| **Total** | **71** | **0** | **0** | |

The existing shop syntax, query/config, query normalization and catalog source baseline passed 23 tests with no failures. Scratch-copy mutations caused the expected failures in all six applicable API test types. The scratch changes did not affect application code in the repository.

## Acceptance coverage

| Criterion | Evidence |
| --- | --- |
| AC1 | API, sanity and unit tests check the random endpoint and fixture, distinct IDs, four-result cap, one available result, and 404 for an empty fixture. |
| AC2 | API and unit tests check multilingual search, character preservation and removal through a repository spy, all-term matching, order, search cap, no matches and bypass on an empty filtered query. |
| AC3 | API tests check repository exceptions on both routes, invalid results, generic error text, matching HTTP and payload codes, the exact JSON envelope and four product fields with their required types, and no-store for dispatched response categories. |
| AC4 | Regression tests compare the fixed MySQL statements and the documented binding tuples with the design. The unit and ASGI suites run without a database. |
| AC5 | API and performance tests check request shape and headers, 256-character and 4096-byte boundaries, the 20-token burst and 10-per-second refill, eight admission slots, body and lookup deadlines, disconnect, cancellation, and capacity recovery. |
| AC6 | Syntax and sanity tests verify import and routing with FastAPI and fixture data. Loopback smoke verified the entry point with pinned Uvicorn 0.55.0. |
| AC7 | API tests verify one filtered lookup for an ordered multilingual array, the 20-entry and per-entry character limits, and 400, 422 and empty-query 404 envelopes without repository calls. Loopback checks confirm equivalent scalar and array results and verify the full body cap. |

## Bugs and outstanding verification

No application bugs surfaced and no fix rounds were needed in this stage. An ad hoc synchronous Starlette TestClient check hung in this environment and was stopped. The asynchronous ASGI and loopback checks of the same routes passed. The dedicated suite uses the design's standard-library ASGI driver.

MySQL execution, ranking and collation require the deferred database integration. Network-level traffic filtering, header deadlines before app dispatch and multi-process rate limits belong to deployment infrastructure. No live database, Docker instance, browser, LLM service or external system was used in the API suite.
