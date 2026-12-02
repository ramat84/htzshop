# Search optimization QA

Run `bash tests/search-optimization/run.sh` with the local `htzshop/db:local` image and Python 3.14 environments that already have the pinned product and LLM API dependencies. The run uses a disposable Compose project and database volume, and exposes that database only on an ephemeral loopback port. Set `SEARCH_OPTIMIZATION_PYTHON` for the product API test interpreter, `SEARCH_OPTIMIZATION_LLM_PYTHON` for the LLM API test interpreter if separate, and `SEARCH_OPTIMIZATION_EXTRA_PYTHONPATH` to make existing LLM dependencies available to tests that run both apps in process. Pass one or more test type directories as arguments for a focused run.

## Test results

| Type | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Syntax | 1 | 0 | 0 |
| Unit | 4 | 0 | 0 |
| Sanity | 2 | 0 | 0 |
| Regression | 9 | 0 | 0 |
| API | 10 | 0 | 0 |
| Performance | 7 | 0 | 0 |

All 33 feature tests passed across the six test types. The combined run exited 0, including the existing Web API, database and LLM API suites, and removed its disposable database resources.

Subsequent focused checks for the CLI changes passed five sanity tests and one parallel regression test. The totals above describe the original full run.

## Acceptance coverage

| Criterion | Evidence |
| --- | --- |
| AC1 | Fresh schema has both nullable columns with the expected collation and limits. Restart upgrades a legacy table on the same volume and preserves the nine original fields byte for byte. A second restart retains enrichment. Legacy queries match rows with NULL enrichment. |
| AC2 | The command processed 2,005 eligible products in 1,000, 1,000 and 5 row pages, confirmed exhaustion, and generated no further fields on repeat. The test inspected requests and checked stored bilingual terms and descriptions against fixture data. |
| AC3 | Tests exercised malformed and oversized responses, provider errors and deadline, interruption, concurrent source edits, competing completed updates, and row lock conflicts. Committed fields survived and incomplete rows were eligible for replay. The existing CSV importer preserved enrichment with and without update mode. |
| AC4 | Isolated MariaDB confirmed no-wait conflicts and unrelated reads and writes. The SQL log, session settings and execution plan established primary-key updates and no whole-table or database-wide lock operations in the backfill. Independent locking reads confirmed release after injected rollback. |
| AC5 | Product API integration covered the new match text in both languages, mixed and missing terms, case and query filtering, exact-name and name-term ranking, tie-breaks, limits, validation, random sampling and empty results. |
| AC6 | Unique stored values retrieved the expected row. Independent legacy queries showed that both Web API response forms and captured search agent model input omitted the new fields and their stored values. |
| AC7 | Paired tests compared the same catalog and queries using the original SQL, the updated SQL with NULL enrichment, and the enriched catalog. Both targeted queries moved from zero Web API hits to one relevant hit at rank 1. The two legacy queries kept their result IDs and ranks. |
| AC8 | CLI checks covered root `.env` loading with `--parallel 3`, exported overrides and invalid counts. On disposable MariaDB, three fixture requests overlapped and each of six eligible rows was generated and written once. |

## Migration metadata locking

A separate disposable MariaDB run enabled the metadata lock instrument and held a read transaction open on the legacy products table. The migration requested an exclusive table metadata lock while the read transaction held its shared lock. After the reader committed, the migration completed and preserved the fixture row with both new fields NULL. The backfill does no schema work.

## Lock measurements

On isolated MariaDB 13.1.2, the measured upper bounds included client overhead. Timings for successful writes ran from submission through acknowledgement. Rollback timings ran through an independent session confirming that the writer had exited and that a locking read could acquire the record.

| Case | Repetitions | Range (ms) |
| --- | ---: | ---: |
| Uncontended commit | 20 | 1.028–1.933 |
| Unrelated commit while another row was locked | 20 | 1.047–1.659 |
| Injected rollback through independent confirmation | 20 | 17.107–17.627 |
| Busy acknowledgement while the competing lock remained held | 20 | 0.217–0.396 |

The focused run recorded zero acceptance overruns. A diagnostic delayed acknowledgement after commit and triggered both expected warnings at 111.570 ms and 111.675 ms. Busy acknowledgements measure rejection time. Exact engine acquisition and release instants were unavailable. The conservative acknowledgement bounds support the approved 100 ms target in these tested scenarios.

