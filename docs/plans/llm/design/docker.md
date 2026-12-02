# Design: Docker infrastructure

## Source

`docs/plans/llm/plans/docker.md` (requirement: `docs/plans/user/requirements/docker.md`). It replaces the earlier design in full.

## Overview

Pattern: separate services, one container each, all built by one `Dockerfile` and run by one `docker-compose.yml`. No application code. Servers run empty, and both API containers run an idle process.

```
host --127.0.0.1:8080--> [web: nginx + PHP-FPM + mariadb client]
                           | web_llm         | web_api            | web_db
                           v                 v                    v
                        [llm-api] --llm_api--> [website-api] --api_db--> [db] --> volume db-data
                           |
                           | llm_upstream
                           +--> dev: [aws-emulator]      (network has no way out)
                           +--> otherwise: internet      (Amazon Bedrock Runtime)

Sandbox:  runsc listed by the engine  -> every container runs under runsc
          otherwise                   -> the same files run inside one Docker Sandbox (sbx)
          neither                     -> nothing starts
```

Data flow in this task: none between services. The only traffic is image build downloads, health checks inside each container, and the published WEB port.

Two settings choose the behaviour of the one Compose file:

| Choice | Setting | Default |
|---|---|---|
| Mode | `--env-file docker/modes/dev.env` selects dev | not dev |
| Container runtime | `CONTAINER_RUNTIME` | `runsc`, so a host without it fails closed |

### Host prerequisites

Never installed or configured by the project.

| For | Prerequisite |
|---|---|
| Every start | Bash, `tar`, Docker CLI with BuildKit, Docker Compose 2.33.1 or later |
| gVisor mode | Docker Engine 28.0 or later with runtime `runsc` registered |
| Sandbox mode | Docker Sandboxes CLI `sbx`, signed in, global network policy chosen, hardware virtualisation (`/dev/kvm` on Linux). Its inner engine must be 28.0 or later with Compose 2.33.1 or later |

## Technology

The pinned image indexes were checked on 2026-11-30 for `linux/amd64` support. The target platform is `linux/amd64`.

| Use | Pinned reference | Reason | Rejected / trade-off |
|---|---|---|---|
| PHP (WEB, WEBSITE API) | `php:8.5.13-fpm-alpine3.24@sha256:51414d5291758fe27f58a64c7e8a078465d32cc7dcef7bda803f5b36019802e0` | Supported branch with patch releases; `mysqlnd` included | 8.6.0 rejected: first release of a new branch. CLI variant for WEBSITE API rejected: a second base for no gain |
| `mysqli` | Built from the PHP image's bundled source | Official method; build tools stay in the build stage | None |
| nginx | Alpine 3.24 package `nginx~=1.30` (1.30.8) | Stable branch, same image as PHP-FPM | Exact pin rejected: Alpine removes old patch packages |
| MySQL-compatible client | Alpine package `mariadb-client~=11.8` (provides `mariadb` and `mysql`) | Maintained client | `mysql` name prints a deprecation notice; client series is older than the server |
| Process supervision in WEB | Alpine package `bash~=5.3` | `wait -n` ends the container when either server dies | supervisord, s6 rejected: more parts |
| Database | `mariadb:13.1.2-resolute@sha256:b7738e01f283ab4d79d96777a587bb8dc2ad057554a11231e7c8d363a5892e6d` | Stable official image based on Ubuntu 26.04 LTS | The 12.3 LTS image uses Ubuntu 24.04. The newer base requires a MariaDB series upgrade and verification with existing DB volumes |
| Python | `python:3.14.10-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604` | Newest release the pinned AWS SDK declares | 3.15 rejected: not declared. Alpine rejected: no benefit |
| AWS SDK | `boto3==1.44.15` with a hashed, complete requirements file | Standard SDK | None |
| AWS emulator (dev) | `ministackorg/ministack:1.5.45@sha256:fff1ea43e5cfd65726fc76ddcfa1c0cf8ca05048ee00ef6c91a927e22d882e34` | MIT, no account or key, its source and documentation provide Bedrock Runtime `Converse` and `InvokeModel`, runs hardened | LocalStack rejected: needs an account and auth token. Floci rejected: documented stub backend, larger image. Newer patch releases need the same checks before an upgrade |
| Local sandbox | gVisor `runsc`, host's installed release | Requirement | Host prerequisite, not pinned |
| Fallback sandbox | Docker Sandboxes `sbx`; template `docker.io/sbx/shell-docker-image@sha256:971ede1d6836965d8f852ab235e1b6cde766984e70a740c150dfce9d4bb91b38` | Requirement; the template contains a Docker engine | Pinned template does not receive fixes until changed |

Licences: MIT, BSD, Apache-2.0 and PHP License components; MariaDB server and client are GPL-2.0, used unmodified.

## Structure

| File | Single responsibility | Action |
|---|---|---|
| `Dockerfile` | Build the five images | create |
| `docker-compose.yml` | Define the stack for every mode, and the settings block the scripts read | create |
| `.dockerignore` | Limit the build context | replace (approved) |
| `.env.example` | Document every setting | replace (approved) |
| `.gitignore` | Keep secrets and `.env` out of Git | verify, no change needed |
| `docker/modes/dev.env` | The dev switch | create |
| `docker/common/check-listening` | Report whether a TCP port is listening | create |
| `docker/common/idle` | Idle start command | create |
| `docker/php/php.ini` | PHP logging and exposure settings | create |
| `docker/web/entrypoint` | Render nginx configuration, supervise nginx and PHP-FPM | create |
| `docker/web/nginx.conf.template` | nginx configuration with PHP passing | create |
| `docker/web/php-fpm.conf` | PHP-FPM configuration | create |
| `docker/db/entrypoint` | Require the root secret, then run the official entrypoint | create |
| `docker/llm-api/requirements.txt` | Pinned AWS SDK with hashes | create |
| `docker/llm-api/entrypoint` | Require LLM API settings, then run the start command | create |
| `docker/llm-api/mode-default.env` | Require region and model ID outside dev | create |
| `docker/llm-api/resolv.conf` | Default resolver file of LLM API | create |
| `docker/aws-emulator/entrypoint` | Refuse to run outside dev | create |
| `scripts/create-secrets.sh` | Generate the local secret | create |
| `scripts/start.sh` | Check settings, select the sandbox, start the stack | create |
| `scripts/start-sandbox.sh` | Run the stack inside a Docker Sandbox | create |
| `docs/code/docker-local.md` | Run locally, settings, network, code locations | create |
| `docs/code/docker-sandbox.md` | The two sandbox modes | create |
| `docs/code/docker-aws.md` | AWS mapping | create |

The owner approved replacing the contents of the existing `.dockerignore` and `.env.example`.

