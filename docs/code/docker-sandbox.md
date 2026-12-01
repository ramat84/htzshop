# Docker: sandbox modes

Local containers run inside a sandbox: gVisor if the engine has it, otherwise a Docker Sandbox, otherwise nothing starts. Local running is described in [docker-local.md](docker-local.md).

## Selection

`scripts/start.sh` first checks the settings and the secret, then takes the first matching row and prints its line.

| Condition | Action | Output line |
|---|---|---|
| `CONTAINER_RUNTIME=runc` | Start on the host, unsandboxed | `sandbox: none (CONTAINER_RUNTIME=runc was set explicitly)` |
| The engine lists a runtime named `runsc` | Start on the host under gVisor | `sandbox: gvisor (runtime runsc)` |
| Anything else, including an engine that cannot be queried | `scripts/start-sandbox.sh` | `sandbox: runtime runsc not available, trying Docker Sandboxes` |

A listed `runsc` that fails to start containers is an error. There is no fallback in that case. The scripts install nothing, sign in nowhere and change no Docker daemon or sandbox policy setting.

A plain `docker compose up` also uses `runsc` by default, so it fails on an engine without it instead of starting unsandboxed. It never uses a Docker Sandbox.

## gVisor mode

Prerequisites: Docker Engine 28.0 or later with the runtime `runsc` registered. Installing and registering gVisor is the host owner's task.

| Behaviour under gVisor | Consequence |
|---|---|
| The engine's name resolver does not work | Services use the host entries of `docker-compose.yml`. WEB cannot resolve external names |
| LLM API outside dev must resolve names | Set `LLM_API_RESOLV_CONF` to a host file with a non-loopback IPv4 `nameserver` that containers can reach |
| Exceeding the process limit stops the whole container | It is restarted. About 35 to 55 of the limit is used when idle |
| The engine's seccomp profile does not apply | The gVisor kernel is the boundary |

Image build steps use the engine's default builder, not `runsc`.

## Docker Sandbox mode

The whole stack runs inside one Docker Sandbox, a microVM with its own Docker engine, from the same `Dockerfile` and `docker-compose.yml`. The containers inside use `runc`, because the microVM is the sandbox.

Prerequisites: `sbx` on `PATH`, signed in (`sbx login` is your own step), a global network policy chosen by you, and hardware virtualisation (`/dev/kvm` readable and writable on Linux). The inner engine must be 28.0 or later with Compose 2.33.1 or later. Docker documents Linux support for Docker Sandboxes on Ubuntu 24.04 or later only.

Start it with `scripts/start.sh` on an engine without `runsc`. `scripts/start-sandbox.sh` is not meant to be run directly, because `start.sh` checks the settings first. Every `sbx` call uses `--no-input`.

1. Check the prerequisites. If any is missing, list all missing items and exit 3 without creating anything. `sbx ls` must answer within 30 seconds, otherwise it counts as missing.
2. Check that `WEB_PORT`, `WEB_BIND_ADDRESS`, `SUBNET_PREFIX`, `AWS_REGION` and `BEDROCK_MODEL_ID` contain only letters, digits and `. _ : / -`, as ASCII characters whatever the locale.
3. Create the sandbox `SANDBOX_NAME` from `SANDBOX_TEMPLATE`, without a workspace, so it cannot see the host's files, and mark it with `$HOME/.htzshop-sandbox`. An existing sandbox without that marker is not touched.
4. Keep it running and wait up to 120 seconds in total for its Docker engine (each attempt is cut off after 5 seconds, so a call that never returns cannot stall the start; exit 3 after 120 seconds). Then check the engine and Compose versions, each within 15 seconds.
5. Take down a stack left by an earlier start.
6. Replace `$HOME/htzshop` inside with `Dockerfile`, `docker-compose.yml`, `.dockerignore` and `docker/`.
7. Send the database secret over standard input into `$HOME/htzshop/secrets/`.
8. Write `$HOME/htzshop/.env` inside with `CONTAINER_RUNTIME=runc`, `WEB_BIND_ADDRESS=0.0.0.0`, `SECRETS_DIR=./secrets` and, when set, `WEB_PORT`, `SUBNET_PREFIX`, `AWS_REGION` and `BEDROCK_MODEL_ID`. `LLM_API_RESOLV_CONF` is not forwarded.
9. Run `docker compose up --build --wait` inside. On failure publish nothing and keep the sandbox for diagnosis.
10. Publish only the WEB port, on the host at `WEB_BIND_ADDRESS` (default `127.0.0.1`) and `WEB_PORT`. The published specification is recorded in `$HOME/.htzshop-published` and replaced when it changes.
11. Print the sandbox name and the published address.

`WEB_BIND_ADDRESS` inside the sandbox is `0.0.0.0`; the value you set controls the host side only.

### Network policy

Your sandbox network policy must allow the build downloads:

| Purpose | Hosts |
|---|---|
| Container images (Docker Hub) | `registry-1.docker.io`, `auth.docker.io` and the content delivery host the registry redirects to |
| Alpine packages | `dl-cdn.alpinelinux.org` |
| Python packages | `pypi.org`, `files.pythonhosted.org` |

If the policy proxy injects its own certificate, the build can fail because it does not trust it. Adjusting the policy is your step.

Outside dev, LLM API will need Amazon Bedrock. The start prints this command and does not run it:

```bash
sbx policy allow network --sandbox <name> bedrock-runtime.<region>.amazonaws.com:443
```

### Stop, resume and removal

| Task | Command |
|---|---|
| Stop, keeping the data | `sbx stop <name>` |
| Resume | `scripts/start.sh`, with `--dev` for dev |
| Remove | `sbx rm <name>`. This deletes the sandbox together with its database. Do it only if you no longer need the data |

### Unverified

Docker Sandbox mode has been tested only with stand-ins for `sbx` and for the engine inside the sandbox. It has not run in a real sandbox. Unverified:

- the template reference by digest, and what the template contains;
- how `sbx` passes arguments and standard input to a command inside the sandbox;
- the versions of the inner engine and Compose;
- fixed addresses, isolated networks and image builds inside the sandbox;
- port publishing, and persistence of the database across stop and resume;
- name resolution and Amazon Bedrock access of LLM API inside the sandbox.

The pinned template receives no fixes until `SANDBOX_TEMPLATE` or the default in `scripts/start-sandbox.sh` is changed.

## Unsandboxed

`CONTAINER_RUNTIME=runc` is the only supported way to run without a sandbox:

```bash
CONTAINER_RUNTIME=runc ./scripts/start.sh --dev
```

Risk: the containers share the host kernel. A kernel or runtime flaw reachable from a container affects the host. The remaining controls (non-root users, no capabilities, read-only root filesystem, limits, isolated networks) still apply, but they are not a sandbox. Do not set other runtime names: a plain `docker compose up` passes any name to the engine, and the engine may offer other unsandboxed runtimes.