## Search measurements

Focused run on MariaDB 13.1.2 and Python 3.14.10 on Linux amd64. The catalog had 3,002 rows. Each query and phase used 5 warmups and 30 samples. The agent used a deterministic provider and in-process HTTP transport with asyncio debug mode. SQL timing includes prepared statement execution and fetch on a warm connection. Timing cells show median / p95 in milliseconds.

| Query | Phase | SQL | Web API | Agent | Web / model calls |
| --- | --- | ---: | ---: | ---: | ---: |
| לחיצה panini | Original SQL | 6.69 / 7.08 | 31.57 / 35.05 | 99.26 / 104.01 | 3 / 3 |
| לחיצה panini | Updated SQL, NULL fields | 7.37 / 8.22 | 33.20 / 38.91 | 105.63 / 113.98 | 3 / 3 |
| לחיצה panini | Enriched | 8.54 / 9.76 | 33.85 / 35.48 | 70.66 / 74.24 | 2 / 2 |
| מכבש ridged | Original SQL | 6.70 / 7.58 | 31.39 / 34.23 | 100.78 / 106.84 | 3 / 3 |
| מכבש ridged | Updated SQL, NULL fields | 7.21 / 8.43 | 32.33 / 36.16 | 102.81 / 107.06 | 3 / 3 |
| מכבש ridged | Enriched | 8.74 / 9.61 | 34.97 / 37.41 | 72.92 / 78.42 | 2 / 2 |
| טוסטר לחיצה | Original SQL | 6.87 / 7.99 | 31.92 / 34.92 | 68.50 / 73.22 | 2 / 2 |
| טוסטר לחיצה | Updated SQL, NULL fields | 7.33 / 7.92 | 32.29 / 34.74 | 69.17 / 71.55 | 2 / 2 |
| טוסטר לחיצה | Enriched | 8.72 / 9.32 | 34.30 / 37.16 | 73.41 / 79.47 | 2 / 2 |
| Saucepan | Original SQL | 5.64 / 6.40 | 30.35 / 32.33 | 65.92 / 68.77 | 2 / 2 |
| Saucepan | Updated SQL, NULL fields | 6.10 / 7.17 | 31.34 / 34.54 | 68.74 / 71.91 | 2 / 2 |
| Saucepan | Enriched | 5.83 / 7.83 | 31.10 / 32.20 | 68.79 / 71.69 | 2 / 2 |

Both bilingual queries expected product `100001`. They returned no Web API result in either baseline and returned `100001` at rank 1 after enrichment. The Hebrew legacy query returned `100001` and `100002` at ranks 1 and 2 in all phases. The Saucepan query returned `101000` and `101001` at ranks 1 and 2 in all phases.

Both bilingual targets reduced agent calls and latency. Both legacy queries had slightly higher median agent latency after enrichment. Compared with the original query, enriched SQL medians rose across all four cases.

## Test sensitivity and gaps

Scratch mutations reduced column width, disabled Hebrew validation, removed the enrichment predicate, and changed row-lock waiting from zero to one second. The matching schema, provider unit, canary API, search comparison and contention assertions failed as expected.

The first regression baseline exposed the old database assertion that enumerated nine columns. It now checks all eleven while preserving the original schema assertions. An initial suite run also failed to start the existing LLM test subprocess because the selected Python lacked its dependencies. The harness supports its existing dedicated interpreter.

Browser automation and visual comparisons were inapplicable to this backend-only change. Provider quality, cost and real-provider latency require a separately authorized live run. The isolated tests used synthetic products and local providers.

## Final verification issue

The final full run passed all 255 existing tests and the feature syntax, unit, sanity and nine backfill tests. The combined command exited 1. The subsequent API suite had 13 assertion failures across ten test methods, and the performance suite had one connection error. Both failures occurred after the legacy upgrade test restarted the disposable database twice. Socket-based verification continued to work, but a client connecting to the cached loopback port received connection refused (MariaDB error 2003).

The harness originally resolved the ephemeral port once at startup. On a second disposable deployment, Docker changed the port from 32797 to 32798 after restart. The old port refused a TCP connection and the new one accepted it. The harness now refreshes the port before each test group. The application code was unaffected.

The corrected final run exited 0 with 288 tests passed and no skips. The largest measured lock-release bound in that run was 17.469 ms. The disposable database resources were removed. One fix round resolved the test harness failure.
