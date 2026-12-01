# LLM API

Agentic product search. `POST /api/products/agent-search` takes a need in Hebrew, English or another language, lets an LLM propose search terms, searches through the Web API, lets the LLM pick from what came back, and returns the picked products unchanged. It has no other route, no database access and no cache.

The code is in `services/llm-api/`. One process holds everything: nothing is shared between processes, and every numeric limit is per process.

| Module (`llm_api/`) | Responsibility |
|---|---|
| `main.py`, `app.py` | Server factory; FastAPI application, route, error handlers |
| `boundary.py` | Outermost layer: deadline, host, client rate, open requests, headers, log line, last-resort 500 |
| `request_body.py`, `client_address.py` | Content checks, bounded body, parsing; host and client address |
| `text.py` | Filter for queries and terms, cleaning of catalog text |
| `agent.py`, `actions.py`, `candidates.py` | Agent loop; tools, prompt and parsing of LLM answers; products of one request |
| `llm.py`, `web_api.py` | Bedrock Converse client; Web API client and contract |
| `limits.py` | Token buckets, capacity counter, circuit breaker |
| `settings.py`, `messages.py`, `errors.py`, `request_log.py` | Settings, answer texts, reasons, log lines |

## Install

Needs Linux or macOS, CPython 3.14 and `uv` 0.13 or later. The packages are downloaded from PyPI and checked against the hashes in `services/llm-api/requirements.txt`, which is the only list of packages. Set `VENV` to any directory outside the repository, then from the repository root:

```bash
uv venv --no-python-downloads --python 3.14 "$VENV"
uv pip sync --python "$VENV/bin/python" --require-hashes --only-binary :all: services/llm-api/requirements.txt
uv pip check --python "$VENV/bin/python"
```

`uv` uses the Python 3.14 that is installed and never downloads one. After `uv pip sync` the environment holds exactly the packages of the file.

The last seven packages of the file are the AWS SDK. They must stay equal to `docker/llm-api/requirements.txt`.

## Run

From the repository root:

```bash
AWS_REGION=us-east-1 BEDROCK_MODEL_ID=amazon.nova-lite-v1:0 PYTHONDONTWRITEBYTECODE=1 \
"$VENV/bin/python" -m uvicorn --app-dir services/llm-api --factory llm_api.main:create \
  --host 127.0.0.1 --port 8000 --workers 1 --http h11 --ws none \
  --no-proxy-headers --no-server-header --no-access-log --log-level warning \
  --timeout-keep-alive 5 --limit-concurrency 128 --timeout-graceful-shutdown 30
```

Starting needs neither AWS nor the Web API. A request that is refused before the search works without both:

```bash
curl -i http://127.0.0.1:8000/api/products/agent-search -H 'Content-Type: application/json' -d '{"q": "!"}'
```

It answers 400 with the search advice. A real search also needs the Web API at `WEB_API_BASE_URL` and Bedrock, or stand-ins for both: set `WEB_API_BASE_URL` and `AWS_ENDPOINT_URL_BEDROCK_RUNTIME` to their addresses and use dummy credentials. A search against AWS uses the standard AWS credential chain and costs money.

The flags are part of the security:

| Flag | Without it |
|---|---|
| `--no-proxy-headers` | The server takes `X-Forwarded-For` from loopback as the client's address, so a caller can dodge its rate limit |
| `--no-server-header` | Answers name the server software |
| `--no-access-log` | The log holds paths and addresses |
| `--ws none` | Upgrade requests may reach a WebSocket library. With it they are answered as ordinary requests |
| `--workers 1` | Each process has its own limits |
| `--limit-concurrency 128` | The server accepts any number of connections. Its refusal is a plain text 503, so keep it above `LLM_API_MAX_OPEN_REQUESTS` |
| `--timeout-graceful-shutdown 30` | Keep it above `LLM_API_REQUEST_TIMEOUT_SECONDS` plus 2 |

## Settings

Environment variables. An empty value counts as unset. A missing or invalid setting ends the process with status 1 and a message that names the setting and never its value. Integers are digits only. Secrets are not settings: AWS credentials are read only by the AWS SDK.

