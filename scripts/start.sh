#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

usage() {
    echo 'Usage: scripts/start.sh [--dev] [--sandbox] [Compose up options]' >&2
    exit 2
}

dev=false
sandbox=false
while (($#)); do
    case "$1" in
        --dev) dev=true ;;
        --sandbox) sandbox=true ;;
        --help|-h) usage ;;
        *) break ;;
    esac
    shift
done

compose=(docker compose)
if [[ -f .env ]]; then
    compose+=(--env-file .env)
fi
if $dev; then
    compose+=(--env-file docker/modes/dev.env)
    export LLM_PROVIDER=keyword LLM_UPSTREAM_INTERNAL=true LLM_UPSTREAM_GATEWAY_MODE=isolated
fi

docker compose version >/dev/null 2>&1 || {
    echo 'error: the Docker CLI with Compose is required' >&2
    exit 3
}

runtime="$("${compose[@]}" config --format json 2>/dev/null | awk '
    /^  "x-settings": \{/ { settings = 1 }
    settings && /^  \}/ { settings = 0 }
    settings && /^    "container_runtime": "/ {
        sub(/^    "container_runtime": "/, "")
        sub(/",?$/, "")
        print
    }
')" || {
    echo 'error: cannot resolve Compose settings' >&2
    exit 2
}
case "$runtime" in
    '') ;;
    runc) ;;
    runsc) sandbox=true ;;
    *) echo 'error: invalid CONTAINER_RUNTIME (use runc or runsc)' >&2; exit 2 ;;
esac

if $sandbox; then
    runtimes="$(timeout 15 docker info --format '{{range $name, $_ := .Runtimes}}{{println $name}}{{end}}' 2>/dev/null)" || runtimes=''
    if grep -qx runsc <<< "$runtimes"; then
        echo 'sandbox: gvisor (runtime runsc)'
        compose+=(-f docker-compose.yml -f docker-compose.runsc.yml)
    else
        echo 'sandbox: runtime runsc unavailable, trying Docker Sandboxes'
        if $dev; then
            exec ./scripts/start-sandbox.sh --dev "$@"
        fi
        exec ./scripts/start-sandbox.sh "$@"
    fi
elif [[ "$runtime" == runc ]]; then
    echo 'runtime: standard (runc)'
fi

"${compose[@]}" down --remove-orphans
exec "${compose[@]}" up --build --wait "$@"
