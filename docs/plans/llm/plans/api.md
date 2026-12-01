# Standalone product API plan

## Sources and intent

The [API requirement](../../user/requirements/api.md) calls for a standalone service that lets clients retrieve random catalog products or search by keywords. The [LLM API requirement](../../user/requirements/llm-api.md) identifies a future caller of the search endpoint. The [product overview](../../user/product.md) provides catalog context and secret handling rules. Search clients can send a free-text query or submit multiple terms together in one request.

## Scope

Build a Python application with FastAPI routes, a small synthetic product fixture for standalone validation, and a product repository contract. Specify the prepared queries for a future MySQL adapter. Defer live database connections and schema changes, Python server configuration, Docker and API containers, website integration, and the LLM API. Keep credentials out of the repository.

## Requirements

| ID | Requirement |
| --- | --- |
| R1 | Expose `GET /api/products/random`. Return a bounded random sample from the available products, without duplicate products within a response. A repeated request may legitimately return some or all of the same products. |
| R2 | Expose `POST /api/products/search` with `q` as a JSON string or array of up to 20 strings. Join array entries with a single ASCII space and run one lookup for the combined query. Keep Unicode alphabetic characters, ASCII digits 0–9 and ASCII space only in the value passed to search. An empty array or a query that becomes empty or space-only returns an empty result without consulting the repository. Fixture search supports case-insensitive keyword matching. Specify MySQL full-text search for the future adapter. |
| R3 | Use a JSON object with numeric `status_code` matching the HTTP status, `status_text` containing the named title and a short useful explanation, and an array `results` whose entries contain integer `id` and `price` and string `name` and `image_url`. Return 200 Found for nonempty results, 404 Not Found for empty results and 500 Server error for unexpected processing errors. The 404 and 500 responses contain an empty array. Server errors are generic and reveal no internals. |
| R4 | Disable caching on both endpoints, including errors. Keep SQL statements fixed and pass every caller-influenced value as a bound parameter in the documented prepared-query contract. No live SQL runs in this scope. |
| R5 | Validate the request shape and content type. Return 400 for a missing `q`, an invalid type, or a non-string array entry. Return 422 for a string over 256 decoded code points or an array over 20 entries. Enforce the 4096-byte request cap and bound returned data and concurrent work. Apply application-level rate limiting and a deadline to incomplete request bodies and repository work. Use predictable JSON errors and empty results for rejected requests. Release request capacity after completion, timeout or cancellation. |
| R6 | Verify the service with a small synthetic fixture and controlled repository substitutes for failure cases. Do not use the project catalog CSV, a real database, Docker, website, LLM service or external targets in API validation. |

## Decisions

- The user chose a small test fixture in place of runtime catalog data. A CSV source would exercise real records but add a data dependency. An unavailable-only service would leave successful standalone calls untestable.
- Combine array entries into one search. This preserves one result set, one result cap, and one repository deadline per request. Separate searches would preserve per-entry results but require a merge policy and more repository work.
- Fixture prices are synthetic. Fixture image URLs are copied verbatim from corresponding products in the catalog CSV.
- The API requirement explicitly chooses Python and FastAPI. The earlier Docker plan assumes PHP for the API container. Container integration will need to address that discrepancy in its own scope.

## Assumptions

- Clients send `q` in a JSON body. Reuse the existing 256-code-point limit per string and 4096-byte limit for the whole body. The body limit can reject a request even when each entry fits.
- The specified 200, 404 and 500 statuses apply to lookup outcomes. Validation and protective rejections use the same response envelope and their documented HTTP statuses.

## Risks

- Joining terms does not imply per-entry ranking or separate result sets. Verify the combined query at the repository boundary and validate ranking during database integration.
- A synthetic fixture can verify the endpoint contract but cannot establish MySQL ranking, collation or runtime behavior. Verify the SQL binding contract here and record live verification as deferred.
- Application limits apply after FastAPI receives a request. Distributed traffic filtering, bandwidth saturation and stalled connections or headers before request dispatch require infrastructure controls. Multi-worker enforcement likewise needs shared infrastructure. Record these release dependencies.

## Acceptance criteria

| ID | Given, when, then | Covers |
| --- | --- | --- |
| AC1 | Given the synthetic fixture, calling the random endpoint returns a 200 envelope containing a bounded sample of fixture products without duplicates and with all four required fields. With an empty fixture, it returns a 404 envelope. | R1, R3, R6 |
| AC2 | Given matches for a multilingual search, POSTing a JSON query containing supported and unsupported characters passes only allowed characters to the repository and returns the matching fixture records. Given an unmatched or empty-after-filtering query, the response is a 404 envelope with empty results. | R2, R3, R6 |
| AC3 | Given a repository exception on either endpoint, the API returns the documented generic 500 envelope with empty results. Successful and unsuccessful responses carry `Cache-Control: no-store`. | R3, R4 |
| AC4 | Given the prepared-query contract, inspection shows that the search uses MySQL full-text search and caller-influenced values are bound parameters. The service and its tests require no database connection. | R2, R4, R6 |
| AC5 | Given controlled malformed, oversized, excessive and stalled requests or a delayed repository, the application rejects or times out work with a documented status and bounded resource use. A valid follow-up request can run once capacity becomes available. | R3, R5, R6 |
| AC6 | Given the runnable API and its change set, verify Python and FastAPI are used and that validation runs within the standalone scope. | R6 |
| AC7 | Given a valid JSON array of 1 to 20 strings with at least one usable term, POSTing it runs one lookup using the filtered entries in input order with an ASCII space between entries. Verify this with mixed-language terms and punctuation. Given 21 strings or an entry over 256 decoded code points within the body limit, the API returns 422. A non-string entry returns 400. An empty array or an array with no usable terms returns 404. These 400, 422 and empty-query 404 responses have an empty results array and make no repository call. | R2, R3, R5, R6 |
