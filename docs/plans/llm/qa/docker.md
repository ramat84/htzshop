# Test and bug report: Docker infrastructure

## Ubuntu 26.04 LTS verification (2026-12-02)

- `docker compose config --quiet` passed. The Docker syntax suite ran 38 tests and all passed.
- AC19 passed. The `linux/amd64` DB target built successfully. Inspection of `/etc/os-release` reported `ID=ubuntu` and `VERSION_ID="26.04"` (Ubuntu 26.04.1 LTS). The MariaDB binary reported 13.1.2, accepted the configured AIO option in help mode, and the image retained the expected MySQL UID/GID of `999:999`.
- Full stack startup, the runtime sanity suite and upgrades of existing DB volumes were outside this verification. The image inspection ran with networking disabled and bypassed the service entrypoint.

## Run

```bash
python3 -m unittest discover --start-directory tests/docker --top-level-directory tests/docker --verbose
```

Final run (after fix round 1), on a `runsc` engine: 618 tests in 1424 s. 617 passed, 0 failed, 1 skipped, 0 errors.

| Type | Tests | Passed | Failed | Skipped |
|---|---|---|---|---|
| unit | 224 | 224 | 0 | 0 |
| syntax | 189 | 189 | 0 | 0 |
| sanity | 70 | 69 | 0 | 1 |
| regression | 126 | 126 | 0 | 0 |
| performance | 9 | 9 | 0 | 0 |

Run 1, before any fix: 591 tests, 7 failed (12 failures counting subtests), 1 skipped.

Not written, because the plan forbids testing the API, the database and the web pages: `automation`, `api`, `visual`. No test sends an HTTP request, connects to port 3306, runs a query, calls Bedrock or runs a real sandbox.

No failures existed before these tests: there was no earlier suite.

## Bugs

All four are fixed in round 1 and verified. The sections below describe them as found.

### B1 (medium, security): a multi-line value overrides settings in `scripts/start.sh`

- **Covers:** R15, R21, R22.
- **Steps:** `CONTAINER_RUNTIME` unset, engine lists `runsc`. Set an unrelated variable, in the environment or `.env`, that sorts before `CONTAINER_RUNTIME` and contains the line `CONTAINER_RUNTIME=runc` (for example `APP_NOTES=$'x\nCONTAINER_RUNTIME=runc'`). Run `./scripts/start.sh --dev`.
- **Expected:** gVisor is used; only an explicit `CONTAINER_RUNTIME=runc` means unsandboxed.
- **Actual:** prints `sandbox: none (CONTAINER_RUNTIME=runc was set explicitly)` and starts on the host with `runc`. In the same way `CONTAINER_RUNTIME=$'runc\nabsent'` passes as `runc`, and an unrelated value can satisfy a missing `AWS_REGION` or `BEDROCK_MODEL_ID`.
- **Cause:** settings are read line by line from `docker compose config --environment`, which prints multi-line values raw. The design prescribes this method (start.sh, step 3).
- **Tests:** `unit/test_start_checks.py`, `MultilineValueTests` (4 tests).

### B2 (medium): engine wait in `scripts/start-sandbox.sh` has no bound on a single call

- **Covers:** R21. Design: "Wait up to 120 s".
- **Steps:** an `sbx exec <name> docker info` that never returns.
- **Expected:** exit 3 after 120 s.
- **Actual (by reading, not executed):** the deadline is checked only between calls, so the script waits forever.
- **Tests:** `unit/test_sandbox_bounded.py`. The first fix still hung when a descendant held the output pipe; the second ends the whole process group.

### B3 (low to medium): reverse reachability by name is documented wrongly for `runc`

- **Covers:** R8 (accepted limit), AC18.
- **Steps:** start with `CONTAINER_RUNTIME=runc`; run listeners on all addresses on a spare port; connect by name in the refused directions.
- **Expected:** design and `docs/code/docker-local.md` say reachable "by address, though not by name".
- **Actual:** under `runc` the engine's resolver answers for peers on shared networks, so the same six directions also connect by name. Nothing beyond those six pairs is reachable, and the R8 matrix holds with documented listen addresses. Under `runsc` the wording is right. Docker Sandbox mode uses `runc`, so the same is expected there (not run).
- **Tests:** `regression`, `test_limit_listeners_on_all_addresses_by_name_stay_within_allowed_pairs` in `RuncDevIsolationTest` and `RuncNonDevIsolationTest`.
- **Cause:** design error. Correct the design and document first; the test's expectation then follows the corrected design.

