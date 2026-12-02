# htzshop

## Requires
- Docker Engine 28+
- Compose 2.33.1+.

## Execution


```sh
git clone https://github.com/ramat84/htzshop && cd htzshop
cp .env.example .env
docker compose up --build --wait
```

Optional: For an OpenAI-compatible provider, set `LLM_PROVIDER=openai-compatible`, `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_MODEL` and `OPENAI_COMPATIBLE_API_KEY`.

Open http://127.0.0.1:8080/

## Catalog loading instructions

To import the CSV file:

**Important:** Make sure that the Docker containers are ready before importing.

```sh
./scripts/csv_importer.sh migration/catalog_no_prices.csv
```

- **Optional**: Rename columns with flags such as `--id productID`. Add `--update` to overwrite existing IDs.
- **Recommended**: `./scripts/optimize.sh --parallel 4` uses an LLM to add Hebrew and English keywords and an English description to each product.

## Key decisions

- **Catalog first, LLM second.** A full page of catalog matches is returned without calling the LLM, which is fast and free.
- **Grounded results.** The agent can only return products the catalog returned, and it reaches data only through the website API.
- **Server-rendered results.** PHP embeds the results in the page, so search URLs can be shared and reloaded.
- **Security.** Prepared statements, a read-only DB user, query filtering, rate and size limits, isolated networks, and secrets only in `.env`.

## Testing

Unit, API, regression, performance, browser (Chromium and Firefox) and visual tests for each part, plus a four-container integration run with `bash tests/finalize/run.sh`. All 505 checks passed. Reports are in `docs/plans/llm/qa/`.

## Known limitations and next steps

- **No caching mechanism** - Design and create a caching mechanism.
- **LLM results are not traceable** - Make them traceable or use a service that offers that option.
- **No LLM statistics mechanism** - Create or use an existing mechanism to send search data to an analytics system.
- **Code organization** - The directory structure could be organized better, should be separated by container, and the plans folder should be reorganized.
- **Tests use fake LLMs** - Should use real ones.
- **ENV should be optimized** - For example, the Claude variables are probably not needed, as we use the OpenAI-compatible URLs.
- **Skills and agents for smaller tasks** - Right now the project skills and agents are mainly used for bigger tasks.

## Working with Claude

I set up the groundwork first:

1. `docs/plans/user/` holds my original prompts.
2. `docs/plans/llm/` holds the AI-generated plans, designs and QA reports.
3. Agent definitions, a skill that regenerates them, and the project's local skills.

For each task, I wrote the requirements and ran the orchestration skill, which runs these agents in order:

1. planner - turns requirements into a product plan
2. designer - turns the plan into a technical design
3. implementor - implements the code
4. test-writer - creates test cases and finds bugs

When finished, the orchestration skill will test the new code.
