# API planning cache

| Question | Answer | Source |
| --- | --- | --- |
| How should the orchestration run? | User involved. Review and approval after each stage and before fix rounds. | User |
| What data should the standalone API use while the database connection is out of scope? | Use a small test fixture only. | User |
| Which backend is in scope? | Python with FastAPI. The website, Docker and LLM API are separate. | API requirement |
| How is search input submitted? | Assume a JSON body with string field `q`. | Planner |