| Variable | Default | Allowed | Meaning |
|---|---|---|---|
| `AWS_REGION` | required | Region name, at most 32 characters | Bedrock region |
| `BEDROCK_MODEL_ID` | required | Letters, digits and `._:/-`, starting with a letter or digit, at most 2048 | Model id or ARN |
| `AWS_ENDPOINT_URL_BEDROCK_RUNTIME` | none | `http` or `https` URL with host and optional port only | Other Bedrock endpoint |
| `WEB_API_BASE_URL` | `http://website-api:8080` | Same | Web API |
| `LLM_API_ALLOWED_HOSTS` | `llm-api,localhost,127.0.0.1` | 1 to 16 names or IPv4 addresses, comma separated, no spaces, no port, no wildcard | Accepted `Host` names |
| `LLM_API_TRUSTED_PROXIES` | none | Up to 16 networks in CIDR notation, comma separated, no `/0` | Peers whose `X-Forwarded-For` counts |
| `LLM_API_MAX_LLM_CALLS` | 4 | 2 to 6 | LLM calls per request |
| `LLM_API_MAX_SEARCHES` | 3 | 1 to 5 | Web API calls per request, one per search step |
| `LLM_API_MAX_TERMS_PER_STEP` | 3 | 1 to 5 | Terms per LLM step |
| `LLM_API_MAX_CANDIDATES_PER_STEP` | 16 | 1 to 20 | Products shown to the LLM per step |
| `LLM_API_MAX_OUTPUT_TOKENS` | 1024 | 256 to 4096 | Output tokens per LLM call |
| `LLM_API_MAX_RESULTS` | 24 | 1 to 50 | Products in an answer, fewer if they do not fit |
| `LLM_API_BODY_TIMEOUT_SECONDS` | 5 | 1 to 10 | Time for the whole body |
| `LLM_API_REQUEST_TIMEOUT_SECONDS` | 25 | 5 to 60, greater than the body timeout | Time for the whole request |
| `LLM_API_LLM_READ_TIMEOUT_SECONDS` | 10 | 1 to 30 | Silence allowed on an LLM connection; the whole call gets 3 s more |
| `LLM_API_WEB_API_TIMEOUT_SECONDS` | 4 | 1 to 10 | One Web API call, waiting for a connection included |
| `LLM_API_MAX_OPEN_REQUESTS` | 64 | 1 to 512 | Requests at a time |
| `LLM_API_MAX_CONCURRENT_SEARCHES` | 8 | 1 to 32 | Agents at a time |
| `LLM_API_LLM_WORKERS` | 16 | 1 to 64, at least the previous | Threads for LLM calls |
| `LLM_API_WEB_API_CONNECTIONS` | 6 | 1 to 32 | Web API connections at a time |
| `LLM_API_CLIENT_RATE_PER_MINUTE`, `LLM_API_CLIENT_RATE_BURST` | 60, 20 | 1 to 6000, 1 to 1000 | Requests per client |
| `LLM_API_GLOBAL_RATE_PER_MINUTE`, `LLM_API_GLOBAL_RATE_BURST` | 120, 40 | 1 to 6000, 1 to 1000 | Searches per process |
| `LLM_API_BREAKER_FAILURES`, `LLM_API_BREAKER_SECONDS` | 5, 10 | 1 to 50, 1 to 300 | Failures in a row until requests fail fast, and for how long |

Fixed in the code: body 4096 bytes, `q` 200 code points, term 60 code points, answer 262144 bytes, Web API answer 262144 bytes and 8 levels of nesting, connect timeouts of 2 s (LLM) and 1 s (Web API), one retry per request.

## Request and response

```http
POST /api/products/agent-search
Content-Type: application/json

{"q": "משהו לניקוי שיער כלבים מהספה"}
```

The body is a UTF-8 JSON object with exactly one field, `q`, a string of at most 200 code points before filtering. Only `application/json`, with or without `charset=utf-8`, and no compression. URL parameters are ignored.

Every answer of the application has exactly these fields, and its HTTP status equals `status_code`:

```json
{"status_code": 200, "status_text": "נמצאו תוצאות: אלה המוצרים שמתאימים לחיפוש.", "results": [{"id": "p1", "name": "..."}]}
```

`results` is empty for every status except 200. The texts are Hebrew constants in `messages.py`.

| Status | When | Extra header |
|---|---|---|
| 200 | At least one product was found | |
| 400 | Not a product search, or `q` is empty after filtering. Always the same bytes: advice and examples | |
| 404 | No product fits; also an unknown path or host | |
| 405 | Another method | `Allow: POST` |
| 408 | The body did not arrive in time | |
| 413 | Body over 4096 bytes | |
| 415 | Not plain UTF-8 JSON | |
| 422 | Invalid JSON, missing, wrong, extra or duplicate field, too long, invalid Unicode | |
| 429 | Client or process rate limit | `Retry-After` |
| 500 | The LLM or the Web API failed, the deadline passed, or an unexpected error | |
| 503 | Too many requests or searches, or no free LLM thread | `Retry-After: 2` |

