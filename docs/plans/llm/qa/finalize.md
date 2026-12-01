# Finalize verification

[Approved plan](../plans/finalize.md) · [Implementation design](../design/finalize.md)

Run the regression suites from the repository root with `bash tests/finalize/run.sh`. The runner uses local Docker projects and disposable volumes. Provider tests use local doubles. The DB sanity suite requires the supplied CSV under `migration/`.

## Acceptance coverage

| Requirement | Evidence |
| --- | --- |
| R1 | Standard Docker built all four images and brought each service to healthy status. Only web published a host port. MariaDB and the product API also reached healthy status in runsc. |
| R2 | Database syntax 2/2, unit 13/13, sanity 2/2, regression 7/7. Covers a fresh empty schema, manual import comparison for all nine stored fields across 1,000 rows, invalid input, transactional rollback and concurrency. The full-stack test rechecks a stored result after restarting MariaDB. |
| R3 | The product API was exercised against disposable MariaDB with populated, empty and unavailable states. The four-container integration verifies the agent can refine a need-based query after an empty lookup and drop an ID absent from the retrieved evidence. |
| R4 | Both full-stack tests passed. They cover no-provider keyword search, no match, and deterministic agent results for a need-based query and Hebrew, English and mixed-language inputs. The shop only contacts the LLM API. |
| R5 | `.env` is ignored, the root example covers local and Compose configuration, and local Compose startup used no live credentials. Standalone component checks cover loopback dependency configuration and dotenv precedence. |
| R6 | The updated suites retain the stable HTTP contracts and exercise the actual service chain through MariaDB. Shop checks passed 29 Python tests, 32 automation scenarios in Chromium and Firefox, and 10 Chromium visual comparisons with the original baselines. A scratch response-size mutation failed the updated shop regression as expected. |

## Suite results

The full runner exited successfully after one fix round. All 505 reported checks and suite entries passed.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Product API | 75 | 0 | 0 |
| MariaDB and importer | 24 | 0 | 0 |
| LLM API | 135 | 0 | 0 |
| Shop Python | 29 | 0 | 0 |
| Shop browser runner (42 scenarios and 3 suite entries) | 45 | 0 | 0 |
| Docker | 195 | 0 | 0 |
| Four-service integration | 2 | 0 | 0 |

The pre-update suites failed against the approved changed behavior where they expected the runtime fixture, Bedrock, the example shop catalog, or the old database schema. The combined run verified Docker coverage with 38 syntax, 119 unit, 16 regression, 14 sanity and 8 performance checks. The migrations preserve coverage of current response and startup boundaries. The startup failure found during the first QA pass is recorded below with the revised requirement. Scratch mutations verified that checks fail for missing retrieval metadata, corrupted compatible tool-call IDs, a relaxed shop body cap and dropped retrieved products.

## First fix round · Manual catalog import

The first QA pass reproduced a false healthy state when startup could not traverse the automatic catalog mount. The user changed the requirement so a fresh DB starts empty and the operator imports explicitly. Startup no longer mounts or reads the CSV. The manual importer continues to validate the file before writing products, and the integrated tests check the empty catalog followed by explicit import and restart persistence.

## Local performance observations

- The Docker performance checks observed cold and cached four-service startup in 44.1 s and 29.1 s. Idle usage for each service remained below its configured memory and process limits. Each service became healthy within 6.0 s of forced process exit.
- Re-importing the 1,000-row catalog through the explicit importer took 0.321 seconds.
- The LLM API provider-double suite observed median 0.51 ms for requests without a provider call and 2.63 ms for a two-call search.
- In the shop stand-in suite, the maximum observed response over five samples was 9.0 ms for home and 9.2 ms for 24 search results. These measurements exclude provider latency.

## Coverage limits

- Live Claude or OpenAI-compatible model relevance and latency require authorization for a live provider request. Local doubles cover protocol, refinement and grounding.
- A real Docker Sandbox microVM requires `/dev/kvm`, which is unavailable on the test host. The sandbox transfer and launcher paths can be checked with their harness.
- Browser automation ran in Chromium and Firefox, with Chromium visual snapshots. Native Safari and Edge were unavailable for this run.
- Public deployment remains outside this local verification run.
