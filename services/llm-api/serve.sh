#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s {dev|integration|production}\n' "${0##*/}" >&2
    exit 2
}

require() {
    local name
    for name in "$@"; do
        if [[ -z "${!name:-}" ]]; then
            printf 'error: missing required setting %s\n' "$name" >&2
            exit 1
        fi
    done
}

[[ $# -eq 1 ]] || usage

case "$1" in
    dev)
        export AWS_REGION="${AWS_REGION:-us-east-1}"
        export BEDROCK_MODEL_ID="${BEDROCK_MODEL_ID:-amazon.nova-lite-v1:0}"
        export AWS_ENDPOINT_URL_BEDROCK_RUNTIME="${AWS_ENDPOINT_URL_BEDROCK_RUNTIME:-http://127.0.0.1:4566}"
        export WEB_API_BASE_URL="${WEB_API_BASE_URL:-http://127.0.0.1:8000}"
        unset AWS_PROFILE AWS_SESSION_TOKEN AWS_WEB_IDENTITY_TOKEN_FILE AWS_ROLE_ARN
        export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_EC2_METADATA_DISABLED=true
        export AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null
        options=(--port 8010 --reload --reload-dir services/llm-api/llm_api)
        ;;
    integration)
        require AWS_REGION BEDROCK_MODEL_ID
        export WEB_API_BASE_URL="${WEB_API_BASE_URL:-http://127.0.0.1:8001}"
        options=(--port 8011)
        ;;
    production)
        require AWS_REGION BEDROCK_MODEL_ID WEB_API_BASE_URL LLM_API_ALLOWED_HOSTS
        unset AWS_ENDPOINT_URL_BEDROCK_RUNTIME
        options=(--port 8010)
        ;;
    *)
        usage
        ;;
esac

if ! command -v uv >/dev/null; then
    printf 'error: uv is not installed\n' >&2
    exit 1
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
venv="${LLM_API_VENV:-${XDG_CACHE_HOME:-$HOME/.cache}/htzshop/llm-api-venv}"
if [[ ! -x "$venv/bin/python" ]]; then
    uv venv --no-python-downloads --python 3.14 "$venv"
fi
uv pip sync --quiet --python "$venv/bin/python" --require-hashes --only-binary :all: services/llm-api/requirements.txt

export PYTHONDONTWRITEBYTECODE=1
exec "$venv/bin/python" -m uvicorn --app-dir services/llm-api --factory llm_api.main:create \
    --host 127.0.0.1 --workers 1 --http h11 --ws none \
    --no-proxy-headers --no-server-header --no-access-log --log-level warning \
    --timeout-keep-alive 5 --limit-concurrency 128 --timeout-graceful-shutdown 30 "${options[@]}"
