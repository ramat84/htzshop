#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

fail() {
    local status="$1"
    shift
    printf 'error: %s\n' "$*" >&2
    exit "$status"
}

setting_keys=(container_runtime web_bind_address web_port subnet_prefix secrets_dir aws_region
    bedrock_model_id llm_api_resolv_conf sandbox_name sandbox_template secret_path resolv_path)
setting_names=(CONTAINER_RUNTIME WEB_BIND_ADDRESS WEB_PORT SUBNET_PREFIX SECRETS_DIR AWS_REGION
    BEDROCK_MODEL_ID LLM_API_RESOLV_CONF SANDBOX_NAME SANDBOX_TEMPLATE SECRETS_DIR LLM_API_RESOLV_CONF)
setting_values=('' '' '' '' '' '' '' '' '' '' '' '')
setting_seen=(0 0 0 0 0 0 0 0 0 0 0 0)

key_index() {
    local index
    for index in "${!setting_keys[@]}"; do
        if [[ "${setting_keys[$index]}" == "$1" ]]; then
            printf '%s\n' "$index"
            return 0
        fi
    done
    return 1
}

record_setting() {
    local index
    index="$(key_index "$1")" || fail 2 'cannot read settings'
    setting_values[index]="$2"
    setting_seen[index]=$((setting_seen[index] + 1))
}

setting() {
    printf '%s\n' "${setting_values[$(key_index "$1")]}"
}

parse_settings() {
    local LC_ALL=C
    local settings_line='^    "([a-z_]+)": "(.*)",?$'
    local file_line='^      "file": "(.*)",?$'
    local source_line='^          "source": "(.*)",?$'
    local target_line='^          "target": "/etc/resolv\.conf",?$'
    local state=top previous='' line
    while IFS= read -r line; do
        case "$state" in
            top)
                case "$line" in
                    '  "x-settings": {') state=settings ;;
                    '  "secrets": {') state=secrets ;;
                    '    "llm-api": {') state=llm ;;
                esac
                ;;
            settings)
                if [[ "$line" == '  }' || "$line" == '  },' ]]; then
                    state=top
                elif [[ "$line" =~ $settings_line ]]; then
                    case "${BASH_REMATCH[1]}" in
                        secret_path | resolv_path) fail 2 'cannot read settings' ;;
                    esac
                    record_setting "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"
                else
                    fail 2 'cannot read settings'
                fi
                ;;
            secrets)
                if [[ "$line" == '  }' || "$line" == '  },' ]]; then
                    state=top
                elif [[ "${setting_seen[10]}" == 0 && "$line" =~ $file_line ]]; then
                    record_setting secret_path "${BASH_REMATCH[1]}"
                fi
                ;;
            llm)
                if [[ "$line" == '    }' || "$line" == '    },' ]]; then
                    state=top
                elif [[ "$line" =~ $target_line && "$previous" =~ $source_line ]]; then
                    record_setting resolv_path "${BASH_REMATCH[1]}"
                fi
                ;;
        esac
        previous="$line"
    done <<< "$1"
}

validate_settings() {
    local LC_ALL=C
    local index value dollar='$'
    for index in "${!setting_keys[@]}"; do
        [[ "${setting_seen[$index]}" == 1 ]] || fail 2 'cannot read settings'
    done
    for index in "${!setting_keys[@]}"; do
        value="${setting_values[$index]}"
        if [[ "$value" == *'"'* || "$value" == *'\'* || "$value" == *[[:cntrl:]]* \
            || "$value" == *$'\xc2'[$'\x80'-$'\x9f']* ]]; then
            fail 2 "invalid value for setting ${setting_names[$index]}"
        fi
        setting_values[index]="${value//\$\$/$dollar}"
    done
}

engine_has_runsc() {
    local runtimes
    runtimes="$(docker info --format '{{range $name, $_ := .Runtimes}}{{println $name}}{{end}}' 2> /dev/null)" \
        || return 1
    grep -qx runsc <<< "$runtimes"
}

has_external_nameserver() {
    local octet='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
    local ipv4="^(${octet}\.){3}${octet}$"
    local keyword address rest
    while read -r keyword address rest || [[ -n "$keyword" ]]; do
        if [[ "$keyword" == nameserver && "$address" =~ $ipv4 && "$address" != 127.* ]]; then
            return 0
        fi
    done < "$1"
    return 1
}

docker compose version > /dev/null 2>&1 \
    || fail 3 'the Docker CLI with Compose is required: docker compose version failed'

compose=(docker compose)
if [[ -f .env ]]; then
    compose+=(--env-file .env)
fi
dev_compose=("${compose[@]}" --env-file docker/modes/dev.env)

if [[ "${1:-}" == --dev ]]; then
    dev=true
    mode_compose=("${dev_compose[@]}")
    unset COMPOSE_PROFILES LLM_UPSTREAM_INTERNAL LLM_UPSTREAM_GATEWAY_MODE
else
    dev=false
    mode_compose=("${compose[@]}")
    export COMPOSE_PROFILES='' LLM_UPSTREAM_INTERNAL=false LLM_UPSTREAM_GATEWAY_MODE=nat
fi

rendered="$(COMPOSE_PROFILES=dev "${dev_compose[@]}" config --format json)" \
    || fail 2 'cannot resolve settings'

parse_settings "$rendered"
validate_settings

container_runtime="$(setting container_runtime)"
case "$container_runtime" in
    runsc | runc) ;;
    *) fail 2 'invalid setting CONTAINER_RUNTIME: use runsc or runc' ;;
esac

secret_file="$(setting secret_path)"
[[ -f "$secret_file" && -r "$secret_file" && -s "$secret_file" ]] \
    || fail 2 "missing required secret db_root_password: ${secret_file} must be a readable, non-empty file;" \
        'run scripts/create-secrets.sh'

if ! $dev; then
    [[ -n "$(setting aws_region)" ]] || fail 2 'missing required setting AWS_REGION'
    [[ -n "$(setting bedrock_model_id)" ]] || fail 2 'missing required setting BEDROCK_MODEL_ID'
fi

if [[ "$container_runtime" == runc ]]; then
    echo 'sandbox: none (CONTAINER_RUNTIME=runc was set explicitly)'
elif engine_has_runsc; then
    echo 'sandbox: gvisor (runtime runsc)'
    if ! $dev; then
        resolv_conf="$(setting resolv_path)"
        [[ -f "$resolv_conf" && -r "$resolv_conf" ]] && has_external_nameserver "$resolv_conf" \
            || fail 2 'missing or invalid setting LLM_API_RESOLV_CONF: under gVisor outside dev it must name' \
                'a readable file with a non-loopback IPv4 nameserver'
    fi
else
    echo 'sandbox: runtime runsc not available, trying Docker Sandboxes'
    export WEB_PORT="$(setting web_port)" WEB_BIND_ADDRESS="$(setting web_bind_address)" \
        SUBNET_PREFIX="$(setting subnet_prefix)" AWS_REGION="$(setting aws_region)" \
        BEDROCK_MODEL_ID="$(setting bedrock_model_id)" SECRETS_DIR="${secret_file%/*}" \
        SANDBOX_NAME="$(setting sandbox_name)" SANDBOX_TEMPLATE="$(setting sandbox_template)"
    exec ./scripts/start-sandbox.sh "$@"
fi

export CONTAINER_RUNTIME="$container_runtime"
COMPOSE_PROFILES=dev "${dev_compose[@]}" down --remove-orphans || fail 1 'docker compose down failed'

if $dev; then
    shift
fi
exec "${mode_compose[@]}" up --build --wait "$@"
