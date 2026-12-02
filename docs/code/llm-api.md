# LLM API

The shop calls `POST /api/products/agent-search` to find catalog products. With a provider configured, the LLM proposes terms and selects from products retrieved through the Product API. Keyword mode makes one Product API lookup with the shopper's original query. Both modes return the catalog ID, name, price and image URL.

## Run locally

Run `./services/llm-api/serve.sh dev` from the repository root. Install CPython 3.14 and uv first. The launcher creates and syncs a hash-verified environment at `LLM_API_VENV`, which defaults to `$XDG_CACHE_HOME/htzshop/llm-api-venv` or `$HOME/.cache/htzshop/llm-api-venv`. The container uses the same dependency pins and hashes.

| Mode | Local port | Default Product API origin | Behavior |
| --- | --- | --- | --- |
| `dev` | 8010 | `http://127.0.0.1:8000` | Reloads on source changes. |
| `integration` | 8011 | `http://127.0.0.1:8001` | Uses a separate local test port. |
| `production` | 8010 | `http://127.0.0.1:8000` | Starts one worker without reloading. |

```sh
curl --fail -H 'Host: llm-api' http://127.0.0.1:8010/healthz
curl -i http://127.0.0.1:8010/api/products/agent-search \
  -H 'Content-Type: application/json' -d '{"q":"קומקום"}'
```

Readiness returns `{"status":"ok"}` with HTTP 200 and makes no provider or catalog request. Search requires the catalog service. [Product API setup](api.md)

In Compose the LLM API listens internally on port 8000 and uses the Product API at `http://website-api:8080`. [Docker launch](docker-local.md)

## Settings

The standalone launcher loads the root `.env` via uv for the LLM API process. Process environment values take precedence. Empty values count as unset. Errors identify the setting without printing its value.

| Variable | Default | Meaning |
| --- | --- | --- |
| `LLM_PROVIDER` | Automatic | `anthropic`, `openai-compatible` or `keyword`. Automatic mode chooses Anthropic when either Anthropic setting is present and keyword mode when both are unset. Select OpenAI-compatible explicitly. |
| `ANTHROPIC_API_KEY` | Unset | Required with Anthropic. Sent to the fixed Claude Messages endpoint. |
| `ANTHROPIC_MODEL` | Unset | Required with Anthropic. Sets the Claude model ID. |
| `OPENAI_COMPATIBLE_BASE_URL` | Unset | Required for OpenAI-compatible mode. HTTPS origin or base path (HTTP too with `LLM_FORCE_HTTP=true`) with no credentials, query or fragment. The client appends `/chat/completions`. |
| `OPENAI_COMPATIBLE_MODEL` | Unset | Required for OpenAI-compatible mode. Sets the model ID. |
| `OPENAI_COMPATIBLE_API_KEY` | Unset | Optional Bearer token for OpenAI-compatible mode. |
| `LLM_FORCE_HTTP` | `false` | `true` allows an `http://` `OPENAI_COMPATIBLE_BASE_URL`. HTTPS stays accepted. Over HTTP the key, queries and catalog evidence are unencrypted, so use it only on a trusted network. Must be `true` or `false`. |
| `WEB_API_BASE_URL` | See runtime defaults | HTTP(S) Product API origin with optional port. |
| `LLM_API_ALLOWED_HOSTS` | `llm-api,localhost,127.0.0.1` | 1 to 16 names or IPv4 addresses, comma separated, without port or wildcard. |
| `LLM_API_TRUSTED_PROXIES` | None | Up to 16 trusted proxies in CIDR notation, comma separated, without a `/0` network. |

| Limit | Default | Recommended |
| --- | --- | --- |
| `LLM_API_MAX_LLM_CALLS` | 4 | 2 to 6 |
| `LLM_API_MAX_SEARCHES` | 4 | 1 to 5 catalog lookups per agent request, including separate term lookups |
| `LLM_API_MAX_TERMS_PER_STEP` | 3 | 1 to 5 |
| `LLM_API_MAX_CANDIDATES_PER_STEP` | 20 | 1 to 20 |
| `LLM_API_MAX_OUTPUT_TOKENS` | 1024 | 256 to 4096 |
| `LLM_API_MAX_RESULTS` | 20 | 1 to 50 |
| `LLM_API_BODY_TIMEOUT_SECONDS` | 5 | 1 to 10 |
| `LLM_API_REQUEST_TIMEOUT_SECONDS` | 25 | 5 to 60, greater than the body timeout |
| `LLM_API_LLM_READ_TIMEOUT_SECONDS` | 10 | 1 to 30 |
| `LLM_API_WEB_API_TIMEOUT_SECONDS` | 4 | 1 to 10 |
| `LLM_API_MAX_OPEN_REQUESTS` | 64 | 1 to 512 |
| `LLM_API_MAX_CONCURRENT_SEARCHES` | 8 | 1 to 32 |
| `LLM_API_LLM_WORKERS` | 16 | 1 to 64 provider slots, at least the concurrent search limit |
| `LLM_API_WEB_API_CONNECTIONS` | 6 | 1 to 32 |
| `LLM_API_CLIENT_RATE_PER_MINUTE`, `LLM_API_CLIENT_RATE_BURST` | 60, 20 | 1 to 6000, 1 to 1000 |
| `LLM_API_GLOBAL_RATE_PER_MINUTE`, `LLM_API_GLOBAL_RATE_BURST` | 120, 40 | 1 to 6000, 1 to 1000 |
| `LLM_API_BREAKER_FAILURES`, `LLM_API_BREAKER_SECONDS` | 5, 10 | 1 to 50, 1 to 300 |

