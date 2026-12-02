# Judge LLM for LLM API tests — design

## Intent

The `tests/llm-api` suite drives every model call through a scripted stand-in, so it never shows how a real model behaves. The user wants the existing tests, not new ones, to optionally run against the real provider configured in `.env`. Because a real model's output can't be asserted exactly, a separate judge model grades the outcome.

## Goals

- One switch, set in `.env`, turns on real-model testing. Without it, the suite behaves exactly as today.
- The existing tests that play a normal, well-behaved model run against the real provider when the switch is on.
- A judge model, reached through an OpenAI-compatible API, decides whether the real model's answer is acceptable.

## Non-goals

- No new test cases or files beyond the shared support needed for the switch and the judge.
- Tests that script a misbehaving model stay on the stand-in. These cover invented or repeated IDs, malformed JSON, refusals, cut-off answers, throttling, slow responses, deadlines, circuit breaking, injected catalog instructions, and size caps. A real model can't misbehave on demand.
- The catalog is not replaced; it stays a stand-in with known products.

## Anti-goals

- A real-model run must never silently fall back to the stand-in. If it did, a green run would no longer prove anything.
- The default run (judge not configured) must not need network access, credentials or extra time.
- Secret values from `.env` must never appear in test output, logs or committed files.

## Configuration

Add these to `.env.example` as blank, commented entries with one-line explanations, in the style of the file:

| Variable | Meaning |
|---|---|
| `JUDGE_LLM_BASE_URL` | The judge's OpenAI-compatible API root, including its version path (often `/v1`). |
| `JUDGE_LLM_MODEL` | The model ID the judge server exposes. |
| `JUDGE_LLM_API_KEY` | Optional. Leave it blank for a server that accepts unauthenticated requests. |

Real-model mode is on when `JUDGE_LLM_BASE_URL` and `JUDGE_LLM_MODEL` are both non-empty. Values are read from the repository-root `.env`, and shell variables take precedence, matching the existing convention. The model under test comes from the existing provider settings in `.env` (`LLM_PROVIDER` and that provider's variables, plus `LLM_FORCE_HTTP`).

These are test-only settings. The service must not read them. The existing check that documented names equal the settings the service reads covers `docs/code/llm-api.md`'s service settings table, so the judge variables are documented in a separate test section, not in that table.

## Behavior in real-model mode

Tests that switch are those where the stand-in plays a normal model, about ten of them. Examples include the full search returning selected products, no match giving 404, the agent message explaining found products or suggesting terms, the irrelevant query, the documented example request, and the stop-signal-after-search case. The builder picks the final list by this rule: **a test switches only if a well-behaved real model could be expected to pass it**.

For a switched test:

- The service starts with the real provider settings from `.env`, through the production factory rather than the Claude-only test factory. The catalog stand-in is unchanged.
- Checks that don't depend on the model stay strict: status code, response shape, every returned ID existing in the catalog, no duplicates, exact-name match first, and the message being present where expected.
- Checks on which products came back and in what order are replaced by a judge verdict. The judge gets the user's query, the catalog products the stand-in offers, and the service's response (products and message). It must reply with JSON `{"pass": bool, "reason": str}`. Requests use temperature 0. A `false` verdict fails the test and prints the reason.
- If the provider or the judge can't be reached, or the judge's reply isn't valid JSON in that shape, the test fails with a message naming which component broke.

Without the judge configured, every test runs unchanged with its current exact assertions.

## Approaches considered

1. **Only the normal-model tests switch, and a judge grades them** (chosen). This keeps the strict misbehavior coverage and gives a meaningful real-model signal.
2. **Every stand-in test switches.** Rejected: the misbehavior tests would become flaky or silently stop testing their cases.
3. **A boolean `LLM_TESTS_USE_REAL_LLM` flag with loosened hand-written assertions.** Rejected by the user in favor of the judge, whose configuration doubles as the switch.

## Documentation

Describe the judge variables, what real-model mode does, and that it may incur provider charges in the Verification section of `docs/code/llm-api.md`.

## Left to the builder

- The exact list of switched tests, following the rule above.
- The judge prompt wording, and the HTTP client used for the judge (it lives in test support code).
- How `.env` is parsed in test support (no new dependency if avoidable).
- Timeouts for real-model and judge calls, which must be generous enough for a local model.
