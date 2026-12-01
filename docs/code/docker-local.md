# Docker: running locally

One `Dockerfile` builds five images and one `docker-compose.yml` runs them in every mode. The stack contains no application code and no database setup. The servers run empty, and both API containers run an idle process.

| Container | Content | Dev | Not dev |
|---|---|---|---|
| `web` | nginx, PHP-FPM with `mysqli`, `mariadb` and `mysql` clients | yes | yes |
| `llm-api` | Python and the AWS SDK (`boto3`) | yes | yes |
| `website-api` | PHP with `mysqli` | yes | yes |
| `db` | MariaDB | yes | yes |
| `aws-emulator` | MiniStack, Amazon Bedrock Runtime only | yes | no |

Healthy does not mean working. A health check shows only that a process is up and, where it listens, that it listens. No check sends a request or a query.

See also [docker-sandbox.md](docker-sandbox.md) and [docker-aws.md](docker-aws.md).

## Prerequisites

The project installs and configures none of these.

| For | Prerequisite |
|---|---|
| Every start | Bash, `tar`, Docker CLI with BuildKit, Docker Compose 2.33.1 or later |
| Start on the host | Docker Engine 28.0 or later (needed for isolated networks) |
| gVisor mode | A runtime named `runsc` registered with the engine |
| Docker Sandbox mode | Docker Sandboxes CLI `sbx`, signed in, global network policy chosen, hardware virtualisation (`/dev/kvm` on Linux). Its inner engine must be 28.0 or later with Compose 2.33.1 or later |

The build downloads base images from Docker Hub, Alpine packages and Python packages.

## Secrets

Run once, from any directory:

```bash
./scripts/create-secrets.sh
```

It creates `secrets/db_root_password` (the MariaDB root password) and prints the path, never the value. It does not overwrite an existing file. `secrets/` is excluded from Git and from the build context. The directory has mode 0700 and the file mode 0444, because the database user inside the container must read it.

The script reads `SECRETS_DIR` from the shell only, not from `.env`. If `.env` sets it, pass the same value: `SECRETS_DIR=<directory> ./scripts/create-secrets.sh`. A relative value is relative to the repository root.

Changing the file after the database has been initialised does not change the password.

## Start

With the script, which checks the settings, selects the sandbox, takes the old containers down and waits until all containers are healthy:

```bash
./scripts/start.sh --dev
AWS_REGION=<region> BEDROCK_MODEL_ID=<model-id> ./scripts/start.sh
```

The first command starts dev, the second starts without dev. Under gVisor the second one also needs `LLM_API_RESOLV_CONF`. `--dev` must be the first argument. All further arguments go to `docker compose up`, for example `--wait-timeout 600`.

| Exit status | Meaning |
|---|---|
| 0 | Started and healthy |
| 1 | `docker compose` or `sbx` failed after the sandbox was selected |
| 2 | A setting or secret is missing or invalid, nothing started |
| 3 | No sandbox is possible, nothing started |

With plain Compose, dev:

```bash
docker compose --env-file docker/modes/dev.env up --build --wait
```

With plain Compose, not dev, with `AWS_REGION`, `BEDROCK_MODEL_ID` and under gVisor `LLM_API_RESOLV_CONF` set in the shell or in `.env`:

```bash
docker compose up --build --wait
```

If `.env` exists, put `--env-file .env` before `--env-file docker/modes/dev.env`. Compose reads `.env` on its own only when no `--env-file` is given.

Plain Compose uses the runtime `runsc` unless told otherwise, so it fails on an engine without it. It checks a missing setting or secret less early than the script: the name appears in the command output or in the log of the container that does not become healthy.

`docker compose --profile dev` is not the dev switch. Outside dev it fails, because the emulator refuses to run. Dev is selected only by `docker/modes/dev.env`.

## Stop, logs and mode change

These commands work for both modes and keep the database. Put `--env-file .env` first if `.env` exists.

```bash
docker compose --env-file docker/modes/dev.env down
docker compose --env-file docker/modes/dev.env logs
```

Changing the mode or `SUBNET_PREFIX` requires `down` before `up`. `up` alone can keep the old network and the emulator running. `scripts/start.sh` always runs `down` first.

## Settings

Settings are environment variables. Copy `.env.example` to `.env` to keep them in a file. A shell variable wins over `.env`.

| Setting | Default | Required | Meaning |
|---|---|---|---|
| `CONTAINER_RUNTIME` | `runsc` | no | Container runtime. Use only `runsc` or `runc`. `runc` means unsandboxed |
| `SUBNET_PREFIX` | `10.213` | no | First two octets of every local network, the one place to change the range |
| `WEB_BIND_ADDRESS` | `127.0.0.1` | no | Host address on which WEB is published |
| `WEB_PORT` | `8080` | no | Host port of WEB |
| `SECRETS_DIR` | `./secrets` | no | Directory of the secret files |
| `AWS_REGION` | dev: `us-east-1` | outside dev | Region for LLM API |
| `BEDROCK_MODEL_ID` | dev: `amazon.nova-lite-v1:0` | outside dev | Model for LLM API |
| `LLM_API_RESOLV_CONF` | `docker/llm-api/resolv.conf` | under gVisor outside dev | Resolver file mounted into LLM API. Under gVisor it needs at least one IPv4 `nameserver` that does not start with `127.` and is reachable from containers |
| `SANDBOX_NAME` | `htzshop` | no | Docker Sandbox mode: name of the sandbox |
| `SANDBOX_TEMPLATE` | pinned in `scripts/start-sandbox.sh` | no | Docker Sandbox mode: sandbox template |

