# QA: llm-api

## Run

From the repository root, after the installation in `docs/code/llm-api.md`:

```bash
PYTHONPATH=services/llm-api PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" -m unittest discover -v -s tests/llm-api -t tests/llm-api
```

Offline: loopback stand-ins and dummy credentials only. Result: 140 of 140 pass, none skipped. Before `serve.sh` was added, 135 of 135 passed in two consecutive runs and in a clean copy installed with the documented uv commands.

| Type | Passed | Failed | Notes |
|---|---:|---:|---|
| unit | 52 | 0 | |
| api | 29 | 0 | Real service process over HTTP |
| sanity | 37 | 0 | Includes `serve.sh` and the documentation's examples |
| regression | 8 | 0 | Connection closing, disclosure, retry, import |
| syntax | 9 | 0 | |
| performance | 5 | 0 | Medians 0.5 ms (no LLM call) and 3.5 ms (two-call search) with stand-ins; memory flat under a refused flood |
| automation, visual | | | Do not apply: no pages |

30 distinct mutations of the service in a scratch copy: 28 caught, 2 equivalent (`break` to `continue` in the size cap; `docs_url` without a schema).

## Acceptance criteria

| Criteria | Result |
|---|---|
| AC1 to AC19 | Verified with stand-ins. Parts checked only by the implementor's scratch scripts, with no committed test: slow Web API and LLM timeouts (AC11, AC12), a disconnect during the Web API call (AC15), the declared 100 MB body (AC14), memory with 130 unread answers |
| AC20 | Verified by inspection: no database access, Docker and server configuration unchanged, import opens no connection |
| AC21 | Verified in a clean copy. The service's start follows the documented command and `serve.sh` |

Every criterion is checked against stand-ins for Bedrock and the Web API, as the plan says. Real search quality is not part of any criterion and is unverified.

## Bugs

Found by the implementor and fixed before step 4, pinned by regression tests:

1. High. After a refused request with an unread body, the server kept the connection open forever; about 130 of them locked out everyone. Every response now closes the connection.
2. Medium. Unread answers of about 1.5 MB pushed memory over 256 MB. Answers are limited to 256 KiB.

Step 4 found no application bug. Test errors (a byte-exact JSON comparison, a stand-in's answer over the size limit, an incomplete sanity module) were corrected in the tests.

## Not covered

- The real Web API. As committed it joins the terms of an array into one query that must match every word, so a step with several terms finds little or nothing and answers 404. It must match any term first. It also returns only `id`, `name`, `price` and `image_url`, which weakens need-based search.
- A real model, the AWS emulator, HTTPS endpoints, the container and its 256 MB limit.
- Idle connections, unfinished request headers and unread answers on small socket buffers lock out the service. Only a server or network layer can stop them; see `docs/code/llm-api.md`.
- The test types other than sanity were written and checked by one session, because the per-type writers were stopped by a usage limit. They are leaner than planned.
- Types and style: no linter or type checker was available; syntax, names and annotations are checked by the syntax tests.
