#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

fail() {
    local status="$1"
    shift
    printf 'error: %s\n' "$*" >&2
    exit "$status"
}

in_sandbox() {
    sbx --no-input exec "$sandbox_name" "$@"
}

pipe_into_sandbox() {
    sbx --no-input exec -i "$sandbox_name" "$@"
}

end_group() {
    local group="$1" deadline
    kill -TERM -- "-$group" 2> /dev/null || return 0
    deadline=$((SECONDS + 2))
    while kill -0 -- "-$group" 2> /dev/null && ((SECONDS < deadline)); do
        sleep 0.1
    done
    kill -KILL -- "-$group" 2> /dev/null || true
}

bounded() {
    local limit="$1" command_pid deadline status=0 timed_out=false
    shift
    set -m
    "$@" < /dev/null &
    command_pid=$!
    set +m
    trap 'end_group "$command_pid"; exit 130' INT TERM
    deadline=$((SECONDS + limit))
    while kill -0 "$command_pid" 2> /dev/null; do
        if ((SECONDS >= deadline)); then
            timed_out=true
            break
        fi
        if ! kill -0 "$$" 2> /dev/null; then
            end_group "$command_pid"
            exit 143
        fi
        sleep 0.1
    done
    end_group "$command_pid"
    if wait "$command_pid" 2> /dev/null; then
        status=0
    else
        status=$?
    fi
    trap - INT TERM
    if $timed_out; then
        return 124
    fi
    return "$status"
}