`src/` is not touched. `composer.json` and `vendor/` are unchanged. This task creates no `.php` or `.py` file of its own in the repository or in an image (the test-writer's host-side tests are separate). Third-party package files, such as the AWS SDK in the Python image, are allowed (confirmed by the owner). Shell files carry no explanatory comments; mark them executable in Git.

Required file contents:

| File | Content |
|---|---|
| `.dockerignore` | Exactly two rules: `*`, then `!docker/`. A later task re-includes what its build copies (for example `src/`, `composer.json`, `migration/`) |
| `.gitignore` | Must contain `secrets/` and `.env`; keep the existing other lines |
| `.env.example` | Only commented assignments, one per setting, in this order: `CONTAINER_RUNTIME=runsc`, `SUBNET_PREFIX=10.213`, `WEB_BIND_ADDRESS=127.0.0.1`, `WEB_PORT=8080`, `SECRETS_DIR=./secrets`, `AWS_REGION=us-east-1`, `BEDROCK_MODEL_ID=amazon.nova-lite-v1:0`, `LLM_API_RESOLV_CONF=/run/systemd/resolve/resolv.conf`, `SANDBOX_NAME=htzshop`, `SANDBOX_TEMPLATE=<pinned template above>`. No other setting of the old design remains |

`docker/llm-api/requirements.txt`, each as `name==version \` followed by an indented `--hash=sha256:<hash>` line:

| Package | SHA-256 of its universal wheel |
|---|---|
| `boto3==1.44.15` | `1d8db9d5c4cd9a5efa7cf72ebf7652413dc2a84d46164a4e1a516618ed6fab40` |
| `botocore==1.44.15` | `60fb3d91996cce855ef9c5ae9615151cd4c674f12fae33ccc7cfe72b36abcb3d` |
| `jmespath==1.1.0` | `a5663118de4908c91729bea0acadca56526eb2698e83de10cd116ae0f4e97c64` |
| `python-dateutil==2.9.0.post0` | `a8b2bc7bffae282281c8140a97d3aa9c14da0b136dfe83f850eea9a5f7470427` |
| `s3transfer==0.19.3` | `24eb7535804306355e31c952a90022bf5b2f9d760f9a11062c7493a217c08553` |
| `six==1.17.0` | `4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274` |
| `urllib3==2.8.0` | `0cf3cae568d36aa9576b28dfb35f11328f1cb974ca7647d9475ebb86c75ac6e3` |

## Components

### Dockerfile (R1, R3 to R7, R12, R16, R17, R19, R20, R23, R24)

Image references are the digests above, held in `ARG`s before the first `FROM`. No `# syntax=` line. No platform-specific step. No secret as `ARG` or `ENV`. Final stage names equal the service names.

| Stage | From | Content |
|---|---|---|
| `php-extensions` | PHP | `docker-php-ext-install mysqli` |
| `php-base` | PHP | Copy the extensions directory and `docker-php-ext-mysqli.ini` from `php-extensions`; `docker/php/php.ini` as `/usr/local/etc/php/conf.d/zz-htzshop.ini`; `check-listening` and `idle` to `/usr/local/bin` (0755). Remove `/usr/src/php.tar.xz*`, `/usr/local/include/php`, everything under `/usr/local/lib/php` except `extensions`, and from `/usr/local/bin`: `phpize`, `php-config`, `docker-php-ext-*`, `docker-php-source`, `pecl`, `pear`, `peardev` |
| `web` | `php-base` | `apk add --no-cache` nginx, mariadb-client, bash; empty `/srv/app/public`; `nginx.conf.template` and `php-fpm.conf` to `/etc/web/`; entrypoint as `/usr/local/bin/web-entrypoint` |
| `website-api` | `php-base` | Empty `/srv/app` |
| `llm-api-build` | Python | `python -m venv /opt/venv`; `pip install --no-cache-dir --require-hashes --only-binary=:all: -r` the requirements file; uninstall pip from the venv |
| `llm-api` | Python | Uninstall system pip, delete `/usr/local/lib/python3.14/ensurepip`; user and group `app`, 10001, no home; empty `/srv/app`; copy `/opt/venv`; `check-listening`, `idle`, entrypoint as `/usr/local/bin/llm-api-entrypoint`; `ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1` |
| `db` | MariaDB | `check-listening`, entrypoint as `/usr/local/bin/db-entrypoint`; empty `/srv/app`; `ENV MARIADB_ROOT_HOST=localhost`. Add nothing to `/docker-entrypoint-initdb.d` |
| `aws-emulator` | MiniStack | Empty `/srv/app`; `check-listening`, entrypoint as `/usr/local/bin/aws-emulator-entrypoint`; `ENV SERVICES=bedrock-runtime IOT_MTLS_ENABLED=0` |

Create directories and copy files before `USER`. Every `COPY` of a script uses `--chmod=0755`; configuration files are 0644.

| Target | `USER` | `WORKDIR` | `EXPOSE` | `VOLUME` | `ENTRYPOINT` | `CMD` | `STOPSIGNAL` |
|---|---|---|---|---|---|---|---|
| `web` | `82:82` | `/srv/app` | 8080 | `/tmp` | `[]` | `["web-entrypoint"]` | `SIGTERM` |
| `website-api` | `82:82` | `/srv/app` | 8080 | `/tmp` | `[]` | `["idle"]` | `SIGTERM` |
| `llm-api` | `10001:10001` | `/srv/app` | 8000 | `/tmp` | `["llm-api-entrypoint"]` | `["idle"]` | `SIGTERM` |
| `db` | `999:999` | inherited | inherited 3306 | `/tmp`, `/run/mysqld` (data volume inherited) | `["db-entrypoint"]` | `["mariadbd"]` | inherited |
| `aws-emulator` | `10001:10001` | inherited | inherited | inherited | `["aws-emulator-entrypoint"]` | `["python", "-m", "ministack"]` | inherited |

Declare `VOLUME` after the directory has its mode (`/tmp` stays 1777), so AWS Fargate copies it to ephemeral storage. The PHP base also exposes 9000 as metadata; nothing listens there.

`HEALTHCHECK` lives only in the Dockerfile: shell form, `--interval=5s --timeout=3s --retries=12`. It overrides the checks of the base images, which send requests or queries. Never use MariaDB's `healthcheck.sh`.

| Target | `--start-period` | Command | Shows |
|---|---|---|---|
| `web` | 20s | `kill -0 "$(cat /tmp/nginx.pid)" && kill -0 "$(cat /tmp/php-fpm.pid)" && test -S /tmp/php-fpm.sock && check-listening 8080` | Both processes up and listening |
| `website-api`, `llm-api` | 20s | `kill -0 "$(cat /tmp/idle.pid)"` | Idle process up |
| `db` | 120s | `check-listening 3306` | Final server listening (the initialisation server opens no TCP port) |
| `aws-emulator` | 30s | `check-listening 4566` | Listening |

### Common scripts (R4, R5, R12)

| Command | Language | Behaviour |
|---|---|---|
| `check-listening <port>` | POSIX `sh`, `awk` | Exit 0 if `/proc/net/tcp` or `/proc/net/tcp6` has a socket in state `0A` (listen) whose local port is `<port>`; a missing file is ignored. Otherwise exit 1. Opens no connection |
| `idle` | POSIX `sh` | Start `sleep infinity` in the background, write its PID to `/tmp/idle.pid`, print `idle: no application is installed yet`, wait. On `TERM`, `INT` or `QUIT` exit 0. If the sleep process ends any other way, exit 1 |

### WEB (R3, R7, R12, R16)

`web-entrypoint` (Bash, `set -euo pipefail`):

1. Read `LISTEN_ADDRESSES` (space-separated IPv4, default `0.0.0.0`). Any other form: print `error: invalid setting LISTEN_ADDRESSES`, exit 1.
2. Write `/tmp/nginx.conf` from the template, replacing the line `__LISTEN__` with one `listen <address>:8080;` per address.
3. Start `php-fpm --nodaemonize --fpm-config /etc/web/php-fpm.conf` and `nginx -e /dev/stderr -c /tmp/nginx.conf -g 'daemon off;'` in the background.
4. On `TERM`, `INT` or `QUIT`: terminate both, wait, exit 0.
5. `wait -n` on both. If one ends without a stop request: print `web: a server process exited (status N)`, terminate the other, exit 1.

| Configuration | Required content |
|---|---|
| `nginx.conf.template` | `worker_processes 2`; `pid /tmp/nginx.pid`; `error_log /dev/stderr warn`; `access_log /dev/stdout`; `server_tokens off`; `include /etc/nginx/mime.types`; every `client_body`, `proxy`, `fastcgi`, `uwsgi`, `scgi` temporary path under `/tmp`. One server: `__LISTEN__`, `root /srv/app/public`, `index index.php index.html`, `location /` with `try_files $uri $uri/ =404`, `location ~ \.php$` with `try_files $uri =404`, `include /etc/nginx/fastcgi_params`, `SCRIPT_FILENAME $document_root$fastcgi_script_name`, `fastcgi_pass unix:/tmp/php-fpm.sock`; `location ~ /\.` denied. No health or API location |
| `php-fpm.conf` | Global: `pid = /tmp/php-fpm.pid`, `error_log = /proc/self/fd/2`, `daemonize = no`. Pool `www`: `listen = /tmp/php-fpm.sock`, `pm = dynamic`, max 8, start 2, spare 1 to 3, `clear_env = no`, `catch_workers_output = yes`, `decorate_workers_output = no`, `security.limit_extensions = .php` |
| `php.ini` | `display_errors = Off`, `log_errors = On`, `error_log = /proc/self/fd/2`, `expose_php = Off`, `allow_url_include = Off`, `zend.exception_ignore_args = On` |

The client cannot log in until a later task creates a database user. No step of this task connects it to the database.

### WEBSITE API (R5, R7)

PHP runtime with `mysqli`, start command `idle`. No web server, no listener, no code. A later task adds code to `/srv/app` and replaces `CMD` and `HEALTHCHECK`.

### LLM API (R4, R7, R14, R15)

`llm-api-entrypoint` (POSIX `sh`, `set -eu`), then `exec "$@"`. Each failure prints `error: missing required setting <NAME>` to standard error and exits 1.

| Check | Name reported |
|---|---|
| `AWS_REGION` non-empty | `AWS_REGION` |
| `BEDROCK_MODEL_ID` non-empty | `BEDROCK_MODEL_ID` |
| `AWS_ENDPOINT_URL_BEDROCK_RUNTIME` unset or empty, `uname -r` contains `gvisor`, and `/etc/resolv.conf` has the line `nameserver 127.0.0.11` | `LLM_API_RESOLV_CONF` |

No AWS credential check: outside dev the SDK's standard chain applies when a later task calls it. The image contains no endpoint, region or credential.

`resolv.conf`: exactly `nameserver 127.0.0.11` and `options ndots:0`. This is the engine's own resolver, so the default runtime behaves as without the mount.

### DB (R2, R15)

`db-entrypoint` (POSIX `sh`, `set -eu`), on every start: continue if `MARIADB_ROOT_PASSWORD` is non-empty, or `MARIADB_ROOT_PASSWORD_FILE` names a readable, non-empty regular file. Otherwise print `error: missing required secret db_root_password (MARIADB_ROOT_PASSWORD_FILE or MARIADB_ROOT_PASSWORD)` and exit 1. Never print the value. Then `exec docker-entrypoint.sh "$@"`.

Root stays local through configuration: with `MARIADB_ROOT_HOST=localhost` (set in the image and in Compose) the official entrypoint creates no root account for another host. Set none of `MARIADB_DATABASE`, `MARIADB_USER`, `MARIADB_PASSWORD`, `MARIADB_ALLOW_EMPTY_ROOT_PASSWORD` or `MARIADB_RANDOM_ROOT_PASSWORD`.

### AWS emulator (R6, R13)

`aws-emulator-entrypoint` (POSIX `sh`, `set -eu`): if `DEV_MODE_CHECK` is not `dev/true`, print `error: aws-emulator runs only in dev mode; start with --env-file docker/modes/dev.env` and exit 1; otherwise `exec "$@"`. No secret, no persistence, no published port, port 4566.

### Compose file (R1, R2, R6, R8 to R15, R17, R18, R22)

Project `name: htzshop` (override: `COMPOSE_PROJECT_NAME`). No `container_name`. `P` below is `${SUBNET_PREFIX:-10.213}`.

Anchor applied to every service that runs:

| Key | Value |
|---|---|
| `runtime` | `*container_runtime`, an alias of the first entry of `x-settings` (below) |
| `read_only` | `true` |
| `cap_drop` | `[ALL]`, nothing added |
| `security_opt` | `["no-new-privileges:true"]` |
| `restart` | `unless-stopped` |

Each of `db`, `web`, `website-api`, `llm-api`, `aws-emulator` has `build: {context: ., target: <service>}` and `image: htzshop/<service>:local`.

| Service | `user` | Writable paths | `mem_limit` | `cpus` | `pids_limit` | `depends_on` (`service_healthy`) |
|---|---|---|---|---|---|---|
| `db` | `999:999` | volume `db-data` at `/var/lib/mysql`; tmpfs `/tmp:size=128m,mode=1777`, `/run/mysqld:size=1m,uid=999,gid=999,mode=0755` | 768m | 1.0 | 1024 | none |
| `website-api` | `82:82` | tmpfs `/tmp:size=64m,mode=1777` | 256m | 1.0 | 512 | `db` |
| `llm-api` | `10001:10001` | tmpfs `/tmp:size=64m,mode=1777` | 256m | 1.0 | 512 | `website-api`; dev adds `aws-emulator` |
| `web` | `82:82` | tmpfs `/tmp:size=64m,mode=1777` | 256m | 1.0 | 512 | `db`, `llm-api`, `website-api` |
| `aws-emulator` | `10001:10001` | tmpfs `/tmp:size=64m,mode=1777`, `/docker-entrypoint-initaws.d:size=1m,mode=0755`, `/etc/localstack/init:size=1m,mode=0755` | 256m | 1.0 | 512 | none; `profiles: [dev]` |

| Service | `environment` | Other |
|---|---|---|
| `db` | `MARIADB_ROOT_PASSWORD_FILE=/run/secrets/db_root_password`, `MARIADB_ROOT_HOST=localhost` | `secrets: [db_root_password]`. No database, user or init setting |
| `web` | `LISTEN_ADDRESSES=P.1.10` | `ports`, the only such key, one entry in long form: `host_ip: *web_bind_address`, `published: *web_port`, `target: 8080` |
| `website-api` | `LISTEN_ADDRESSES="P.3.12 P.5.12"` | |
| `llm-api` | `LISTEN_ADDRESSES=P.2.11`, plus the mode template | bind mount below; `extends` below |
| `aws-emulator` | `SERVICES=bedrock-runtime`, `IOT_MTLS_ENABLED=0`, `DEV_MODE_CHECK="${COMPOSE_PROFILES:-}/${LLM_UPSTREAM_INTERNAL:-false}"` | |

LLM API resolver mount (long syntax, so a wrong path fails instead of creating a directory): `type: bind`, `source: ${LLM_API_RESOLV_CONF:-./docker/llm-api/resolv.conf}`, `target: /etc/resolv.conf`, `read_only: true`, `bind.create_host_path: false`.

**Mode templates.** LLM API takes its mode settings from a template service in the same file. Use exactly this mechanism, so that the configuration without dev contains no trace of the emulator:

```yaml
llm-api:
  extends:
    service: llm-api-mode-${COMPOSE_PROFILES:-default}
  profiles: !reset []
```

| Template service (`profiles: [template]`, never run) | Content, and nothing else |
|---|---|
| `llm-api-mode-default` | `env_file: [./docker/llm-api/mode-default.env]` |
| `llm-api-mode-dev` | `environment`: `AWS_REGION=${AWS_REGION:-us-east-1}`, `BEDROCK_MODEL_ID=${BEDROCK_MODEL_ID:-amazon.nova-lite-v1:0}`, `AWS_ENDPOINT_URL_BEDROCK_RUNTIME=http://aws-emulator:4566`, `AWS_ACCESS_KEY_ID=test`, `AWS_SECRET_ACCESS_KEY=test`, `AWS_EC2_METADATA_DISABLED="true"`. `extra_hosts`: `aws-emulator=P.7.14`. `depends_on`: `aws-emulator` healthy |

`mode-default.env`, two lines: `AWS_REGION=${AWS_REGION:?set AWS_REGION, required outside dev}` and `BEDROCK_MODEL_ID=${BEDROCK_MODEL_ID:?set BEDROCK_MODEL_ID, required outside dev}`. Do not use `:?` inside the Compose file: Compose evaluates it for inactive services too and would break dev.

`docker/modes/dev.env`, three lines: `COMPOSE_PROFILES=dev`, `LLM_UPSTREAM_INTERNAL=true`, `LLM_UPSTREAM_GATEWAY_MODE=isolated`. The two test credentials are public dummies. The base configuration passes no AWS credential variable, not even through.

Secret: `db_root_password` from `file: ${SECRETS_DIR:-./secrets}/db_root_password`. Volume: `db-data`.

**Settings block.** The first top-level key after `name` is `x-settings`, read only by `scripts/start.sh` and `scripts/start-sandbox.sh`. Its ten keys, with these exact values, in this order (YAML anchors where shown, so the Compose file and the scripts share one scalar):

| Key | Value |
|---|---|
| `container_runtime` | `&container_runtime "${CONTAINER_RUNTIME:-runsc}"` |
| `web_bind_address` | `&web_bind_address "${WEB_BIND_ADDRESS:-127.0.0.1}"` |
| `web_port` | `&web_port "${WEB_PORT:-8080}"` |
| `subnet_prefix` | `"${SUBNET_PREFIX:-10.213}"` |
| `secrets_dir` | `"${SECRETS_DIR:-./secrets}"` |
| `aws_region` | `"${AWS_REGION:-}"` |
| `bedrock_model_id` | `"${BEDROCK_MODEL_ID:-}"` |
| `llm_api_resolv_conf` | `"${LLM_API_RESOLV_CONF:-./docker/llm-api/resolv.conf}"` |
| `sandbox_name` | `"${SANDBOX_NAME:-htzshop}"` |
| `sandbox_template` | `"${SANDBOX_TEMPLATE:-<pinned template>}"` |

Every other use of `SUBNET_PREFIX`, `SECRETS_DIR`, `AWS_REGION`, `BEDROCK_MODEL_ID` and `LLM_API_RESOLV_CONF` in the file uses the same variable with the same default as its entry here (or the empty default for the two AWS settings, whose required check is in `mode-default.env`). No key contains the words `emulator`, `ENDPOINT` or `ACCESS_KEY`, so the non-dev render check in T7 still holds. If every line of `.env.example` except `LLM_API_RESOLV_CONF` (which changes the resolver mount) is uncommented into `.env`, the dev render equals the render without `.env` in its `services`, `networks`, `secrets` and `volumes` sections; only `x-settings` differs (`aws_region` and `bedrock_model_id` hold the example values instead of empty ones, since their defaults here are empty while dev supplies its own). T1 checks this. The rendered value of an entry is the raw text; for the two paths the scripts use the rendered, resolved path instead (see `start.sh`), because Compose expands `~`, makes paths absolute and normalises `..`.

### Network (R8 to R11)

"Isolated" means `internal: true` and `driver_opts: {com.docker.network.bridge.gateway_mode_ipv4: isolated}`: no route out and no host address on the bridge. No IPv6.

| Network | Subnet | Type | Members (address) |
|---|---|---|---|
| `edge` | `P.1.0/24` | normal | web `P.1.10` (`gw_priority: 1`) |
| `web_llm` | `P.2.0/24` | isolated | web `P.2.10`, llm-api `P.2.11` |
| `web_api` | `P.3.0/24` | isolated | web `P.3.10`, website-api `P.3.12` |
| `web_db` | `P.4.0/24` | isolated | web `P.4.10`, db `P.4.13` |
| `llm_api` | `P.5.0/24` | isolated | llm-api `P.5.11`, website-api `P.5.12` |
| `api_db` | `P.6.0/24` | isolated | website-api `P.6.12`, db `P.6.13` |
| `llm_upstream` | `P.7.0/24` | `internal: ${LLM_UPSTREAM_INTERNAL:-false}`, gateway mode `${LLM_UPSTREAM_GATEWAY_MODE:-nat}` | llm-api `P.7.11` (`gw_priority: 1`), aws-emulator `P.7.14` (dev) |

Every endpoint sets `ipv4_address` and a quoted `mac_address` `02:00:00:00:NN:HH`, where `NN` is the network's third octet and `HH` the host number, written as the same decimal digits (web on `edge`: `02:00:00:00:01:10`). Host numbers: web 10, llm-api 11, website-api 12, db 13, aws-emulator 14. The fixed MAC is needed under gVisor: without it, peers of a re-created container cannot reach it for about 40 seconds.

gVisor cannot use the engine's name resolver, so names come from `extra_hosts`, in every mode and runtime:

| Service | `extra_hosts` |
|---|---|
| `web` | `llm-api=P.2.11`, `website-api=P.3.12`, `db=P.4.13` |
| `llm-api` | `website-api=P.5.12`; dev adds `aws-emulator=P.7.14` |
| `website-api` | `db=P.6.13` |
| `db`, `aws-emulator` | none |

A new allowed connection needs a network, two addresses, two MACs and a host entry.

| Service | Service port | Listens on | Listener now |
|---|---|---|---|
| web | 8080 | `P.1.10` | nginx |
| llm-api | 8000 | `P.2.11` | none (later task) |
| website-api | 8080 | `P.3.12`, `P.5.12` | none (later task) |
| db | 3306 | all its addresses | MariaDB |
| aws-emulator | 4566 | all (one network) | MiniStack |

No image contains a local address; images default to all addresses.

How each cell is enforced. **N**: no shared network, so no name and no route. **L**: shared network, but the destination does not listen there (see Accepted limit) and the source cannot add routes or capabilities. **I**: the host has no address on an isolated bridge.

| From \ To | WEB | LLM API | WEBSITE API | DB | Emulator |
|---|---|---|---|---|---|
| Host | published port | I (dev); L (otherwise) | I | I | I |
| WEB | | allowed | allowed | allowed | N |
| LLM API | L | | allowed | N | allowed (dev) |
| WEBSITE API | L | L | | allowed | N |
| DB | L | N | L | | N |
| Emulator | N | L | N | N | |

**Accepted limit (R8, plan Decisions).** A connection means reaching a service on the address it listens on. Direction is not enforced beyond that on local networks: a server listening on all addresses can be reached in these refused directions: LLM API to WEB, WEBSITE API to WEB, WEBSITE API to LLM API, DB to WEB, DB to WEBSITE API, emulator to LLM API. Under `runsc` that is by address only, because names come from the static host entries, which list allowed peers only. Under `runc` it is by address and by name, because the engine's resolver answers for every container on a shared network; Docker Sandbox mode runs `runc`, so the same is expected there (not run). The set of pairs is the same under every runtime: no other pair is reachable by name or address. Every later server therefore listens only on its documented addresses (`LISTEN_ADDRESSES`). AWS security groups enforce direction. Packet filtering was rejected: it needs a host change or an added capability.

Exceptions to document, both because the container needs outbound access (R9):

| Exception | Effect |
|---|---|
| WEB is on the non-isolated `edge` network | The Linux host reaches `P.1.10` directly, on any port WEB listens on |
| LLM API outside dev is on a non-isolated `llm_upstream` | The host reaches `P.7.11` on any port listening there (the design puts no server there). LLM API can reach host addresses, including WEB's published port if the bind address is widened |

Egress (R11): DB, WEBSITE API and the emulator are only on isolated networks; LLM API joins them plus `llm_upstream`, isolated in dev only. WEB keeps outbound IP access; under gVisor it cannot resolve external names.

Changing the mode or `SUBNET_PREFIX` requires `down` before `up`; `up` alone can keep the old network and the emulator running. `scripts/start.sh` always does this. For manual use: `docker compose --env-file docker/modes/dev.env down` (works for both modes and keeps the data).

### Settings (R14, R15)

| Setting | Default | Required | Used by |
|---|---|---|---|
| `CONTAINER_RUNTIME` | `runsc` | no | Compose, `start.sh`. Only `runc` means unsandboxed |
| `SUBNET_PREFIX` | `10.213` | no | Two octets; the one place to change the range |
| `WEB_BIND_ADDRESS` | `127.0.0.1` | no | Host bind address of WEB |
| `WEB_PORT` | `8080` | no | Host port of WEB |
| `SECRETS_DIR` | `./secrets` | no | Secret directory |
| `AWS_REGION` | dev: `us-east-1` | outside dev | LLM API |
| `BEDROCK_MODEL_ID` | dev: `amazon.nova-lite-v1:0` | outside dev | LLM API |
| `LLM_API_RESOLV_CONF` | committed file | under gVisor outside dev | Host file with at least one `nameserver` that is an IPv4 address not starting with `127.` and is reachable from containers |
| `SANDBOX_NAME` | `htzshop` | no | Sandbox mode |
| `SANDBOX_TEMPLATE` | pinned template | no | Sandbox mode |

A setting value is invalid, and `start.sh` exits 2 naming the setting, if it contains a control character (bytes 0x00 to 0x1F, 0x7F, or the UTF-8 form of U+0080 to U+009F), `"`, `\`, `<`, `>` or `&`. Compose escapes the last five in its JSON output, which the scripts do not decode. Non-ASCII letters are allowed here, but not in the five values forwarded into a sandbox (below).

The mode variables `COMPOSE_PROFILES`, `LLM_UPSTREAM_INTERNAL` and `LLM_UPSTREAM_GATEWAY_MODE` are set only by `docker/modes/dev.env`; users do not set them. `docker compose --profile dev` is not the dev switch: outside dev it fails, because the emulator refuses to run.

### scripts/create-secrets.sh (R19)

Bash, `set -euo pipefail`, works from any directory. Directory `${SECRETS_DIR:-<repository>/secrets}` (shell environment only; `.env` is not read), mode 0700. File `db_root_password`: 64 hex characters from `/dev/urandom`, no newline, mode 0444 (the container user must read the mounted file; the directory protects it on the host). Never overwrite an existing file. Print the path and whether it was created, never the value. Changing the file after the database is initialised does not change the password.

### scripts/start.sh (R15, R21, R22)

Usage: `./scripts/start.sh [--dev] [arguments for docker compose up]`. `--dev` only as first argument. Bash, `set -euo pipefail`; change to the repository root.

1. Require `docker compose version` to succeed, else exit 3 naming the Docker CLI with Compose.
2. Compose environment arguments: `--env-file .env` if the file exists. With `--dev`: unset the three mode variables and add `--env-file docker/modes/dev.env`. Without: export `COMPOSE_PROFILES=` (empty), `LLM_UPSTREAM_INTERNAL=false`, `LLM_UPSTREAM_GATEWAY_MODE=nat`.
3. Resolve the settings with one command and no engine: `COMPOSE_PROFILES=dev docker compose [--env-file .env] --env-file docker/modes/dev.env config --format json`, standard output captured whole. Compose applies its own rules (shell wins over `.env`, quotes, multi-line and interpolated `.env` values); the script parses nothing of `.env` or of the environment. Dev is used only so that no required setting is needed; it changes none of these values. A non-zero status exits 2 with the Compose message and "error: cannot resolve settings".
   Read the output line by line. A value cannot span lines, because the JSON writer escapes every newline, so no value can forge another line. Accept only these exact forms (2-space indentation), and exit 2 with "error: cannot read settings" if one is missing or ambiguous:
   - inside the line `  "x-settings": {` up to the line `  }`: each of the ten keys exactly once, as `    "<key>": "<value>"` with an optional trailing comma;
   - inside the line `  "secrets": {`: the first line `      "file": "<value>"`, the rendered path of `db_root_password`;
   - inside the line `    "llm-api": {`: the line `          "source": "<value>"` immediately followed by the line `          "target": "/etc/resolv.conf"`, the rendered resolver path.
3a. Validate every parsed value (the ten, and the two rendered paths) with `LC_ALL=C` in force: it must not contain `"`, `\`, or a control character (byte-wise: 0x00 to 0x1F, 0x7F, and the pair C2 80 to C2 9F). Any value containing a newline or another control character appears here with a backslash, so it fails this check. The first failure exits 2 with `error: invalid value for setting <NAME>` (the upper-case environment variable name, for the two paths `SECRETS_DIR` and `LLM_API_RESOLV_CONF`). Parse and validate everything before acting on any value. Then un-double every `$$` to `$` in each parsed value (Compose's JSON writer doubles every `$`); this happens after validation and before any use, so the file tests, the exports and the values forwarded to the sandbox script all use the un-doubled text. This is the first check; no other check, and no `docker` or `sbx` call besides step 1 and 3, runs before it.
4. Check, in this order, using only the parsed values; the first failure exits 2 and names the setting or secret. `container_runtime` is `runsc` or `runc`. The rendered secret path is a readable non-empty regular file (message names it and `scripts/create-secrets.sh`). Without `--dev`: `aws_region` and `bedrock_model_id` non-empty.
5. Select the sandbox:

| Condition, first match | Action | Output line on standard output |
|---|---|---|
| `container_runtime` is `runc` | Host start with `runc` | `sandbox: none (CONTAINER_RUNTIME=runc was set explicitly)` |
| `docker info --format '{{range $name, $_ := .Runtimes}}{{println $name}}{{end}}'` succeeds and has a line equal to `runsc` | Host start with `runsc` | `sandbox: gvisor (runtime runsc)` |
| Otherwise, including an unreachable engine | Export the resolved, un-doubled settings and run `scripts/start-sandbox.sh` with the same arguments, using `exec`. `SECRETS_DIR` is exported as the directory part of the rendered secret path (everything before the final `/db_root_password`), not as the raw text | `sandbox: runtime runsc not available, trying Docker Sandboxes` |

6. gVisor without `--dev`: the rendered resolver path must be a readable file with a qualifying `nameserver` (an IPv4 address not starting with `127.`), else exit 2 naming `LLM_API_RESOLV_CONF`. The committed default file never qualifies.
7. Host start: export `CONTAINER_RUNTIME`; run `COMPOSE_PROFILES=dev docker compose [--env-file .env] --env-file docker/modes/dev.env down --remove-orphans`; then `exec docker compose <mode arguments> up --build --wait "$@"`.

What `start.sh` validates is what Compose then uses: the runtime is the one scalar every service and the settings block share; the published port and address are the same two scalars; the secret and resolver paths are the rendered, resolved paths, not the raw text (for `SECRETS_DIR=~/s` the raw value is `~/s` and the rendered one is the expanded absolute path); the other values are the same variable with the same default; and the script later runs Compose with the same environment arguments and the same shell.

Errors go to standard error and start with `error: `. A listed `runsc` that fails to start containers is an error: no fallback. The script installs nothing, signs in nowhere and changes no daemon or policy setting.

| Exit | Meaning |
|---|---|
| 0 | Started and healthy |
| 1 | `docker compose` or `sbx` failed after selection |
| 2 | Missing or invalid setting or secret; nothing started |
| 3 | No sandbox possible; nothing started |

### scripts/start-sandbox.sh (R21)

Called by `start.sh`, which has validated settings. Input: `[--dev] [up arguments]` and the exported settings, where `SECRETS_DIR` is the directory of the rendered secret path, so the secret is read from `$SECRETS_DIR/db_root_password` even when the raw setting used `~` or `..`. Bash, `set -euo pipefail`. Every `sbx` call uses `--no-input`.

**Bounded calls.** The stated prerequisites do not include `timeout` (GNU coreutils; macOS has none), so a bounded call is a helper in the script. The command runs in its own process group: `set -m` is in force only around the launch, so the script's own job control is untouched. Standard input is `/dev/null`. The helper polls (no watcher process): every 0.2 s or so it checks whether the command has ended and whether the bound has passed. The whole group is then ended: `TERM` to the group, 2 s, `KILL` to the group. This happens on a timeout (status 124), after a normal exit (so a descendant that outlived the command, or holds the output pipe of a `$( )` capture, cannot survive), on `INT` or `TERM` sent to the script, and when the script itself is gone (the poll notices that the script's PID no longer exists). No descendant of a bounded call survives any of these. Use only Bash builtins, `kill` and `sleep`; no `wait -n`, which Bash 3.2 on macOS lacks.

1. Before creating anything, collect every missing item: `sbx` on `PATH`; on Linux, `/dev/kvm` readable and writable; `sbx --no-input ls -q` succeeds within 30 s (bounded call; a timeout counts as missing, with the message `sbx did not answer within 30 s`). If any is missing, print `error: no sandbox available, nothing was started`, then `missing: gVisor runtime runsc on the Docker engine` and one `missing: ...` line per item (include the message of `sbx`, and say that `sbx login` is the user's own step). Exit 3.
2. Each forwarded value (`WEB_PORT`, `WEB_BIND_ADDRESS`, `SUBNET_PREFIX`, `AWS_REGION`, `BEDROCK_MODEL_ID`) is ASCII-only whatever the locale: test it with `LC_ALL=C` in force (or against an explicit character list), against `^[A-Za-z0-9._:/-]*$`, else exit 2 naming the setting. In a UTF-8 locale without that, `[A-Za-z0-9]` accepts `é`, `²`, `５０` and `ß`.
3. If `SANDBOX_NAME` is not an exact line of `sbx ls -q`: `sbx create --name <name> --template <template> shell`, with no workspace path, so the sandbox cannot see the host's files. Then create the marker `$HOME/.htzshop-sandbox` inside it. If creation fails, print the output of `sbx`, add `missing: a usable Docker Sandboxes (sign-in and network policy are the user's own steps)`, exit 3. An existing sandbox without the marker is not ours: exit 2, naming `SANDBOX_NAME`.
4. `sbx run --detach --name <name>` keeps it running. Wait up to 120 s in total for `sbx exec <name> docker info`: a deadline taken from the shell's `SECONDS`; each attempt is a bounded call of at most 5 s and never longer than the time left; pause 1 s between attempts. A call that never returns therefore ends the wait at 120 s plus at most 2 s, with exit 3 and `error: the engine inside the sandbox was not ready after 120 s`. Check engine 28.0 and Compose 2.33.1 or later inside, each as a bounded call of 15 s; else exit 3 naming the requirement.
5. If `$HOME/htzshop` exists inside, run the dev-environment `down --remove-orphans` there.
6. Replace `$HOME/htzshop` with the files `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `docker/`, streamed as a `tar` archive into `sbx exec -i <name>`.
7. Stream the secret over standard input into `$HOME/htzshop/secrets/db_root_password` (directory 0700, file 0444). Never pass it as an argument.
8. Write `$HOME/htzshop/.env` inside: `CONTAINER_RUNTIME=runc` (the sandbox is the isolation), `WEB_BIND_ADDRESS=0.0.0.0`, `SECRETS_DIR=./secrets`, and `WEB_PORT`, `SUBNET_PREFIX`, `AWS_REGION`, `BEDROCK_MODEL_ID` when set. `LLM_API_RESOLV_CONF` is not forwarded.
9. Inside, run `docker compose --env-file .env [--env-file docker/modes/dev.env] up --build --wait` with the up arguments passed through unaltered. On failure exit 1, publish nothing, keep the sandbox for diagnosis.
10. Publish only WEB: spec `<WEB_BIND_ADDRESS>:<WEB_PORT>:<WEB_PORT>/tcp4`, host default `127.0.0.1`. If the spec recorded in `$HOME/.htzshop-published` differs, unpublish the recorded one. Unpublish the new spec (ignore failure), `sbx port publish`, record it.
11. Print `sandbox: docker sandbox <name>`, `web: published on <address>:<port>`, and without `--dev` a line giving the command that allows Bedrock if the policy blocks it: `sbx policy allow network --sandbox <name> bedrock-runtime.<region>.amazonaws.com:443`. The script does not run it.

Stop: `sbx stop <name>` (keeps data). Resume: run `start.sh` again. `sbx rm <name>` deletes the sandbox with its database; that is the user's decision.

Build downloads inside the sandbox need the user's policy to allow the image registry, the Alpine package mirror and the Python package index.

### Documentation (R7, R10, R23)

| File | Must contain |
|---|---|
| `docs/code/docker-local.md` | Prerequisites; secrets; both start forms (script and plain Compose, dev and not); stop and mode change; settings table; addresses, ports, listen addresses, network table, exceptions and the accepted limit on direction; code-location table below; hardening exceptions; that healthy does not mean working; that no request is ever made to the emulator, so the LLM API task must verify it, and real Bedrock before release; troubleshooting (address range collision, half-initialised volume, missing resolver). The accepted limit stated per runtime, as above (by address only under `runsc`; by address and name under `runc` and in Docker Sandbox mode). The rule that setting values must be plain (below). No step connects to port 3306 |
| `docs/code/docker-sandbox.md` | Selection rules, gVisor mode, Docker Sandbox mode with steps, policy hosts, stop and removal, what is unverified, the unsandboxed setting and its risk |
| `docs/code/docker-aws.md` | The AWS mapping table below |

| Service | Code location in the image | Later task puts sources in | What changes |
|---|---|---|---|
| web | `/srv/app/public` (web directory), `/srv/app` | `public/`, `src/` | `COPY` in target `web`, `.dockerignore` |
| llm-api | `/srv/app` | `services/llm-api/` | `COPY`, `CMD`, `HEALTHCHECK` |
| website-api | `/srv/app` | `src/` | `COPY`, `CMD`, `HEALTHCHECK` (and a web server if wanted) |
| db | `/docker-entrypoint-initdb.d` (database setup), `/srv/app` | `docker/db/`, `migration/` | `COPY` or a build stage in target `db`, `.dockerignore` |
| aws-emulator | `/srv/app` | none planned | |

## AWS mapping (R23)

| Local | AWS |
|---|---|
| `web`, `llm-api`, `website-api` images | One ECS Fargate service each with task CPU architecture `X86_64`. Build and push images to ECR with `docker buildx build --platform linux/amd64 --target <name> --push` |
| gVisor or Docker Sandbox | Fargate runs each task in its own isolated virtual environment (microVM). AgentCore is not used |
| `db` | Amazon RDS for MariaDB in a series RDS offers; root secret from Secrets Manager; enable and require TLS |
| `aws-emulator`, endpoint and dummy credentials | None: Amazon Bedrock Runtime |
| `AWS_REGION`, `BEDROCK_MODEL_ID` | Task definition `environment` |
| AWS credentials | Task role allowing `bedrock:InvokeModel` (and the streaming action if used) on the chosen model or inference profile; model access enabled |
| `db_root_password` file | Task definition `secrets` as `MARIADB_ROOT_PASSWORD` (only if the DB image runs there) |
| `LISTEN_ADDRESSES` | Leave unset (all addresses) |
| `SUBNET_PREFIX`, fixed addresses, MACs, `extra_hosts`, resolver file | None: ECS Service Connect or Cloud Map provides names (`extraHosts` and `dnsServers` are invalid on Fargate) |
| Network table | `awsvpc` security groups: load balancer to web 8080; web to llm-api 8000, website-api 8080, db 3306; llm-api to website-api 8080; website-api to db 3306. These are directional |
| Egress | LLM API reaches Bedrock Runtime through a VPC endpoint or NAT; give others only what the platform needs |
| Published port | Load balancer with TLS to WEB 8080 |
| `HEALTHCHECK` | Repeat each command in the task definition `healthCheck` |
| `restart`, `depends_on` | ECS replaces failed tasks; no start order across services |
| `read_only`, `cap_drop`, user | `readonlyRootFilesystem`, `linuxParameters.capabilities.drop`, image user |
| tmpfs paths | Bind-mount volumes on the image `VOLUME` paths (no `tmpfs` on Fargate) |
| `mem_limit`, `cpus` | Task and container CPU and memory |
| `pids_limit` | No equivalent parameter; use `ulimits` `nproc` |
| `no-new-privileges` | Not available (`dockerSecurityOptions` is invalid). Exception: non-root, no capabilities, per-task isolation |
| Logs | `awslogs` driver |

## Data model

No database, table, user, grant, seed or migration is created (R2). The only state is the volume `db-data`, holding what the MariaDB image creates on first start: system schemas, `root@localhost` and the image's local `healthcheck` accounts (unused). Root is therefore not usable over the network.

## Security

| Trust boundary | Control |
|---|---|
| Container to host kernel | gVisor, or a Docker Sandbox microVM; unsandboxed only with `CONTAINER_RUNTIME=runc` (R21, R22) |
| Inside every container | Non-root, all capabilities dropped, no new privileges, read-only root, memory, CPU and process limits (R17) |
| Host and network to containers | One published port on loopback by default; isolated networks (R8, R9) |
| Container to internet | None for DB, WEBSITE API, emulator, and LLM API in dev (R11) |
| Secrets | Generated locally, mounted as a file, never in Git, images, history, arguments or logs (R19, R16). `.dockerignore` excludes `secrets/` |
| Supply chain | Digest-pinned bases, hashed Python packages, no build tools in final images (R20) |

Authentication, authorisation and input validation: none, because no application exists. Logs go to standard output and error only.

Documented exceptions (R17, R18). No container is privileged, uses host networking or mounts the Docker socket.

| Exception | Reason |
|---|---|
| `/dev/shm` and `/dev/mqueue` are writable | Engine defaults, memory-backed and counted in the memory limit |
| Under gVisor, exceeding `pids_limit` stops the whole container (then restarted); the number counts the sandbox's threads, about 35 to 55 when idle | The limit applies to the sandbox process |
| Under gVisor, the engine's seccomp profile does not apply | gVisor's own kernel is the boundary |
| Docker Sandbox mode runs containers with `runc` | The microVM is the sandbox |
| Image build steps use the engine's default builder, not `runsc` | Changing it needs daemon or builder configuration |

## Operations

| Task | Command |
|---|---|
| Secrets (once) | `./scripts/create-secrets.sh` |
| Documented start, dev | `./scripts/start.sh --dev` |
| Documented start, not dev | `./scripts/start.sh` with `AWS_REGION`, `BEDROCK_MODEL_ID`, and under gVisor `LLM_API_RESOLV_CONF` |
| Plain Compose, dev | `docker compose --env-file docker/modes/dev.env up --build --wait` (put `--env-file .env` first if `.env` exists) |
| Plain Compose, not dev | `docker compose up --build --wait` |
| Stop (host, any mode) | `docker compose --env-file docker/modes/dev.env down` |
| Logs | `docker compose --env-file docker/modes/dev.env logs` |

Outside dev, locally, no AWS credential is passed to LLM API and nothing calls Bedrock. Deployment is out of scope.

## Tasks

In order. `D` means `--env-file docker/modes/dev.env`. No verification sends an HTTP request, connects to port 3306, runs a database query or calls Bedrock.

| # | Task and files | Covers | Verification |
|---|---|---|---|
| T1 | `.dockerignore`, `.env.example`, `.gitignore`, `scripts/create-secrets.sh` | R14, R19; AC13 | `bash -n`; run twice with a temporary `SECRETS_DIR`: modes 0700 and 0444, one file, second run changes nothing; the dev render with all `.env.example` lines except `LLM_API_RESOLV_CONF` uncommented equals the render without `.env` in `services`, `networks`, `secrets` and `volumes`; `git check-ignore secrets/db_root_password .env` |
| T2 | `docker/common/*`, `docker/db/entrypoint`, `Dockerfile` target `db` | R1, R2, R12, R15 to R17, R20; AC8, AC10 | Build; hardened run (`--runtime runsc` where listed, `--read-only --cap-drop ALL`, tmpfs paths, fresh volume, throwaway password file) becomes healthy; without the secret exits 1 naming it; by inspection, image environment has `MARIADB_ROOT_HOST=localhost` and none of the settings the DB component forbids, and the initdb directory is empty. No connection to 3306 |
| T3 | `docker/php/php.ini`, `docker/web/*`, targets `php-extensions`, `php-base`, `web` | R3, R7, R12, R16, R20; AC2, AC3 | Build; hardened run healthy; `nginx -T -e /dev/stderr -c /tmp/nginx.conf` shows `fastcgi_pass`; `php-fpm -tt --fpm-config /etc/web/php-fpm.conf` succeeds; `php -m` lists `mysqli`; `mariadb --version` and `mysql --version` work; `/srv/app/public` empty; killing the nginx PID ends the container with status 1 |
| T4 | Target `website-api` | R5, R7; AC2, AC3 | Build; healthy; `php -m` lists `mysqli`; `/srv/app` empty; stop exits 0 |
| T5 | `docker/llm-api/requirements.txt`, `entrypoint`, `resolv.conf`, targets `llm-api-build`, `llm-api` | R4, R7, R14, R15, R20; AC3, AC10 | Build; `python -c "import boto3; print(boto3.__version__)"` prints 1.44.15; no `pip`; each missing setting exits 1 naming it; with settings healthy |
| T6 | `docker/aws-emulator/entrypoint`, target `aws-emulator` | R6, R12; AC1 | Build; with `DEV_MODE_CHECK=dev/true`, hardened, `--network none`: healthy; without it exits 1 |
| T7 | `docker-compose.yml` (with the settings block), `docker/modes/dev.env`, `docker/llm-api/mode-default.env` | R1, R8 to R14, R17, R18, R22; AC9, AC10, AC17 | `docker compose D config --quiet`; `config --format json` has `x-settings` with exactly the ten keys, its `container_runtime` equals the `runtime` of every service, `web_port` and `web_bind_address` equal the published entry, and every `${SUBNET_PREFIX...}` in the file has the default `10.213`; without dev (region and model set) `config --format json` contains none of `emulator`, `ACCESS_KEY`, `SECRET_ACCESS`, `ENDPOINT`, has region and model, and `llm_upstream` is not internal; without `AWS_REGION` fails naming it; every service has runtime `runsc` by default; one `ports` key |
| T8 | Run the stack, fix within T1 to T7 | AC1, AC4 to AC8, AC11 to AC13, AC15, AC17 | Checks of the Test notes with `D up --build --wait` on `runsc` where available and with `CONTAINER_RUNTIME=runc`; start with `CONTAINER_RUNTIME=absent` runs no container |
| T9 | `scripts/start.sh` | R15, R21, R22; AC10, AC15, AC16 | `bash -n`; every row of its tables and every exit code, using the `docker` shim in Test notes; the settings cases of Test notes (hostile values, `$` in values, the `SECRETS_DIR` handed to the sandbox script); real `--dev` start on a `runsc` engine |
| T10 | `scripts/start-sandbox.sh` | R21; AC16 | `bash -n`; with `docker` and `sbx` shims: each missing item gives exit 3 and no `create`; an `sbx` that never returns in step 1 or in the engine wait ends with exit 3 within the bound plus 2 s and leaves no process behind, including a descendant that holds the output pipe of a `$( )` capture, on timeout, on normal exit, on `INT` and `TERM` to the script and when the script is killed; non-ASCII values (`é`, `²`, `５０`, `ß`) exit 2 under `LANG=en_US.UTF-8`, where that locale exists; the recorded `sbx` calls match the steps, the secret appears in no argument, one publish with a loopback spec. Real sandbox run only where already usable; never sign in |
| T11 | `docs/code/docker-local.md`, `docker-sandbox.md`, `docker-aws.md` | R7, R9, R10, R23; AC18 | Follow the local steps from a clean checkout; each address, setting and container in the files appears with its AWS equivalent; the accepted limit is stated per runtime as in B3 of the QA report |
| T12 | Static review of repository and images | R2, R4, R5, R19, R20, R23, R24; AC2, AC13, AC14, AC19 | One `Dockerfile`, one Compose file; this task adds no `*.php` or `*.py` file, and no image has one in `/srv/app`; no build tool in images; every `FROM` pinned and supporting `linux/amd64`; ports above 1023; DB image OS metadata reports Ubuntu 26.04 |

### Traceability

| Requirement | Component | Tasks | Acceptance |
|---|---|---|---|
| R1 | Dockerfile, Compose file | T2 to T7, T12 | AC1, AC2 |
| R2 | DB | T2, T7, T8, T12 | AC1, AC2, AC8 |
| R3 | WEB | T3 | AC2, AC3 |
| R4 | LLM API | T5, T12 | AC2, AC3 |
| R5 | WEBSITE API | T4, T12 | AC2, AC3 |
| R6 | AWS emulator | T6, T7 | AC1, AC9 |
| R7 | Dockerfile, documentation | T3 to T5, T11 | AC2, AC18 |
| R8 | Network | T7, T8 | AC5 |
| R9 | Compose file, Network | T7, T8, T11 | AC4 |
| R10 | Network | T7, T8, T11 | AC6 |
| R11 | Network | T7, T8 | AC7, AC9 |
| R12 | Health checks, scripts, Compose | T2 to T8 | AC1, AC11 |
| R13 | Mode templates, `dev.env`, emulator | T6, T7 | AC9 |
| R14 | Settings, mode templates | T1, T5, T7 | AC9 |
| R15 | Entrypoints, Compose, `start.sh` | T2, T5, T7, T9 | AC10 |
| R16 | Logging configuration | T2, T3, T8 | AC13 |
| R17 | Dockerfile, anchor | T2 to T8 | AC12 |
| R18 | Compose file | T7, T8 | AC12 |
| R19 | Secrets | T1, T7, T12 | AC13 |
| R20 | Dockerfile, requirements | T2 to T6, T12 | AC14 |
| R21 | `start.sh`, `start-sandbox.sh` | T9, T10 | AC15, AC16 |
| R22 | Runtime default | T7, T9 | AC17 |
| R23 | Dockerfile, AWS mapping | T11, T12 | AC14, AC18 |
| R24 | Dockerfile | T12 | AC19 |

| Acceptance | AC1 | AC2 | AC3 | AC4 | AC5 | AC6 | AC7 | AC8 | AC9 | AC10 | AC11 | AC12 | AC13 | AC14 | AC15 | AC16 | AC17 | AC18 | AC19 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Tasks | T6, T8 | T3, T12 | T3 to T5 | T8 | T8 | T8 | T8 | T8 | T7 | T7, T9 | T8 | T8 | T8, T12 | T12 | T8, T9 | T9, T10 | T7, T8 | T11 | T12 |

## Test notes

Start the system (repository root):

```bash
./scripts/create-secrets.sh
./scripts/start.sh --dev --wait-timeout 600
```

**Full test command** (runs every test):

```bash
python3 -m unittest discover --start-directory tests/docker --top-level-directory tests/docker --verbose
```

- Host: Python 3.12 or later (standard library only), Docker and Compose; address probes need a Linux engine on the same host. Every directory under `tests/docker/` needs `__init__.py`.
- Tests add no file to the repository outside `tests/` and put no PHP or Python file in any container. Probes are inline commands (`php -r`, `python -c`, `perl -e`, `nc`, `bash`).
- Forbidden: HTTP requests to WEB, either API or the emulator; any connection to MariaDB's port 3306; database queries, including MariaDB's `healthcheck.sh`; Bedrock calls; signing in anywhere. Network probes use temporary listeners on spare ports only.
- Isolation: set own `COMPOSE_PROJECT_NAME`, `SUBNET_PREFIX`, `WEB_PORT`, `SECRETS_DIR` and `SANDBOX_NAME`; remove only that project (`D down -v`) and that sandbox. No prune. Image tags `htzshop/<service>:local` are shared, so build before testing. Run the stack tests one at a time.
- Bounds: healthy within 600 s including a cold build; restarted container healthy within 90 s. No performance target.

| Check | Method |
|---|---|
| AC1 | `down -v`, documented start, five services healthy |
| AC2, AC3 | Repository and image inspection as in T2 to T5 and T12 |
| AC4 | `docker port` for every container; from the host, temporary listeners on a spare port and a TCP connect on that port to every container address. Allowed to connect only to `P.1.10`, and to `P.7.11` outside dev when its listener binds there |
| AC5 | In each destination start listeners on a spare port **bound to its listen addresses** (Network table; all addresses for DB and emulator): PHP in `web` and `website-api`, Python in `llm-api` and `aws-emulator`, Perl `IO::Socket::INET` in `db`. From each source connect on that spare port by name and to every address of the destination (`nc -z -w 2`; Python `socket`; `bash` `/dev/tcp` in `db`). Allowed cells connect by name; all others fail by name and address |
| Accepted limit (R8), regression | Start the listeners on all addresses instead, on a spare port. The pairs reachable besides the allowed cells are exactly the six reverse directions of the Network section, no more: under `runsc` by address only (by name they fail); under `runc` by address and by name. The same expectation applies to Docker Sandbox mode (unverified). Test it per runtime and mode |
| Settings resolution (R15, R21), `start.sh` | With a `docker` shim and the real `docker compose config`, throwaway `.env` files and no engine: (1) an unrelated variable, in the shell or in `.env` (quoted, multi-line), containing a line `CONTAINER_RUNTIME=runc`, `AWS_REGION=x` or `BEDROCK_MODEL_ID=x` changes nothing: runtime stays `runsc`, a missing region is still reported; (2) a value of `CONTAINER_RUNTIME`, `AWS_REGION`, `BEDROCK_MODEL_ID`, `SECRETS_DIR` or `LLM_API_RESOLV_CONF` containing a newline, tab, CR, ESC, DEL, U+0085, `"` or `\` (in the shell and in `.env`, single- and multi-line quoted) exits 2 naming that setting before any other check, and `docker info` is never called; (3) shell wins over `.env`; quoted, `export` and interpolated `.env` values give what Compose uses; (4) `SECRETS_DIR=~/s` is checked at the expanded path; (5) an unreadable or reformatted JSON layout exits 2 with "cannot read settings"; (6) a value containing `$$` or a single `$` (for example in `LLM_API_RESOLV_CONF`) is used un-doubled for the file test; (7) with `SECRETS_DIR=~/s`, `scripts/start-sandbox.sh` receives the expanded directory, not `~/s` |
| AC6 | Inspect addresses; `down`; start with another `SUBNET_PREFIX`; inspect again |
| AC7 | TCP connect to a public IP on 443, and resolution of a public name, fail in `db`, `llm-api`, `website-api`, `aws-emulator` (dev). Choose a name the test host itself resolves |
| AC8 | Write a file into `/var/lib/mysql` in `db`; `up -d --force-recreate --wait db`; file present |
| Reachability after re-creation (R10) | Start a temporary listener on a spare port in `db` and connect from `web` by name. Re-create `db` as in AC8, start the listener again: `web` connects within 5 s of its start |
| AC9 | Render as in T7 |
| AC10 | Remove or empty the secret, and unset each required setting, through `start.sh` (exit 2, name) and plain Compose. With plain Compose the name appears in the command output (unset setting, missing file) or in the log of the container that fails to become healthy (empty secret; resolver under gVisor). It may create networks or other containers first |
| AC11 | Inside: `db` and `aws-emulator` `kill -TERM 1`; `web` `kill -KILL "$(cat /tmp/nginx.pid)"`; APIs `kill -KILL "$(cat /tmp/idle.pid)"`. Restart count rises and health returns. `docker kill` does not trigger a restart |
| AC12 | `docker inspect` runtime, user, read-only, capabilities, security options, limits, privileged, network mode, mounts (no anonymous volume, no socket); `CapEff` zero inside |
| AC13 | Search Git files, `docker history --no-trunc`, an export of each image, container inspect output and logs for the secret value |
| AC19 | `docker run --rm --entrypoint cat htzshop/db:local /etc/os-release` reports `ID=ubuntu` and `VERSION_ID="26.04"` after building the DB target |
| AC14 | `FROM` digests, requirement hashes, tool absence, `docker buildx imagetools inspect` for `linux/amd64` support, port numbers |
| AC15 | Documented start on a `runsc` engine: every `HostConfig.Runtime` is `runsc`, `uname -r` inside contains `gvisor`; repeat AC4, AC5, AC7 |
| AC16 | Shims first on `PATH`. A `docker` shim passes everything to the real command except `info` (returns a chosen runtime list) and records `compose up` and `down` instead of running them when testing selection. An `sbx` shim succeeds or fails per command and records arguments. "Neither": exit 3, missing items named, no `create`. Where `/dev/kvm` is not accessible, a `uname` shim reporting another system skips that check in the success cases |
| AC17 | Rendered default runtime is `runsc`; with `CONTAINER_RUNTIME` naming a runtime the engine lacks, `up` fails and no container runs |
| Root not usable over the network (R2) | Inspection only: image and container environment of `db`, and the rendered Compose configuration, have `MARIADB_ROOT_HOST=localhost` and none of the settings the DB component forbids; `/docker-entrypoint-initdb.d` is empty |

Under gVisor MariaDB logs an `io_uring` warning; it is expected.

Also test non-dev under gVisor: with a resolver file all four containers are healthy, `llm-api` connects to a public host on 443 and resolves a public name; without it `llm-api` fails naming `LLM_API_RESOLV_CONF`. Send nothing to Bedrock.

Conditionally verifiable:

| Criterion | Condition; otherwise report unverified |
|---|---|
| AC15 | Engine lists `runsc` |
| AC16, sandbox half | A usable, already signed-in Docker Sandboxes, on an engine without `runsc` or a shim hiding it. Then: stack healthy inside, `sbx port ls` shows only WEB on loopback, data survives stop and resume. The "neither" half needs only shims |
| AC17 | Literally only on an engine without `runsc`; elsewhere by the substitute check |
| AC7, AC14 | Need internet access on the test host to be meaningful |
| AC4 | Linux engine on the test host |

## Assumptions added by this design

- D1 A service connection (R8) is TCP or UDP. ICMP between containers sharing a network is not blocked.
- D2 All five containers are targets of the one `Dockerfile`.
- D3 The runtime default is `runsc` in the Compose file; the only unsandboxed setting is `CONTAINER_RUNTIME=runc`.
- D4 R21 and R22 concern the stack's containers. Image build steps on the host use the default builder.
- D5 An engine that cannot be queried counts as "no `runsc`", so the sandbox path is tried.
- D6 Under gVisor outside dev the user supplies the resolver file; the project picks no DNS server.
- D7 `config --format json` is the only source of resolved settings; its layout (2-space indentation, sorted keys) is relied on and checked, not decoded. Docker Sandbox mode copies files into a sandbox without workspace and changes no network policy.
- D8 In sandbox mode `WEB_BIND_ADDRESS` is honoured on the host; its default is loopback (R9 and R21).
- D9 Dev is selected by `docker/modes/dev.env`. The start script takes containers down before starting; data is kept.
- D10 Missing AWS credentials do not stop the start: nothing calls AWS yet, and R13 forbids static ones.
- D11 Documented ports and listen addresses are settings for later tasks; no placeholder server is added.

## Risks

| Risk | Mitigation |
|---|---|
| Docker Sandbox mode has not been run: template reference by digest, `exec -i` streaming, nested engine versions, fixed addresses, isolated networks, port publishing and persistence rest on documentation | Script stops with a message; report AC16's sandbox half unverified |
| Docker documents Linux support for Docker Sandboxes on Ubuntu 24.04 or later only | Elsewhere the fallback may fail; the script stops with the message of `sbx` |
| The mode template mechanism (`extends` with an interpolated name, `!reset`) and the layout of `config --format json` that `start.sh` reads are checked on a current Compose release, not on the minimum version | T7 and T9 render and parse both modes; an unexpected layout exits 2 with "cannot read settings"; raise the minimum version if it fails |
| The sandbox proxy or policy blocks build downloads, or injects a certificate the build does not trust | Documented; the user adjusts the policy; no policy is changed by the project |
| Name resolution and Bedrock access of LLM API inside a Docker Sandbox are unknown | Verify in the LLM API task |
| Accepted limit: a later server listening on all addresses can be reached in reverse (by address under `runsc`; by address and name under `runc`) by containers sharing a network with it | `LISTEN_ADDRESSES` set now; documented; security groups on AWS |
| Root-not-remote rests on configuration; no connection is allowed to prove it | Inspect the settings; re-check when the MariaDB image changes |
| Static host entries, MACs and listen addresses drift from the network table | One rule per connection; matrix test |
| A different gVisor release, platform or runtime flag behaves differently | Tests run on the runtime; `CONTAINER_RUNTIME=runc` is the explicit way out |
| No request is ever made to the emulator | Its Bedrock support rests on its documentation and source; the LLM API task must verify it |
| Idle containers are healthy while doing nothing | Documented; API tasks replace command and health check |
| Plain `docker compose up` after a mode change can keep the old network and emulator | Documented `down`; the script always does it |
| Interrupted first start leaves a half-initialised database volume | Secret checked first; recovery is removing the volume (data loss, user's decision) |
| WEB has outbound access and is reachable by address from the host | Accepted plan risk; loopback publishing; security groups on AWS |
| Fixed range collides with an existing network | `SUBNET_PREFIX` |
| Alpine package series disappears for the pinned base | Change base digest and series together |
