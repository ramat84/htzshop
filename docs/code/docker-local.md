# Docker local startup

Use Docker Engine 28 or later and Docker Compose 2.33.1 or later. From the repository root:

```bash
docker compose config -q
docker compose up --build --wait
```

Compose builds and runs all four service images for `linux/amd64`. For a direct build, pass `--platform linux/amd64` to `docker buildx build` along with the service's `--target`. Package managers run inside the target images and select packages for that platform.

Open http://127.0.0.1:8080/. The first start applies the schema and leaves a fresh database volume empty. Run `./scripts/csv_importer.sh migration/catalog_no_prices.csv` to load that CSV when it is available. See [database startup and import](db.md) for other CSV paths and update options.

The default stack uses Docker's standard runtime and service DNS. With provider settings unset, search uses the catalog directly in keyword mode. Set `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` to enable Claude. For an OpenAI-compatible provider, set `LLM_PROVIDER=openai-compatible`, `OPENAI_COMPATIBLE_BASE_URL` and `OPENAI_COMPATIBLE_MODEL`, and supply `OPENAI_COMPATIBLE_API_KEY` if the provider requires it. The URL must use HTTPS unless `LLM_FORCE_HTTP=true`. Only the LLM API receives these settings.

```bash
./scripts/start.sh --dev
```

The launcher forces keyword mode and isolates the LLM API's provider network in dev. It takes down the previous stack before applying mode or subnet changes, preserving the database and reader credential volumes. Compose can use the same keyword settings with `--env-file docker/modes/dev.env`. If the repository has a root `.env`, put `--env-file .env` first. Shell settings take precedence over Compose env files. See [sandbox startup](docker-sandbox.md) for explicit sandbox selection.

## Configuration

Copy `.env.example` to the ignored root `.env` to override defaults. `COMPOSE_PROJECT_NAME` changes the container, network and volume names. `SUBNET_PREFIX` defaults to `10.213`. Use a different two-octet prefix if this address range is already in use. Image tags retain the `htzshop/<service>:local` names.

The shop publishes `WEB_PORT` (8080 by default) on `WEB_BIND_ADDRESS` (127.0.0.1). `HTZSHOP_BASE_PATH` can mount the shop at a prefix such as `/shop`. The shop reaches the LLM API at `LLM_API_BASE_URL` (default `http://llm-api:8000`). The LLM API reaches the product API at `WEB_API_BASE_URL` (default `http://website-api:8080`). When customizing `LLM_API_ALLOWED_HOSTS`, include `llm-api` for the Compose health probe and the default shop connection.

Only MariaDB receives `DB_ROOT_PASSWORD` and `DB_PASSWORD` when explicitly supplied. The product API uses the reader credential through a read-only named volume. A legacy `SECRETS_DIR/db_root_password` remains supported. MariaDB mounts the legacy secrets directory read-only. Compose creates the bind source directory if needed. The product API's standalone `DB_HOST` and `DB_PORT` setting can point to a separately managed database.

## Networks and service readiness

| Network | Subnet suffix | Members |
|---|---|---|
| `edge` | `.1.0/24` | Shop HTTP listener |
| `web_llm` | `.2.0/24` | Shop to LLM API on port 8000 |
| `llm_api` | `.5.0/24` | LLM API to product API on port 8080 |
| `api_db` | `.6.0/24` | Product API to MariaDB on port 3306 |
| `llm_upstream` | `.7.0/24` | LLM API provider egress, isolated in dev |

The three service links use isolated bridges. Only the shop publishes a host port. The APIs bind to the interface shared with their caller. MariaDB reports ready after schema and account setup. The product and LLM APIs then report readiness through their internal HTTP endpoints before the shop starts.

Each service has a read-only root filesystem and bounded memory, CPU, processes and temporary storage. The DB wrapper starts as root with four capabilities for credential staging and then switches to UID 999. The web and API services run as non-root users with all capabilities dropped.

```bash
docker compose ps
docker compose logs db website-api llm-api web
docker compose down
```

`docker compose down` preserves the named volumes. Moving an existing data volume to a new Compose project requires retaining access to its bootstrap root credential.
