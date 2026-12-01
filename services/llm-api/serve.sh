#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s {dev|integration|production}\n' "${0##*/}" >&2
    exit 2
}

[[ $# -eq 1 ]] || usage

case "$1" in
    dev)
        default_web_api=http://127.0.0.1:8000
        options=(--port 8010 --reload --reload-dir services/llm-api/llm_api)
        ;;
    integration)
        default_web_api=http://127.0.0.1:8001
        options=(--port 8011)
        ;;
    production)
        default_web_api=http://127.0.0.1:8000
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

environment=()
[[ ! -f .env ]] || environment=(--env-file .env)
export PYTHONDONTWRITEBYTECODE=1
exec uv run --no-project "${environment[@]}" -- bash -c '
    export WEB_API_BASE_URL="${WEB_API_BASE_URL:-$1}"
    shift
    exec "$@"
' llm-api "$default_web_api" "$venv/bin/python" -m uvicorn \
    --app-dir services/llm-api --factory llm_api.main:create \
    --host 127.0.0.1 --workers 1 --http h11 --ws none \
    --no-proxy-headers --no-server-header --no-access-log --log-level warning \
    --timeout-keep-alive 5 --limit-concurrency 128 --timeout-graceful-shutdown 30 "${options[@]}"
