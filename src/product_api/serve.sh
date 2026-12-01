#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s {dev|integration|production}\n' "${0##*/}" >&2
    exit 2
}

[[ $# -eq 1 ]] || usage

case "$1" in
    dev)
        options=(--port 8000 --reload --reload-dir src/product_api)
        ;;
    integration)
        options=(--port 8001)
        ;;
    production)
        options=(--port 8000 --no-access-log)
        ;;
    *)
        usage
        ;;
esac

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
environment=()
[[ ! -f .env ]] || environment=(--env-file .env)
exec uv run --project src/product_api --locked "${environment[@]}" uvicorn \
    --app-dir src product_api.app:app --host 127.0.0.1 --workers 1 "${options[@]}"
