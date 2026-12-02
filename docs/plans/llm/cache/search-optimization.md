# Search optimization planning cache

- **Question** Which orchestration mode applies? **Answer** User involved. **Source** User.
- **Question** Should the search agent receive the enrichment fields? **Answer** The fields must stay out of the LLM API. **Source** Requirement.
- **Question** What does keeping the same Web API logic entail? **Answer** Preserve the current all-terms substring match, ranking, query handling and response contracts while adding searchable text. **Source** Planner, based on the Web API repository code and requirement.
- **Question** Can a 1,000-row iteration use smaller database writes? **Answer** The plan assumes it can, to accommodate the per-row lock limit. **Source** Planner.
- **Question** Does the lock restriction extend to the whole products table? **Answer** Yes. The backfill must avoid both database-wide and whole-table locks. **Source** User.
- **Question** Can 100 ms be a measured target under defined contention tests? **Answer** Approved, with atomic no-wait single-row writes, reported overruns and both broad-lock prohibitions. **Source** User.
- **Question** Where does the optimizer get its provider settings, and how is concurrency enabled? **Answer** Use the project root’s `.env` and accept `--parallel N` for concurrent updates. **Source** Requirement.
- **Question** What are the defaults and precedence? **Answer** Exported settings override `.env`, and omitting the flag uses one worker. **Source** Existing optimizer behavior.
