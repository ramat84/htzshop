# Execution

Requires Docker Engine 28+ and Compose 2.33.1+.

```sh
git clone https://github.com/ramat84/htzshop && cd htzshop
cp .env.example .env    # optional: ANTHROPIC_API_KEY and ANTHROPIC_MODEL enable Claude
docker compose up --build --wait
```

Optional: For an OpenAI-compatible provider, set `LLM_PROVIDER=openai-compatible`, `OPENAI_COMPATIBLE_BASE_URL` and `OPENAI_COMPATIBLE_MODEL` and `OPENAI_COMPATIBLE_API_KEY`

Open http://127.0.0.1:8080/

# Catalog loading instructions.

To import the CSV file:

1. Wait for the docker containers to become ready

2. Run the import script
```sh
./scripts/csv_importer.sh migration/catalog_no_prices.csv
```

- Optional: Rename columns with flags such as `--id productID`. Add `--update` to overwrite existing IDs.
- Recomended: `./scripts/optimize.sh` uses an LLM to add Hebrew and English keywords and an English description to each product.

# Key decisions I made and the reasons behind your choices.

- **Catalog first, LLM second.** A full page of catalog matches is returned without calling the LLM, which is fast and free.
- **Grounded results.** The agent can only return products the catalog returned, and it reaches data only through the website API.
- **Server-rendered results.** PHP embeds the results in the page, so search URLs can be shared and reloaded.
- **Security.** Prepared statements, a read-only DB user, query filtering, rate and size limits, isolated networks, and secrets only in `.env`.

# How you tested the solution

Unit, API, regression, performance, browser (Chromium and Firefox) and visual tests for each part, plus a four-container integration run with `bash tests/finalize/run.sh`. All 505 checks passed. Reports are in `docs/plans/llm/qa/`.

# Known limitations and what you would improve next.
- **No caching mechanism**
- **LLM results are not traceable**
- **Code organization** - Directory structure could be organized better, should be seperated by container, and plans folder should be re-organized
- **Test uses fake LLMS** - Should use real ones
- **ENV should be optimized** - For example - The Claude variables are probobly not needed, as we use the OPENAI compatible urls
- **Skills and agents for smaller tasks** - Right now the project skills and agents are mainly used for bigger tasks

# How you worked with Claude
I've created the base:
1. A directory for original prompts for the AI work available in docs/plans/user
2. A directory for professionally ai compiled docs in docs/plans/llms
3. The agents description, and the skill to regenerate them and the local skills

And for the work, for each task I written the requirements, and ran the orchistration skill on it, which did all the needed steps.

1. planner - turns requirements into a product plan
2. designer - turns the plan to an implementation
3. implementor - implements the code
4. test-writer - create test cases and find bugs
And when finished, orchistration skill will Test the new code
