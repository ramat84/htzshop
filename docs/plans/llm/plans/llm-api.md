# Plan: LLM API (agentic product search)

## Source

`docs/plans/user/requirements/llm-api.md`, with `docs/plans/user/product.md`, `docs/plans/user/requirements/api.md` (the Web API it calls), `docs/plans/user/requirements/docker.md` and `docs/plans/llm/plans/docker.md` (where it will run), `migration/README.md` (product fields).

## Problem and intent

Shoppers describe what they need ("something to clean dog hair off the couch"), in Hebrew, English or a mix, while the Web API's full-text search matches only words. This service puts an LLM between them: it finds the right search terms, searches through the Web API, judges what came back and returns the relevant products. It must do only that.

## Goals

- One endpoint that returns relevant catalog products for a described need.
- It can return only products the Web API returned, unchanged.
- Requests that are not product searches get fixed Hebrew guidance, never an LLM answer.
- Abuse cannot exhaust the service or run up unbounded LLM cost.

## Scope

In scope: the FastAPI application with its single endpoint, the search agent, the clients for the Web API and Amazon Bedrock Runtime, in-application security, tests and short documentation.

Non-goals:

| Non-goal | Reason |
|---|---|
| Python server configuration | Out of scope in the requirement |
| API containers and Docker, including the image's packages and start command | Out of scope in the requirement |
| Connecting the API to the web pages | Out of scope in the requirement |
| The Web API | Out of scope in the requirement |
| Any direct database access | Prohibited |
| Other endpoints, including documentation pages, OpenAPI schema and health routes | Not in the requirement |
| Chat, generated text in answers, conversation memory | Not in the description |
| Caching | "Cache: None" |
| Embeddings or a vector store | Needs its own data access; only Web API calls are allowed |
| User authentication | Not in the requirement |

## User scenarios

- **Shopper with a need** (through the website): gets the relevant products, best first.
- **Shopper mixing languages** ("אייפון"): gets products named in either language.
- **Shopper asking something irrelevant** ("What is the weather today in France"): gets a 400 with Hebrew advice and example searches.
- **Attacker** (injection, flooding, oversized or slow bodies): gets a bounded, uniform refusal.
- **Developer:** runs and tests the application locally without containers, AWS or the real Web API.

## Constraints