A setting value must be plain. `scripts/start.sh` exits 2, naming the setting, if a value contains a control character (a newline, tab, carriage return, escape, DEL or a character from U+0080 to U+009F), `"`, `\`, `<`, `>` or `&`. The five values forwarded into a Docker Sandbox (`WEB_PORT`, `WEB_BIND_ADDRESS`, `SUBNET_PREFIX`, `AWS_REGION`, `BEDROCK_MODEL_ID`) may contain only the ASCII letters, digits and `. _ : / -`, whatever the locale. `start.sh` reads the settings from `docker compose config --format json` (the `x-settings` block of `docker-compose.yml`), so it uses the same values as Compose: shell variables win over `.env`, and a path such as `SECRETS_DIR=~/s` is checked at its expanded location.

`COMPOSE_PROJECT_NAME` overrides the project name `htzshop`. Image tags `htzshop/<service>:local` do not follow it.

`COMPOSE_PROFILES`, `LLM_UPSTREAM_INTERNAL` and `LLM_UPSTREAM_GATEWAY_MODE` are mode variables. Only `docker/modes/dev.env` sets them; do not set them yourself.

In dev, LLM API receives the emulator endpoint and the public dummy credentials `test`. Outside dev the Compose file passes no AWS credential, and locally nothing calls Amazon Bedrock.

## Network

`P` stands for `SUBNET_PREFIX`. Only WEB publishes a host port. There is no IPv6.

An isolated network has no route out and no host address on its bridge.

| Network | Subnet | Type | Members |
|---|---|---|---|
| `edge` | `P.1.0/24` | normal | web `P.1.10` |
| `web_llm` | `P.2.0/24` | isolated | web `P.2.10`, llm-api `P.2.11` |
| `web_api` | `P.3.0/24` | isolated | web `P.3.10`, website-api `P.3.12` |
| `web_db` | `P.4.0/24` | isolated | web `P.4.10`, db `P.4.13` |
| `llm_api` | `P.5.0/24` | isolated | llm-api `P.5.11`, website-api `P.5.12` |
| `api_db` | `P.6.0/24` | isolated | website-api `P.6.12`, db `P.6.13` |
| `llm_upstream` | `P.7.0/24` | dev: isolated, otherwise normal | llm-api `P.7.11`, aws-emulator `P.7.14` (dev) |

Every endpoint has a fixed MAC address `02:00:00:00:NN:HH`, where `NN` is the third octet of the network and `HH` the host number (web on `edge`: `02:00:00:00:01:10`). Without it, gVisor peers of a re-created container cannot reach it for a while.

| Service | Service port | Listens on | Listener now |
|---|---|---|---|
| web | 8080 | `P.1.10` | nginx |
| llm-api | 8000 | `P.2.11` | none |
| website-api | 8080 | `P.3.12`, `P.5.12` | none |
| db | 3306 | all its addresses | MariaDB |
| aws-emulator | 4566 | all its addresses | MiniStack |

`web`, `llm-api` and `website-api` receive their listen addresses in `LISTEN_ADDRESSES`. Images listen on all addresses when it is unset, and contain no local address.

Services reach each other by name through static host entries, because gVisor cannot use the engine's name resolver.

| Service | Names it can use |
|---|---|
| web | `llm-api`, `website-api`, `db` |
| llm-api | `website-api`, and `aws-emulator` in dev |
| website-api | `db` |

A new allowed connection needs a network, two addresses, two MAC addresses and a host entry in `docker-compose.yml`.

### Who can connect

| From \ To | WEB | LLM API | WEBSITE API | DB | Emulator |
|---|---|---|---|---|---|
| Host | published port | no | no | no | no |
| WEB | | yes | yes | yes | no |
| LLM API | no | | yes | no | yes (dev) |
| WEBSITE API | no | no | | yes | no |
| DB | no | no | no | | no |
| Emulator | no | no | no | no | |

### Accepted limit: direction

A connection means reaching a service on the address it listens on. Direction is not enforced beyond that. A server that listened on all addresses could be reached in these refused directions: LLM API to WEB, WEBSITE API to WEB, WEBSITE API to LLM API, DB to WEB, DB to WEBSITE API, emulator to LLM API.

| Runtime | How a server listening on all addresses is reached in those six directions |
|---|---|
| `runsc` (gVisor) | By address only. By name it fails, because names come from the static host entries, which list allowed peers only |
| `runc`, and Docker Sandbox mode (which uses `runc`; not run) | By address and by name, because the engine's resolver answers for every container on a shared network |

The set of pairs is the same under every runtime: no other pair is reachable by name or address. Every server added later must therefore listen only on its documented addresses (`LISTEN_ADDRESSES`). AWS security groups enforce direction.

DB listens on all its addresses, so every container that shares a network with it can reach it.

ICMP between containers that share a network is not blocked.

### Exceptions

| Exception | Effect |
|---|---|
| WEB is on the non-isolated `edge` network, because it publishes a port and has outbound access | The Linux host reaches `P.1.10` directly, on any port WEB listens on |
| LLM API outside dev is on a non-isolated `llm_upstream`, because it must reach Amazon Bedrock | The host reaches `P.7.11` on any port listening there (no server is planned there). LLM API can reach host addresses, including the published port of WEB if the bind address is widened |

DB, WEBSITE API and the emulator have no outbound access. LLM API has none in dev. WEB keeps outbound IP access; under gVisor it cannot resolve external names.

## Where later tasks add code

| Service | Code location in the image | Put sources in | What changes |
|---|---|---|---|
| web | `/srv/app/public` (web directory), `/srv/app` | `public/`, `src/` | `COPY` in target `web`, `.dockerignore` |
| llm-api | `/srv/app` | `services/llm-api/` | `COPY`, `CMD`, `HEALTHCHECK` |
| website-api | `/srv/app` | `src/` | `COPY`, `CMD`, `HEALTHCHECK` (and a web server if wanted) |
| db | `/docker-entrypoint-initdb.d` (database setup), `/srv/app` | `docker/db/`, `migration/` | `COPY` or a build stage in target `db`, `.dockerignore` |
| aws-emulator | `/srv/app` | none planned | |

`.dockerignore` excludes everything except `docker/`. Re-include what a new `COPY` needs.

The command line clients in WEB cannot log in until a database user exists: root is limited to local access inside `db`, and no other user is created. The `mysql` command prints a deprecation notice.

No request has been made to the emulator: its Bedrock support is known only from its documentation and source. The task that builds LLM API must verify it, and must verify real Amazon Bedrock before release.

## Hardening

Every container runs as a non-root user, with all capabilities dropped, no new privileges, a read-only root filesystem, and memory, CPU and process limits. None is privileged, uses host networking or mounts the Docker socket.

| Service | User | Writable paths | Memory | CPUs | Processes |
|---|---|---|---|---|---|
| db | 999 | `/var/lib/mysql` (volume `db-data`), `/tmp`, `/run/mysqld` | 768 MB | 1 | 1024 |
| web | 82 | `/tmp` | 256 MB | 1 | 512 |
| website-api | 82 | `/tmp` | 256 MB | 1 | 512 |
| llm-api | 10001 | `/tmp` | 256 MB | 1 | 512 |
| aws-emulator | 10001 | `/tmp` | 256 MB | 1 | 512 |

The emulator also has empty memory-backed mounts on `/docker-entrypoint-initaws.d` and `/etc/localstack/init`, which its user cannot write. They replace the volumes the base image declares.

| Exception | Reason |
|---|---|
| `/dev/shm` is writable, and `/dev/mqueue` with `runc` | Engine defaults, memory-backed and counted in the memory limit |
| Under gVisor, exceeding the process limit stops the whole container, which is then restarted. The count includes the sandbox's threads, about 35 to 55 when idle | The limit applies to the sandbox process |
| Under gVisor, the engine's seccomp profile does not apply | The gVisor kernel is the boundary |
| Docker Sandbox mode runs containers with `runc` | The microVM is the sandbox |
| Image build steps use the engine's default builder, not `runsc` | Changing it needs daemon or builder configuration |

## Troubleshooting

| Symptom | Cause and remedy |
|---|---|
| `invalid pool request: Pool overlaps with other one on this address space` | The address range is in use. Run `down`, set another `SUBNET_PREFIX`, start again |
| `db` stays unhealthy after an interrupted first start | The volume is half initialised. `docker compose --env-file docker/modes/dev.env down -v` removes it, together with all database data. Then start again |
| `db` logs `error: missing required secret db_root_password` | Run `scripts/create-secrets.sh`, or check `SECRETS_DIR` and that the file is not empty |
| `llm-api` logs `error: missing required setting LLM_API_RESOLV_CONF` | Under gVisor outside dev, set it to a host file that lists a non-loopback nameserver. With systemd-resolved this is usually `/run/systemd/resolve/resolv.conf`; elsewhere `/etc/resolv.conf` if it lists one |
| Compose reports `bind source path does not exist` for the resolver or the secret | The path in `LLM_API_RESOLV_CONF` or `SECRETS_DIR` is wrong |
| LLM API cannot resolve names although the setting is correct | The resolver file (also the committed one) must be readable by other users, because it is read as user 10001 |
| `unknown or invalid runtime name: runsc` | The engine has no gVisor. Use `scripts/start.sh`, see [docker-sandbox.md](docker-sandbox.md) |
| MariaDB logs an `io_uring` warning under gVisor | Expected |