### B4 (low): locale-dependent validation in `scripts/start-sandbox.sh`

- **Covers:** R21 (design step 2).
- **Steps:** `LANG=en_US.UTF-8`, `AWS_REGION=éu-west-1`, sandbox start.
- **Expected:** exit 2.
- **Actual:** accepted and written to the sandbox's `.env` (also `²`, `５０`, `ß`).
- **Test:** `unit/test_sandbox_prerequisites.py`, `test_non_ascii_letters_and_digits_are_rejected_in_a_utf8_locale`. Effective only where that locale exists.

## Acceptance criteria

| AC | Result | Where, and what is missing |
|---|---|---|
| AC1 | pass | sanity, performance |
| AC2 | pass | syntax, sanity. Third-party `.py` files of the AWS SDK are allowed by the owner |
| AC3 | pass | sanity, syntax. PHP passing by configuration only (no request allowed) |
| AC4 | pass | regression, both runtimes and modes |
| AC5 | pass | regression, full matrix by name, address and UDP, both runtimes and modes; documented limit per runtime |
| AC6 | pass | regression; changed range on the default runtime only |
| AC7 | pass | regression, with a positive control |
| AC8 | pass | sanity |
| AC9 | pass | syntax (rendered), regression (running) |
| AC10 | pass | unit, syntax, sanity, including multi-line values (B1 fixed) |
| AC11 | pass | sanity, performance (about 6 s; bound 90 s) |
| AC12 | pass | sanity |
| AC13 | pass | sanity, syntax. Git-tracked checks become effective once the files are committed |
| AC14 | pass | Syntax. The recorded run verified that every base supports `linux/amd64`. |
| AC15 | pass | sanity, regression, and a final documented start from a clean copy |
| AC16 | **unverified** | "Neither" half and the sequence of `sbx` calls pass with shims (unit). The real sandbox half has not been run; the owner decided to keep it unverified |
| AC17 | **unverified** | Substitute passes: rendered default is `runsc`, and an absent runtime starts nothing. The literal test is skipped because the engine has `runsc` |
| AC18 | pass | syntax (B3 fixed) |

## Proof that tests can fail

Each type was run against scratch copies with broken behaviour and turned red. Exceptions:

- The check that PHP build leftovers are removed: its mutation was invalid, so it is unproven.
- The 600 s bound of the cold build: proven only with mocked times; the cached-start mutation failed on health, not on elapsed time.
- Git file-mode and `ls-files` checks: vacuous until the files are committed.
- The fix round 1 unit mutations were run by the unit writer and not repeated independently.
- `test_publication`, matrix and start-up mutations were run on one runtime each.

## Observations, not bugs

- `docker compose --profile '*'` (or `template`) fails, because the template services have no image.
- `phar` stays in the PHP images, and the emulator's base image bundles a `pip` wheel (`ensurepip`). Neither is on the design's removal list.
- The AWS SDK does not read `AWS_REGION`; the LLM API task must pass `region_name`.
- `start.sh` exits with the status `docker compose up` returns (it uses `exec`); the design's table says 1. Compose returned 1 in the cases tried.
- Plain Compose accepts any runtime name in `CONTAINER_RUNTIME`, including another alias of `runc`; only `start.sh` restricts it.

## Gaps

- Never executed: a real Docker Sandbox, an engine without `runsc`, the minimum Docker and Compose versions, AWS, macOS.
- The emulator's Bedrock support and real Bedrock, because no request is allowed.
- Cold build time excludes base image downloads; performance was measured only in dev mode under `runsc`.
- Tests that need internet or a non-loopback resolver file skip where the host has none.

## Incidents during testing

- Three files in `tests/docker/performance/` disappeared while being written. No recorded command of this run removed them; the cause is unknown. Restored from a copy with the owner's agreement; hashes were unchanged after the full run.
- After the first full run of fix round 1, a test network survived a `docker compose down` that had returned success. Not reproduced in six repeats; cause unknown. The test cleanup now verifies removal, retries once and fails otherwise. `start.sh` relies on the same `down`, so a surviving `llm_upstream` after a mode change is a possible, unobserved risk.