- Python backend, FastAPI for routing.
- Do not connect directly to the database; use only existing Web API calls. The only one needed is `POST /api/products/search`.
- The service does nothing that is not in the endpoint's description.
- The 400 recommendation and examples are fixed in the code, in Hebrew.
- The query sent to the LLM contains only letters of any language, digits 0-9 and the regular space.
- No cache.
- uv manages the Python virtual environment and packages (owner's instruction); no pip or `python -m venv` outside the container's own build.
- Protect against known API and web service attacks, DoS and DDoS, and slow calls.
- Do not do: Python server configuration, API containers and Docker, connecting to the web pages, the Web API.
- No Bedrock AgentCore (from `docker.md`).

## Requirements

### Endpoint and response

- **R1** The only route is `POST /api/products/agent-search`. Its parameter `q` is a string in a JSON object body. Every other path or method is refused; no documentation or schema route exists.
- **R2** Every response, including refusals and errors, is JSON with exactly `status_code` (number), `status_text` (a title and short useful text) and `results` (array). The HTTP status equals `status_code`. `results` is empty for every status except 200.
- **R3** Statuses:

| Status | When |
|---|---|
| 200 | At least one product was selected |
| 400 | The query is irrelevant, or is empty after filtering |
| 404 | A relevant search selected no product; also an unknown path |
| 500 | Any exception: the Web API is unavailable, times out, returns 500 or an invalid answer; the LLM is unavailable, refuses, times out or returns an unusable answer |
| 405, 408, 413, 415, 422, 429, 503 | Request-level refusals: method, slow body, body too large, not JSON, missing or wrong `q`, rate limit, overload |

- **R4** The 400 for R3 always carries the same Hebrew text, defined once in the code: a recommendation on how to search and at least three example searches. No LLM output, query text or request-specific text appears in it.
- **R5** Responses forbid caching, and the application stores no query, LLM answer or product between requests.

### Query

- **R6** Before anything is sent to the LLM, `q` is Unicode-normalized (NFC) and every character that is not a letter of any language, a digit 0-9 or U+0020 is dropped. A dropped character separates words: it is replaced by a space, then spaces are collapsed and trimmed. Exception: a geresh, gershayim, quotation mark or apostrophe between two letters is dropped without a space, so the word stays whole ("צ׳יפס" gives "ציפס"). Combining marks that belong to a letter in its script are kept; other marks, control and bidirectional characters are not. An empty result gives 400 without an LLM or Web API call.
- **R7** `q` longer than 200 characters is refused with 422 without an LLM call. Invalid JSON, duplicate or extra fields and invalid Unicode are refused in the same class.
- **R8** Search terms produced by the LLM pass the same filter and a length limit before they reach the Web API. A term that is empty after filtering is not sent.

### Search agent

- **R9** A bounded agent: the LLM decides whether the query is a product search, proposes search terms (in Hebrew, English or both), sees compact results, may search again with better terms, then selects and orders the relevant product ids.
- **R10** The LLM can do only three things: search, select, or declare the query irrelevant. It has no other tool, and any other output, including free text, is not an action and never reaches the caller.
- **R11** Limits per request: LLM calls (4), Web API calls (3, one per search step; a retry is one more), terms per step (3), candidates shown to the LLM, output tokens per call, results returned (24), and the size of the answer (256 KiB: the best-ranked products that fit, in order). At the LLM call limit the last call must select or declare. Limits are settings with safe upper bounds, except the answer size, which is fixed.
- **R12** Results contain only products returned by the Web API in this same request, unchanged and without duplicates, in the LLM's order. Ids the LLM makes up are ignored.
- **R13** The user query and all catalog text are handed to the LLM as data, separate from its instructions, with only the fields needed to judge relevance and each field cut to a length limit. Instructions inside them do not change what R10 to R12 allow.
- **R14** The LLM is called through Amazon Bedrock Runtime with region, model and optional endpoint taken from the settings the LLM API container already defines, and credentials only from the standard AWS chain.
- **R15** An exact product name puts that product first when the Web API returned it.

### Web API

- **R16** The Web API is called only at a configured fixed base address, only with `POST /api/products/search` and `q`, an array holding all terms of the step (also when there is only one). It follows no redirect, uses no proxy from the environment, limits time, response size and nesting, and validates the answer's shape. Its 404 means no products; every other non-200 status, or a disagreement between HTTP and body status, is an error (R3, 500).
- **R17** A product without a usable id is dropped. The service keeps the product's other fields as the Web API gave them.

### Security

- **R18** Request body limit 4 KiB, enforced while reading, with or without a declared length. Only `application/json`, UTF-8, is accepted; compressed bodies are refused.
- **R19** The whole body must arrive within a deadline (5 seconds). The whole request, all LLM and Web API calls included, ends within a deadline (25 seconds) with a 500. A disconnected client stops further LLM and Web API calls.
- **R20** Rate limits per client and for the whole process, and a cap on concurrent requests; beyond them 429 or 503 with a `Retry-After`, before any LLM call. Tracking uses bounded memory that an attacker cannot grow by changing addresses.
- **R21** The client is the connection's address. A forwarded address counts only when the connection comes from a configured trusted proxy; the default trusts none.
- **R22** Outgoing calls have connect and read timeouts, at most one retry in total per request, and a bounded number of connections and workers. When the LLM or Web API fails repeatedly, requests fail fast for a short period.
- **R23** Responses carry restrictive security headers and no cross-origin permission, and do not name the framework. Only configured host names are accepted.
- **R24** Errors and logs never contain stack traces towards the caller, credentials, internal addresses, or the raw query. Logs state outcome, duration, number of LLM calls and the reason of a failure; text that enters logs cannot forge lines.
- **R25** Missing or invalid settings stop the application at start with a message naming the setting. Secrets come only from the environment and never from the repository.

### Delivery

- **R26** The application, its pinned dependencies and its documentation are delivered without changing any Docker, Compose or server configuration file. Importing it has no network effect.
- **R27** Tests run offline: the Web API and Bedrock are replaced by stand-ins that follow `api.md` and the Bedrock Converse format. Nothing in the default test run uses credentials or spends money.
- **R28** Documentation covers settings, running locally, the response contract, the assumptions about the Web API, and what the container, server and network tasks must provide (packages, start command, slow-header protection, trusted proxy, volumetric DDoS protection).

## Decisions

| Choice | Reason | Trade-off |
|---|---|---|
| The LLM searches, judges and selects (owner's choice; rejected: search without selection; terms only) | Closest to agentic RAG and intent search | 2 to 4 LLM calls per request; catalog text reaches the LLM |
| LLM returns ids, code returns products | It cannot invent or alter a product | Products without an id cannot be returned |
| Actions as structured tool calls (rejected: parsing free text) | R10 can be enforced in code | Needs a model that supports tool use |
| Amazon Bedrock Runtime, model from settings | Already settled by `docker.md` | Quality and speed depend on the configured model |
| Relevance decided in the same first LLM call (rejected: separate classifier, word list) | One call fewer, understands any language | Relevance is a model judgment; code makes the consequence safe |
| HTTP status equals the body's `status_code` | Callers, proxies and monitors see the truth | None known |
| Per-process limits (rejected: shared store) | No new infrastructure | Several processes or tasks multiply the limits |
| Unfiltered `q` over the limit is refused, not cut | Predictable; no half-understood need | Long descriptions need shortening |

## Assumptions

- A1 "Web API" is the service of `api.md`; its `q` is sent as JSON in a POST body, as an array of strings (a product matches when it matches any of them, and one merged list without grouping comes back, an exact name first). `api.md` gives products `id`, `name`, `price` and `image_url`; descriptive fields such as those of `migration/README.md` are used when present. `api.md` allows the array but states neither the JSON body, the matching nor the order.
- A2 400 uses the same three-field format with empty `results`; the return format lists only 200, 404 and 500, and the endpoint adds 400.
- A3 The request-level statuses in R3 are not listed in the requirement; abuse protection needs them.
- A4 A query empty after filtering is "irrelevant" (400).
- A5 All numbers in R7, R11, R18 and R19 and the rate limits are chosen here.
- A6 Combining marks are part of "all alphabet characters", since some scripts cannot be written without them.
- A7 The caller is the WEB service; on its own address all shoppers are one client unless it is configured as a trusted proxy (R21).
- A8 `status_text` of 200, 404 and 500 is also Hebrew, since the shoppers are.
- A9 Third-party packages are installed only with the owner's approval.

## Risks and open questions

| Risk | Impact | Mitigation |
|---|---|---|
| The Web API does not exist yet and `api.md` leaves details open | Integration may differ | A1; one component holds the contract; contract tests; verify when it exists |
| The Web API may not support the array yet, or may match it differently | Every search fails with 500, or finds the wrong products | One component holds the contract; R28 states what the Web API must provide |
| Full-text search may need every word of a term, or any | Terms find too much or nothing | Short terms, several searches, R9 retry |
| Slow request headers and volumetric DDoS are stopped only by the server or network | Protection is partial | R19, R20 in the application; R28 states what is missing |
| The LLM API image lacks the packages and start command | Cannot run in its container yet | R28; a Docker task must follow |
| WEBSITE API container is built for PHP, `api.md` says Python | The Web API cannot run there as is | Owner to settle in the Docker task |
| The dev emulator's replies are canned | Search quality unverified | Report it as unverified; real-model evaluation only with the owner's approval |
| Prompt injection through the query or catalog | Wrong selection or wrong 400 | R10 to R13: the worst case is a poor selection of real products |
| Model misjudges relevance | Real searches refused, or odd ones searched | Instructions favor searching when unsure; evaluate with a real model before release |
| Several LLM calls take seconds | "Quickly" is not met | R11, R19; measure with a real model |
| The configured model does not support tool use | Every request fails with 500 | R28 states it |
| LLM cost abuse | Unplanned cost | R11, R20; owner sets a budget alarm in AWS |

## Done when

Checked offline with stand-ins for the Web API and Bedrock.

| # | Given, when, then | Covers |
|---|---|---|
| AC1 | Given a need and a catalog with matches, when searched, then 200 with the selected products, unchanged, unique and in the LLM's order | R1, R2, R3, R9, R12 |
| AC2 | Given no match, when searched, then 404 with empty `results` | R3 |
| AC3 | Given an irrelevant query in Hebrew and in English, when the LLM declares it irrelevant, then 400 with the fixed Hebrew text and examples, byte-identical each time, and no Web API call | R3, R4 |
| AC4 | Given queries of only symbols, emoji, control or bidirectional characters, when searched, then 400 and no LLM or Web API call | R6 |
| AC5 | Given text in many scripts mixed with punctuation, when searched, then the LLM receives only allowed characters, and a word with an inner geresh, gershayim, quotation mark or apostrophe stays one word | R6 |
| AC6 | Given wrong, missing, duplicate, extra, overlong or invalid-Unicode input, when sent, then the listed refusal in the three-field format and no LLM call | R2, R3, R7, R18 |
| AC7 | Given any other path or method, including documentation paths, when requested, then a three-field refusal | R1, R2 |
| AC8 | Given LLM terms with forbidden characters, when searched, then the Web API receives only filtered terms | R8 |
| AC9 | Given an LLM that answers with text, unknown actions, invented ids, repeated ids or endless searches, when searched, then limits hold and nothing but real products or a listed status is returned | R10, R11, R12 |
| AC10 | Given a query and a product text containing instructions, when searched, then they appear only as data and the outcome obeys R10 to R12 | R13 |
| AC11 | Given an unavailable, slow, redirecting, oversized, malformed or 500 Web API, when searched, then 500 without internal detail; given its 404, then no products | R3, R16, R17 |
| AC12 | Given Bedrock errors, timeouts, refusals and cut answers, when searched, then 500 without internal detail, and repeated failures fail fast | R3, R22 |
| AC13 | Given an exact product name, when its product is selected, then it is first | R15 |
| AC14 | Given an oversized body with and without a declared length, and a compressed one, when sent, then it is refused without being read whole | R18 |
| AC15 | Given a body sent slowly, when the deadline passes, then 408; given slow dependencies, then the request ends by its deadline; given a disconnect, then no further calls are made | R19 |
| AC16 | Given floods from one and from many addresses, when sent, then 429 or 503 with `Retry-After`, no LLM call beyond the limits and bounded memory; a forged forwarded address changes nothing | R20, R21 |
| AC17 | Given any response, when inspected, then it forbids caching, has the security headers, grants no cross-origin access and does not name the framework; an unknown host name is refused | R5, R23 |
| AC18 | Given failures and hostile input, when logs are inspected, then they hold no query, credential or forged line | R24 |
| AC19 | Given missing or invalid settings, when started, then it stops naming the setting; given the repository, then it holds no secret | R14, R25 |
| AC20 | Given the changes, when inspected, then no database access, no Docker, Compose or server configuration change, and importing makes no network call | R26, constraints |
| AC21 | Given a clean checkout and the documentation, when followed, then the application starts and the tests pass offline | R27, R28 |
