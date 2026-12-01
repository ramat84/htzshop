# Docker sandbox startup

Request a sandbox explicitly with either command:

```bash
./scripts/start.sh --sandbox --dev
CONTAINER_RUNTIME=runsc ./scripts/start.sh
```

The launcher checks the current Docker engine for `runsc`. A registered runtime selects gVisor through `docker-compose.runsc.yml`. Startup errors from that runtime surface directly. If the runtime is unavailable, the launcher invokes the Docker Sandboxes path. The standard Docker startup is described in [local startup](docker-local.md).

## gVisor

The override gives peers static host entries for the existing fixed addresses and MACs. To reach an external provider when gVisor cannot use Docker's embedded resolver, set `LLM_API_RESOLV_CONF` to a readable host file with a nameserver reachable from the container. The checked-in resolver file is suitable for keyword mode, where the required internal peer names are provided as host entries. Apply the override directly with both files:

```bash
docker compose -f docker-compose.yml -f docker-compose.runsc.yml up --build --wait
```

## Docker Sandboxes

Use `./scripts/start-sandbox.sh` directly to select the microVM. Add `--dev` for keyword mode. This requires a working signed-in `sbx` CLI, Python 3, hardware virtualization where applicable, and an inner Docker Engine 28 or later with Compose 2.33.1 or later. `SANDBOX_NAME` defaults to `htzshop`. `SANDBOX_TEMPLATE` defaults to the pinned value in `docker-compose.yml`.

The launcher verifies the ownership marker before changing an existing sandbox. It waits for the inner engine, verifies versions and preserves the named volumes when replacing the project files. It copies the allowlisted build and importer files. To load a catalog, transfer the CSV and run the importer inside the sandbox. [CSV import](db.md) Configured credentials and any readable legacy root credential are transferred over standard input and written with restrictive permissions. The inner shop binds to all guest interfaces for forwarding. The host publication follows `WEB_BIND_ADDRESS` and `WEB_PORT`.

Allow the container registry, build dependency mirrors and package downloads according to your sandbox policy. The image builds use Docker Hub, Alpine repositories, Ubuntu and MariaDB repositories, and PyPI. If you have enabled Claude and the sandbox policy blocks Anthropic, allow its HTTPS endpoint explicitly:

```bash
sbx policy allow network --sandbox htzshop api.anthropic.com:443
```

For a compatible provider, use its configured HTTPS hostname. The launcher leaves network policy and sign-in under operator control.

Use `sbx stop htzshop` to stop the stack and keep the database. Start it again using the same sandbox and Compose project names.