version_at_least() {
    local version="$1" minimum="$2"
    [[ "$version" =~ ^v?([0-9]+)\.([0-9]+)(\.([0-9]+))? ]] || return 1
    ((10#${BASH_REMATCH[1]} * 1000000 + 10#${BASH_REMATCH[2]} * 1000 + 10#${BASH_REMATCH[4]:-0} >= minimum))
}

check_prerequisites() {
    local missing=() status
    if ! command -v sbx > /dev/null; then
        missing+=('Docker Sandboxes CLI sbx on PATH')
    else
        status=0
        sandbox_names="$(bounded 30 sbx --no-input ls -q 2>&1)" || status=$?
        if [[ "$status" == 124 ]]; then
            missing+=('sbx did not answer within 30 s (sbx login is your own step)')
        elif [[ "$status" != 0 ]]; then
            missing+=("a working sbx (sbx login is your own step), it answered: ${sandbox_names//$'\n'/ }")
        fi
    fi
    if [[ "$(uname -s)" == Linux && ! (-r /dev/kvm && -w /dev/kvm) ]]; then
        missing+=('read and write access to /dev/kvm (hardware virtualisation)')
    fi
    if ((${#missing[@]})); then
        echo 'error: no sandbox available, nothing was started' >&2
        printf 'missing: %s\n' 'gVisor runtime runsc on the Docker engine' "${missing[@]}" >&2
        exit 3
    fi
}

create_sandbox() {
    local output
    if ! output="$(sbx --no-input create --name "$sandbox_name" --template "$sandbox_template" shell 2>&1)"; then
        printf '%s\n' "$output" >&2
        echo 'error: the sandbox could not be created, nothing was started' >&2
        echo "missing: a usable Docker Sandboxes (sign-in and network policy are the user's own steps)" >&2
        exit 3
    fi
    in_sandbox sh -c 'touch "$HOME/.htzshop-sandbox"' \
        || fail 1 "could not mark the new sandbox ${sandbox_name}"
}

check_ownership() {
    local status=0
    in_sandbox sh -c 'test -f "$HOME/.htzshop-sandbox"' || status=$?
    case "$status" in
        0) ;;
        1) fail 2 "invalid setting SANDBOX_NAME: sandbox ${sandbox_name} was not created by this project" ;;
        *) fail 1 "could not inspect sandbox ${sandbox_name}" ;;
    esac
}

wait_for_engine() {
    local deadline=$((SECONDS + 120)) left status
    while true; do
        left=$((deadline - SECONDS))
        ((left > 0)) || fail 3 'the engine inside the sandbox was not ready after 120 s'
        status=0
        bounded $((left < 5 ? left : 5)) sbx --no-input exec "$sandbox_name" docker info > /dev/null 2>&1 || status=$?
        if [[ "$status" == 0 ]]; then
            return 0
        fi
        sleep 1
    done
}

check_versions() {
    local engine_version compose_version
    engine_version="$(bounded 15 sbx --no-input exec "$sandbox_name" docker version --format '{{.Server.Version}}')" \
        || engine_version=''
    version_at_least "$engine_version" 28000000 \
        || fail 3 "the sandbox needs Docker Engine 28.0 or later, found: ${engine_version:-none}"
    compose_version="$(bounded 15 sbx --no-input exec "$sandbox_name" docker compose version --short)" \
        || compose_version=''
    version_at_least "$compose_version" 2033001 \
        || fail 3 "the sandbox needs Docker Compose 2.33.1 or later, found: ${compose_version:-none}"
}

stop_previous_stack() {
    bounded 60 sbx --no-input exec "$sandbox_name" sh -c '
        [ -f "$HOME/htzshop/docker-compose.yml" ] || exit 0
        cd "$HOME/htzshop" || exit 1
        if [ -f .env ]; then set -- --env-file .env; fi
        if [ -f docker/llm-api/mode-default.env ]; then
            export COMPOSE_PROFILES=dev
            set -- "$@" --env-file docker/modes/dev.env
        fi
        exec docker compose "$@" down --remove-orphans
    ' || fail 1 'docker compose down failed inside the sandbox'
}

copy_project() {
    local path matches=() files=()
    while IFS= read -r path; do
        [[ "$path" == '!'* ]] || continue
        mapfile -t matches < <(compgen -G "${path:1}")
        for path in "${matches[@]}"; do
            [[ "$path" == src/product_api/fixture.py || -L "$path" || ! -f "$path" ]] || files+=("$path")
        done
    done < .dockerignore
    tar -cf - Dockerfile docker-compose.yml docker/modes/dev.env .dockerignore \
        scripts/csv_importer.sh scripts/csv_importer.py "${files[@]}" \
        | pipe_into_sandbox sh -c '
            umask 077
            rm -rf "${HOME:?}/htzshop" && mkdir -p "$HOME/htzshop" && tar -xf - -C "$HOME/htzshop"
        ' || fail 1 'could not copy the project into the sandbox'
}

copy_root_credential() {
    local source="$1"
    [[ -f "$source" && -r "$source" ]] || return 0
    pipe_into_sandbox sh -ec '
        umask 077
        cd "$HOME/htzshop" && mkdir -p secrets && cat > secrets/db_root_password
    ' < "$source" || fail 1 'could not copy the root credential into the sandbox'
}

sandbox_configuration() {
    python3 -c '
import json
import re
import sys

config = json.load(sys.stdin)
settings, services = config["x-settings"], config["services"]
db, web, llm = (services[name] for name in ("db", "web", "llm-api"))
binds = {
    mount["target"]: mount["source"].replace("$$", "$")
    for mount in db["volumes"] if mount["type"] == "bind"
}
port = web["ports"][0]
name, template = settings["sandbox_name"], settings["sandbox_template"]
host_settings = {
    "SANDBOX_NAME": name,
    "SANDBOX_TEMPLATE": template,
    "WEB_BIND_ADDRESS": port["host_ip"],
    "WEB_PORT": str(port["published"]),
}
for key, value in host_settings.items():
    if not re.fullmatch(r"[A-Za-z0-9._:/@-]+", value, flags=re.ASCII):
        sys.exit(f"error: invalid setting {key}")
if name.startswith("-"):
    sys.exit("error: invalid setting SANDBOX_NAME")

listen = web["environment"]["LISTEN_ADDRESSES"]
subnet = ".".join(listen.split(".")[:2])
edge = config["networks"]["llm_upstream"]
dotenv = {
    "WEB_BIND_ADDRESS": "0.0.0.0",
    "WEB_PORT": host_settings["WEB_PORT"],
    "SUBNET_PREFIX": subnet,
    "SECRETS_DIR": "./secrets",
    "LLM_UPSTREAM_INTERNAL": str(edge.get("internal", False)).lower(),
    "LLM_UPSTREAM_GATEWAY_MODE": edge["driver_opts"]["com.docker.network.bridge.gateway_mode_ipv4"],
    "COMPOSE_PROJECT_NAME": config["name"],
    **db["environment"],
    **{key: value for key, value in web["environment"].items() if key != "LISTEN_ADDRESSES"},
    **{key: value for key, value in llm["environment"].items() if key != "LISTEN_ADDRESS"},
}

if dotenv["LLM_PROVIDER"] == "keyword":
    for key in ("ANTHROPIC_API_KEY", "OPENAI_COMPATIBLE_API_KEY"):
        dotenv[key] = ""

lines = []
for key, value in dotenv.items():
    if any(ord(character) < 32 for character in value):
        sys.exit(f"error: invalid setting {key}")
    lines.append(f"{key}={json.dumps(value, ensure_ascii=False)}")
for field in (
    name, template, port["host_ip"], str(port["published"]),
    binds["/run/htzshop-secrets"],
    "\n".join(lines) + "\n",
):
    sys.stdout.buffer.write(field.encode() + bytes([0]))
'
}

publish_web() {
    local spec="${web_bind_address}:${web_port}:${web_port}/tcp4" published
    published="$(in_sandbox sh -c 'cat "$HOME/.htzshop-published" 2> /dev/null || true')" \
        || fail 1 "could not inspect sandbox ${sandbox_name}"
    if [[ -n "$published" && "$published" != "$spec" ]]; then
        sbx --no-input port unpublish "$sandbox_name" "$published" > /dev/null 2>&1 \
            || echo "warning: could not unpublish ${published}" >&2
    fi
    sbx --no-input port unpublish "$sandbox_name" "$spec" > /dev/null 2>&1 || true
    sbx --no-input port publish "$sandbox_name" "$spec" > /dev/null || fail 1 "could not publish ${spec}"
    in_sandbox sh -c 'printf "%s\n" "$1" > "$HOME/.htzshop-published"' sh "$spec" \
        || fail 1 'could not record the published port'
}

compose=(docker compose)
if [[ -f .env ]]; then
    compose+=(--env-file .env)
fi
if [[ "${1:-}" == --dev ]]; then
    export LLM_PROVIDER=keyword LLM_UPSTREAM_INTERNAL=true LLM_UPSTREAM_GATEWAY_MODE=isolated
    shift
fi

sandbox_names=''
check_prerequisites
command -v python3 > /dev/null || fail 3 'sandbox startup requires python3'
mapfile -d '' -t settings < <("${compose[@]}" config --format json 2>/dev/null | sandbox_configuration)
(("${#settings[@]}" == 6)) || fail 2 'cannot resolve sandbox settings'
sandbox_name="${settings[0]}"
sandbox_template="${settings[1]}"
web_bind_address="${settings[2]}"
web_port="${settings[3]}"
secrets_dir="${settings[4]}"

if grep -qxF -- "$sandbox_name" <<< "$sandbox_names"; then
    check_ownership
else
    create_sandbox
fi

sbx --no-input run --detach --name "$sandbox_name" > /dev/null || fail 1 "could not run sandbox ${sandbox_name}"
wait_for_engine
check_versions
stop_previous_stack
copy_project
copy_root_credential "$secrets_dir/db_root_password"
printf '%s' "${settings[5]}" | pipe_into_sandbox sh -c 'umask 077 && cat > "$HOME/htzshop/.env"' \
    || fail 1 'could not write the settings into the sandbox'

bounded 900 sbx --no-input exec "$sandbox_name" sh -c '
    cd "$HOME/htzshop" && exec docker compose --env-file .env up --build --wait --wait-timeout 360 "$@"
' sh "$@" || fail 1 "docker compose up failed, sandbox ${sandbox_name} is kept for diagnosis"

publish_web

echo "sandbox: docker sandbox ${sandbox_name}"
echo "web: published on ${web_bind_address}:${web_port}"
