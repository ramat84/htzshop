# Finalize product search

## Sources

- [Finalize requirement](../../user/requirements/finalize.md) and [product overview](../../user/product.md)
- Existing plans for [API](api.md), [DB](db.md), [Docker](docker.md), [LLM API](llm-api.md) and [shop](shop.md)

## Problem and intent

Developers need to build and start the existing product-search system together. Shoppers need persistent catalog results from exact names, categories and descriptions of what they need in Hebrew, English and mixed-language queries. The system currently has standalone components whose defaults and data sources differ.

## Scope and constraints

- Keep changes small and preserve existing service contracts where possible. Work through API, DB, Docker, LLM API and shop with one subagent active at a time. Connect the parts after their individual work is complete.
- Keep existing local and deployment options where compatible. Public deployment is a separate step requiring authorization. Accounts, cart, checkout, admin and chat are outside the product scope.
- Use local real MariaDB for integration verification. Test doubles belong in tests. Credential use, paid calls and publication require authorization.

## Requirements and acceptance criteria

| ID | Requirement | Acceptance |
| --- | --- | --- |
| R1 | Plain Docker Compose builds and starts API, DB, LLM API and shop in separate containers. Standard Docker works without a custom runtime. Protect existing service boundaries and keep sandboxed startup available. | Given Docker with Compose, run `docker compose build` and `docker compose up` using the default configuration. The services become ready and the shop responds at the documented address. DB and internal services have no direct host-published ports. |
| R2 | Use persistent MariaDB for the runtime catalog. Initialize the real schema with an empty catalog on fresh startup. Load the supplied CSV only when the operator runs the existing import script. Preserve existing rows across startup. Remove runtime mocks and example database wiring. | Given a new DB, verify the catalog is empty even with the supplied CSV present on the host. Run the import script, compare stored records to the CSV and restart to verify data persists. Report malformed input clearly and prevent partial product writes. |
| R3 | Use the actual product API in the running stack. Retain the random and search contracts, including validation, bounded results and generic errors. Give the search agent the website search API as its retrieval tool. The agent uses retrieved catalog records to choose results and returns only products grounded in those records. | Given a loaded catalog, verify random and search results reference real records. Exercise empty, malformed and backend-unavailable cases. Verify the agent can reformulate a query, call the running website search API, refine retrieval when needed and return only retrieved product IDs. |
| R4 | Wire the shop exclusively to the LLM API. Support either the direct Claude API or a configured OpenAI-compatible endpoint for agentic retrieval. Retain the existing search-box flow, result images, names and prices, RTL and loading, empty and error states. With an LLM configured, support exact names, categories, cross-language and need-based queries as described in the product overview. Without a provider, the LLM API serves real catalog keyword results through the same endpoint. | Verify representative exact-name, category, Hebrew, English, mixed-language and need-based searches and the expected ranking or relevance. Verify the unconfigured stack can return real keyword results, and errors and empty results render distinctly. |
| R5 | Document ignored root `.env` configuration and commit a complete example including provider, endpoint, API key and model settings. Compose and standalone configuration must use the applicable dotenv values. Keep credentials out of tracked files, browser responses and logs. | Verify `.env` is ignored, clean startup needs no live credentials, and documented overrides work. Verify documented host launch paths for API, DB, LLM API and shop with explicitly configured dependency addresses. |
| R6 | Update existing tests for the integrated system and keep relevant standalone contract coverage. Document build, startup, CSV import, dotenv settings and verification. | Run the applicable component suites and the integrated test covering browser or shop HTTP through the real service chain and persistent DB. Use a test-only provider double for deterministic intent flow. Record every skipped check, including any live provider quality check that lacks authorization. |

## Decisions and assumptions

- The user approved standard Docker as the default for plain Compose. Keep explicit sandboxed startup for developers who need its stronger isolation.
- Prefer wiring the current services and importer over replacing them. This reduces code churn and retains their current contracts. Each boundary still needs an integration check because healthy processes can serve the wrong data or use the wrong dependency.
- Use the website search API for agentic RAG. The LLM API handles both supported provider protocols. Load provider settings from the root `.env`. Support Claude Messages and OpenAI-compatible Chat Completions. Reuse the existing search orchestration where compatible and replace the Bedrock provider path and configuration for search. The LLM API serves SQL-backed keyword results on an unconfigured installation. Intent interpretation depends on a configured provider.
- The supplied catalog exists locally and is excluded from source control. Document how to supply it to the import script. Startup initializes the schema independently of the CSV.

## Risks

- A fresh database is empty until the operator imports the catalog. Verify fresh startup, explicit import and persistence after restart.
- Store restart or import interruption can expose partial state. Exercise restart and invalid imports.
- A deterministic provider double can verify the search flow and ranking logic. Live model relevance and latency require a separate authorized check.
