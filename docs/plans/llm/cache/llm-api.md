# Cache: llm-api

## Questions

| Question | Answer | Who |
|---|---|---|
| Run mode? | User involved at first; from step 3 on, continue without approval per stage and stop only for an important change or finding (2026-12-01) | user |
| What does the LLM do after the searches return? | Search, judge, pick: a bounded agent that may retry and selects product ids (2026-12-01) | user |
| Which LLM service and model? | Amazon Bedrock Runtime; region and model from settings | requirement (`docker.md`) |
| Why is it needed, and for whom? | Intent search for shoppers | requirement (`product.md`) |
| Which Web API call? | `POST /api/products/search` | requirement |
| How is `q` encoded, in both APIs? | JSON body | you |
| HTTP status against body `status_code`? | Equal | you |
| 400 format? | Same three fields, empty `results` | you |
| How far does slow-call and DDoS protection go? | What the application can do; the rest is server and network, out of scope | requirement, you |
| How are tests run without the Web API and Bedrock? | Offline stand-ins | you |
| Geresh, gershayim, quotes and apostrophes inside a word: split or join? | Join: dropped without a space between two letters (2026-12-01) | user |
| May the LLM reject a query after it has searched? | No, only before its first search (2026-12-01) | user |
| May the 24 pinned packages be installed? | Yes, into a virtual environment outside the repository (2026-12-01) | user |
| Which tool handles the virtual environment and Python packages? | uv (2026-12-01) | user |
| Keep connections open after an answer? | No: every answer closes it, because a held connection could lock out the service | you |
| How large may an answer be? | 256 KiB, because unread answers exceeded the container's memory | you |
| `api.md` now allows `q` as a string or an array. How is the Web API called? | One call per search step, all terms as one array, matching any, one merged list (2026-12-01) | user |
| How is the service started per environment? | `services/llm-api/serve.sh` with one required parameter: `dev`, `integration` or `production` (2026-12-01) | user |

## Web calls

None.