Every answer also carries `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin` and `Connection: close`. No cross-origin access is ever granted.

One connection carries one request. The connection closes after every answer, whatever its status, so neither an unfinished body, a partial next request nor pipelined requests can keep it open. Pipelined requests are never run.

## Filter

`q` and the terms of the LLM keep only letters of any language with the marks that belong to them, the digits 0-9 and single spaces. Everything else becomes a space, except a geresh, gershayim, quotation mark or apostrophe between two letters, which is dropped so that the word stays whole: `צ׳יפס` becomes `ציפס`, `צה"ל` becomes `צהל`, `dog's` becomes `dogs`. The exact rules are in the design, `docs/plans/llm/design/llm-api.md`.

## Agent

1. The LLM gets the filtered query as JSON data and may search or reject. A rejection is the 400. It cannot reject after a search.
2. Each search step makes one Web API call with all its new terms, however many there are. Nothing runs concurrently within a request. A term already searched is not sent again, whatever its case; a step without a new term makes no call and shows nothing. The LLM sees new products only, exact names first, then in the Web API's order, as short cleaned fields: `id`, `name`, `brand`, `category`, `subcategory`, `description`, `attributes`. Fields that are not text are left out.
3. The LLM searches again or selects ids. With one call or no search left it can only select.
4. The answer holds the products as the Web API gave them: first exact name matches (compared after filtering, ignoring case), also those the LLM left out, then the others in the LLM's order. Unknown and repeated ids are ignored. The answer ends before the first product that would take it over 262144 bytes; products are never cut or skipped. If not even the first fits, the answer is 500 `web_api_invalid`.

Nothing else the LLM writes has an effect. An answer that is not an offered action counts as a failure.

One retry per request is shared by unusable LLM answers, temporary LLM failures and lost Web API connections. Timeouts and refusals are never retried. The Web API sees at most `MAX_SEARCHES` + 1 calls per request.

Cost: at most `LLM_API_GLOBAL_RATE_PER_MINUTE` x `LLM_API_MAX_LLM_CALLS` LLM calls a minute per process, plus the burst once. An LLM call in flight cannot be recalled: after a deadline or disconnect its answer is dropped, but it is paid for and keeps its thread until it ends. While all threads are busy, searches get 503.

Repeated failures of the LLM or of the Web API make searches that need it fail at once with 500 for `LLM_API_BREAKER_SECONDS`; then one call is let through to test it. Refusals, unusable LLM answers and disconnects do not count.

## Web API contract

`web_api.py` is the only code that knows the Web API, and assumes:

- `POST {WEB_API_BASE_URL}/api/products/search`, `Content-Type: application/json`, body `{"q": ["<term>", ...]}`. `q` is always an array of 1 to 5 strings, also for one term. A product matches when it matches any of the terms, and one list comes back, not grouped by term.
- The answer is uncompressed UTF-8 JSON, an object with exactly `status_code` (equal to the HTTP status), `status_text` (string) and `results` (array of objects). 200 carries products; 404 with an empty array means none. Every other status, redirects included, is a failure.
- `id` is a string of 1 to 64 characters from `A-Z a-z 0-9 _ -`, or an integer from 0 to 2^63-1. Products without one are dropped. The other fields are passed on untouched. The LLM judges by those listed under Agent, so a product with little more than `id` and `name` is judged by its name alone.

No redirect, cookie, environment proxy or decompression is used.

## Log

One ASCII JSON object per line on standard output: `time`, `level`, `request_id` (made here), `status`, `reason`, `duration_ms`, `llm_calls`, `searches` (Web API calls made), `error_type` (an exception class name). `status` is null when nothing was answered. Refusals for `host`, `client_rate`, `open_requests`, `global_rate`, `concurrency` and `workers` are written at most once a second each, with `count` instead of the fields of a single request; a count covers the refusals since the previous line. The log never holds a query, term, product, path, address, header, exception message or stack trace.

| Reason | Meaning |
|---|---|
| `ok`, `no_results`, `irrelevant`, `empty_query` | 200, 404, 400 by the LLM, 400 by the filter |
| `host`, `path`, `method`, `media_type`, `length`, `body_timeout`, `body_too_large`, `invalid_request` | Refused request |
| `client_rate`, `global_rate` | 429 |
| `open_requests`, `concurrency`, `workers` | 503; `workers` inside a running search is 500 |
| `deadline`, `disconnected` | The request took too long; the caller left |
| `llm_timeout`, `llm_unavailable`, `llm_refused`, `llm_unusable`, `llm_breaker` | LLM failure; `_breaker` means failing fast |
| `web_api_timeout`, `web_api_unavailable`, `web_api_status`, `web_api_invalid`, `web_api_breaker` | Web API failure |
| `internal` | Unexpected error |