All limits are per process. A positive integer outside the recommended range is used as configured and produces a bold red startup warning. The two relationships listed above also produce warnings when unmet. Malformed values, nonpositive integers and integers exceeding the platform limit produce a warning and use the default. Provider connect timeout is 2 seconds and its whole call allows 3 seconds beyond the configured read timeout. Product API connect timeout is 1 second.

## Search protocol

Send an uncompressed UTF-8 JSON object with exactly one field, `q`, a string of at most 200 Unicode code points. The body limit is 4096 bytes. The media type is `application/json` with optional `charset=utf-8`.

```json
{"status_code":200,"status_text":"נמצאו תוצאות: אלה המוצרים שמתאימים לחיפוש.","results":[{"id":1,"name":"Kettle","price":19,"image_url":"https://example.test/kettle.png"}]}
```

The response status matches `status_code`. Errors return empty results and generic Hebrew status text. When the agent selects products, or finds none, the model also writes a short Hebrew `message` for the shopper in its own words. It says how the returned products relate to the query, or suggests other search terms when nothing was found. The field sits before `results`, holds up to 300 characters with control characters removed, and is left out when the model gave none or when the returned products contradict it. Direct catalog answers, keyword mode and other statuses carry no message. Responses carry `Cache-Control: no-store` and security headers. The search response is limited to 262144 bytes and only includes complete products.

| Status | Meaning |
| --- | --- |
| 200 | At least one product was found. |
| 400 | The filtered query was empty or the agent rejected an irrelevant query. |
| 404 | No result, unknown route or unknown host. |
| 405 | Unsupported method. |
| 408 | Body deadline elapsed. |
| 413 | Body exceeds 4096 bytes. |
| 415 | Unsupported media type or encoding. |
| 422 | Invalid query. |
| 429 | Client or process rate limit, with `Retry-After`. |
| 500 | A dependency failed, the request deadline elapsed or an unexpected error occurred. |
| 503 | Capacity exhausted, with `Retry-After: 2`. |

Both modes send the original query as a one-entry array to `POST /api/products/search` after input validation. Keyword mode returns those results. When an AI provider is configured, a full page of ten distinct product IDs triggers a direct response in catalog order, subject to the configured result limit. With fewer matches, the provider receives the filtered query with those matches as initial candidates and can search or reject. The agent aims for at least four products and is instructed to select every relevant one up to the result limit. It does not pad with unrelated products, so fewer than four can be returned. Each search step can propose several independent keyword queries. The agent looks up each phrase separately, shares the catalog budget across all lookups, interleaves their results before applying the candidate limit, and reserves one lookup for refinement when another search action is available. Agent retrieval sends `X-HTZShop-Retrieval: 1` for bounded catalog evidence. Selection can only use initial or retrieved catalog IDs. Exact-name matches come first, followed by the other products in selection order. Unknown and duplicate IDs are omitted. A search attempt has a ten-second catalog search window starting with the first model response. If the first attempt selects no usable products, the agent makes one fresh attempt with a new window and fresh call budgets. The total request deadline doubles only for that second attempt.

Claude uses the Messages API at `https://api.anthropic.com/v1/messages`. OpenAI-compatible mode uses function tools over Chat Completions. Both require one offered action per provider response and correlate evidence to the preceding tool call by ID. Provider and catalog HTTP clients disallow redirects, environment proxies and compressed responses. Each upstream response is capped at 262144 bytes. Transient provider failures and lost catalog connections share one retry per agent request. Authentication errors, malformed provider responses, timeouts and refusals return generic errors. Configured searches may incur provider usage charges.

The app cancels local HTTP work on disconnect or deadline. Diagnostic logs record fixed reason names, counts and exception classes without query text, catalog data, headers, credentials or upstream bodies.

## Verification

```sh
PYTHONPATH=services/llm-api "$VENV/bin/python" -m unittest discover -s tests/llm-api
```

Tests can inject providers and catalog services through `create_app(settings, llm=..., web_api=..., clock=...)`. `ClaudeLlm`, `OpenAiCompatibleLlm` and `HttpWebApi` also accept mock HTTP transports.
