# Search optimization

## Source

[Search optimization requirement](../../user/requirements/search-optimization.md), [Web API plan](api.md), [database plan](db.md), and [integrated search plan](finalize.md). The user also specified that the backfill must avoid locking the whole table.

## Problem and intent

Shoppers need to find relevant products using both English and Hebrew. The Web API currently requires all query terms to match substrings of existing catalog text. When that text lacks a translation or a common synonym, an otherwise relevant product can be missed and the search agent may need to try another query.

## Scope and decisions

Use two stored, AI-generated fields as additional matchable text in the Web API. Preserve the current query, matching and ranking rules. Precomputing the enrichment keeps generation outside requests and trades extra storage and backfill work for more ways to find a product. Replacing substring matching with full-text token matching could cut database work but risks changing existing matches. Adding enrichment to the agent's context would expose the fields to the LLM API and consume prompt space. The search agent, public response contracts, UI and importer workflow are outside scope.

## Requirements

- **R1** Store relevant Hebrew and English keywords and a factual English description for each enriched product, grounded in the existing catalog text. Existing products must remain searchable before enrichment. Preserve the original catalog fields.
- **R2** Provide an operator-run `scripts/optimize.sh` that uses AI to generate both fields. Process 1,000 eligible rows per iteration when available and any smaller remainder, then recheck until no eligible rows remain. A repeat run skips completed rows. Failed or invalid generations remain eligible, preserve existing values and surface a failure if the script cannot finish. The script must have a bounded failure path.
- **R3** Use a 100 ms measured acceptance target for each updated row lock, from acquisition through commit or rollback, under defined contention tests. Use atomic single-row writes without waiting for existing row locks. Report observed overruns. The backfill must never take a database-wide lock or lock the whole products table. Generate outside write transactions. A competing writer or a timed-out update must not leave partial enrichment or overwrite a completed update with stale results.
- **R4** The Web API searches both fields in addition to existing text. Keep the same normalization, all-terms substring matching, exact-name and name-term priorities, tie-break, result limits and endpoint contracts, including the retrieval response consumed by the LLM API. The new fields stay internal to the Web API and database when serving search. Exclude them from response payloads and from the search agent's model inputs.
- **R5** Compare before-and-after relevance, Web API latency, and the number of Web API and model calls per representative agent search. Record results using the same catalog, query fixtures and test conditions. Test routine cases and existing behavior as well as queries that need the added text.
- **R6** Load the OpenAI-compatible provider settings from the project root’s `.env`. Explicitly exported settings take precedence. Accept an optional `--parallel N` with a positive integer to process up to N products concurrently during each batch. Default to one worker and preserve R2 and R3 in parallel runs.

## Assumptions

- A row is eligible when either enrichment field is missing. The script is repeatable and manually invoked. Scheduled refresh and automatic regeneration after a source edit are outside scope.
- A 1,000-row iteration is the unit of backfill progress. Smaller writes within an iteration are allowed to meet the lock limit. A final partial iteration and failed work are handled explicitly.
- Speed means fewer avoidable retrieval rounds or lower end-to-end latency. SQL latency is measured separately because broader matching could cost more database time. There is no numerical improvement target in the requirement.

## Risks

- Generated terms could reduce relevance or invent details. Validate the model response and check bilingual fixtures that include near matches and distractors.
- Extra matchable text could increase query time. Compare with the existing search at representative catalog sizes and preserve current API timeouts.
- MariaDB checks statement timeouts at intervals. The owner approved a measured target under defined contention tests. Verify acquisition-to-release through commit or rollback and report overruns.
- Use isolated MariaDB and a deterministic provider double for routine verification. Real model quality, cost and end-to-end latency need a separately authorized live run.

## Done when

| Criterion | Observable result | Requirements |
|---|---|---|
| AC1 | Given existing rows and a new catalog, applying schema setup preserves existing data and both catalogs support storing the two fields. An unenriched row still matches a legacy query. | R1 |
| AC2 | Given 2,005 eligible products, a deterministic provider yields relevant keywords in both languages and a factual English description. The script processes batches of 1,000, 1,000 and 5, confirms exhaustion, and a rerun does no generation for completed rows. | R1, R2 |
| AC3 | Given malformed generation, provider failure, interruption or a write conflict, the script preserves valid stored results, reports unresolved work, and a later run can finish the remaining eligible rows. | R2, R3 |
| AC4 | Given a slow provider and competing database sessions, measure actual update lock duration through release. Each measured update lock stays within 100 ms in the defined contention tests. Record any overrun as a failed check. Unrelated writes and reads can proceed, and the backfill avoids database-wide and whole-table locks. | R3 |
| AC5 | Given fixtures with Hebrew and English keyword-only matches, English-description-only matches, mixed terms and incomplete matches, the Web API returns the intended products and requires every term to match. Legacy exact-name ranking, tie-breaks, limits, validation, random responses and empty-result behavior pass regression checks. | R4 |
| AC6 | Given distinctive values in each new field, a search can retrieve the row through those values while both Web API response forms and captured search agent model payloads omit the fields and their stored values. Use separate queries for retrieval and payload inspection. | R4 |
| AC7 | Given the same catalog and representative query set before and after enrichment, results show improved bilingual retrieval on the target cases and document latency and search-round differences against baseline. Record the evidence and any case where speed does not improve. | R5 |
| AC8 | Given provider settings in the project root’s `.env`, running the script with `--parallel 3` loads them and processes eligible products concurrently without duplicating work. Exported settings override the file. Omitting the flag uses one worker. A missing or invalid worker count exits with a usage error. | R2, R3, R6 |