The server writes its own warnings, without request data, to standard error.

## Tests

The tests are in `tests/llm-api/`. They are offline and use no credentials. From the repository root, after installing:

```bash
PYTHONPATH=services/llm-api PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" -m unittest discover -v -s tests/llm-api -t tests/llm-api
```

Seams: `create_app(settings, llm=..., web_api=..., clock=...)`, `HttpWebApi(transport=...)`, `BedrockLlm(client_factory=...)`, and the two address settings for a started process.

## What other tasks must provide

Container:

- Copy `services/llm-api/` to `/srv/app` and install its `requirements.txt` with hash checking. `uv` is not needed in the image.
- Use the start command with the container's address instead of loopback, one process per container.
- A health check without HTTP (`check-listening 8000`), since there is no health route.
- Pass on `LLM_API_ALLOWED_HOSTS` and every other setting that is changed.
- Check that 256 MB of memory is enough, also while many large answers are not being read.

Server or network:

- Before public release, all four of the following. The server has no such timeout or cap, and the application does not see these connections, so enough of them use up `--limit-concurrency` and everybody else gets the server's plain text 503:
  - A header timeout: a client that sends the request line and drips or never finishes the headers is never closed.
  - An idle-connection timeout: a client that connects and sends nothing is never closed.
  - A per-client connection cap.
  - A send timeout: a client that does not read a large answer. The request deadline ends when the answer is handed to the server, which then waits for the client without a limit and keeps the answer in memory. An answer has at most 262144 bytes, which bounds that memory. Whether it still uses up `--limit-concurrency` depends on the system's socket send buffers: an answer larger than the buffer does.
- A limit on the size of request headers below the server's own, which answers 400 in plain text.
- Malformed HTTP is answered by the server in plain text.
- TLS and protection from volumetric attacks.
- A proxy that overwrites or appends `X-Forwarded-For`, listed in `LLM_API_TRUSTED_PROXIES`. Without it all shoppers behind the website are one client with one rate limit.

AWS: a model with tool use and tool choice `any`, `bedrock:InvokeModel` for the role, and a budget alarm.

Web API:

- `q` as an array of strings.
- A product matches when it matches any of the entries. If all words of all entries must match instead, a step with several terms finds little or nothing and the answer is 404, without any error. Test this before integration: a stand-in cannot show it.
- One merged list, best matches first, without duplicates, with 10 or more products a call.
- An exact product name comes first, so that the limit of the list cannot cut it off.
- The fields needed to judge relevance, not only `id` and `name`.
- An answer within 4 s.
- At least `LLM_API_GLOBAL_RATE_PER_MINUTE` x (`LLM_API_MAX_SEARCHES` + 1) calls a minute and `LLM_API_WEB_API_CONNECTIONS` at a time, besides its other callers.

## Unverified

- Search quality, speed and cost with a real model.
- The real Web API (see above what it must provide), and whether its search finds a word written with a geresh when the term lacks it.
- The AWS emulator: canned replies without a tool call make every search a 500 `llm_unusable`. A model without tool choice `any` makes it a 500 `llm_unavailable`.
- The container: none of its files was changed.

## serve.sh

`services/llm-api/serve.sh <environment>` starts the service on loopback with the flags above. The environment is required: `dev`, `integration` or `production`. Without it, or with another value, it prints its usage and exits with status 2.

| Environment | Port | Amazon Bedrock | Web API default | Required settings | Other |
|---|---|---|---|---|---|
| `dev` | 8010 | Emulator at `http://127.0.0.1:4566`, dummy credentials only | `http://127.0.0.1:8000` | none | Reloads on code changes |
| `integration` | 8011 | Real unless `AWS_ENDPOINT_URL_BEDROCK_RUNTIME` is set; costs money | `http://127.0.0.1:8001` | `AWS_REGION`, `BEDROCK_MODEL_ID` | |
| `production` | 8010 | Real only; costs money | none | `AWS_REGION`, `BEDROCK_MODEL_ID`, `WEB_API_BASE_URL`, `LLM_API_ALLOWED_HOSTS` | Put the server described above in front of it |

It creates and syncs its own environment with `uv` at `LLM_API_VENV` (default `~/.cache/htzshop/llm-api-venv`); packages that are not in `requirements.txt` are removed from it. It sets nothing else and reads no `.env` file. The container does not use it.
