#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

default_template='docker.io/sbx/shell-docker-image@sha256:971ede1d6836965d8f852ab235e1b6cde766984e70a740c150dfce9d4bb91b38'

sandbox_name="${SANDBOX_NAME:-htzshop}"
sandbox_template="${SANDBOX_TEMPLATE:-$default_template}"
web_port="${WEB_PORT:-8080}"
web_bind_address="${WEB_BIND_ADDRESS:-127.0.0.1}"
secret_file="${SECRETS_DIR:-./secrets}/db_root_password"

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

check_forwarded_settings() {
    local LC_ALL=C name
    for name in WEB_PORT WEB_BIND_ADDRESS SUBNET_PREFIX AWS_REGION BEDROCK_MODEL_ID; do
        [[ "${!name:-}" =~ ^[A-Za-z0-9._:/-]*$ ]] \
            || fail 2 "invalid setting ${name}: only letters, digits and . _ : / - are allowed"
    done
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
    in_sandbox sh -c '
        [ -f "$HOME/htzshop/docker-compose.yml" ] || exit 0
        cd "$HOME/htzshop" || exit 1
        if [ -f .env ]; then set -- --env-file .env; fi
        COMPOSE_PROFILES=dev exec docker compose "$@" --env-file docker/modes/dev.env down --remove-orphans
    ' || fail 1 'docker compose down failed inside the sandbox'
}

copy_project() {
    tar -cf - Dockerfile docker-compose.yml .dockerignore docker \
        | pipe_into_sandbox sh -c \
            'rm -rf "${HOME:?}/htzshop" && mkdir -p "$HOME/htzshop" && tar -xf - -C "$HOME/htzshop"' \
        || fail 1 'could not copy the project into the sandbox'
}

copy_secret() {
    pipe_into_sandbox sh -c '
        cd "$HOME/htzshop" && mkdir -p secrets && chmod 0700 secrets \
            && (umask 077 && cat > secrets/db_root_password) && chmod 0444 secrets/db_root_password
    ' < "$secret_file" || fail 1 'could not copy the secret into the sandbox'
}

sandbox_settings() {
    local name
    printf '%s\n' CONTAINER_RUNTIME=runc WEB_BIND_ADDRESS=0.0.0.0 SECRETS_DIR=./secrets
    for name in WEB_PORT SUBNET_PREFIX AWS_REGION BEDROCK_MODEL_ID; do
        if [[ -n "${!name:-}" ]]; then
            printf '%s=%s\n' "$name" "${!name}"
        fi
    done
}

write_settings() {
    sandbox_settings | pipe_into_sandbox sh -c 'cat > "$HOME/htzshop/.env"' \
        || fail 1 'could not write the settings into the sandbox'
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

compose_arguments=(--env-file .env)
dev=false
if [[ "${1:-}" == --dev ]]; then
    dev=true
    compose_arguments+=(--env-file docker/modes/dev.env)
    shift
fi

sandbox_names=''
check_prerequisites
check_forwarded_settings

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
copy_secret
write_settings

in_sandbox sh -c 'cd "$HOME/htzshop" && exec docker compose "$@"' sh \
    "${compose_arguments[@]}" up --build --wait "$@" \
    || fail 1 "docker compose up failed, sandbox ${sandbox_name} is kept for diagnosis"

publish_web

echo "sandbox: docker sandbox ${sandbox_name}"
echo "web: published on ${web_bind_address}:${web_port}"
if ! $dev; then
    echo "if the sandbox policy blocks Bedrock, allow it with:" \
        "sbx policy allow network --sandbox ${sandbox_name} bedrock-runtime.${AWS_REGION:-}.amazonaws.com:443"
fi
