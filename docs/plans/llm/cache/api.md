# API planning cache

| Question | Answer | Source |
| --- | --- | --- |
| How should the orchestration run? | Review material changes or blockers. Continue through routine stages. | User |
| What data should the standalone API use while the database connection is out of scope? | Use a small test fixture only. | User |
| Which backend is in scope? | Python with FastAPI. The website, Docker and LLM API are separate. | API requirement |
| How is search input submitted? | Use a JSON body with `q` as a string or array of up to 20 strings. The requirement defines the types and array limit. | API requirement and planner |
| How are array entries searched? | Join entries with one ASCII space and make one lookup. Apply the existing 256-code-point limit per string and 4096-byte limit per body. Treat an empty array as an empty search. | Planner, consistent with the current API behavior |
