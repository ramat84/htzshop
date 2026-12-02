#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

qa_python="${SEARCH_OPTIMIZATION_PYTHON:-$PWD/src/product_api/.venv/bin/python}"
qa_llm_python="${SEARCH_OPTIMIZATION_LLM_PYTHON:-$qa_python}"
export PYTHONPATH="$PWD/src:$PWD/services/llm-api:$PWD/scripts:$PWD/tests/search-optimization${SEARCH_OPTIMIZATION_EXTRA_PYTHONPATH:+:$SEARCH_OPTIMIZATION_EXTRA_PYTHONPATH}"
"$qa_python" -c 'import fastapi, mysql.connector, httpx2'

qa_dir="$(mktemp -d)"
export COMPOSE_PROJECT_NAME="htzshop-db-verify-search-${qa_dir##*.}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME,,}"
export DB_IMPORT_TEST_PROJECT="$COMPOSE_PROJECT_NAME"
export SECRETS_DIR="$qa_dir/secrets"
export SUBNET_PREFIX="${SEARCH_OPTIMIZATION_SUBNET_PREFIX:-10.229}"
export CONTAINER_RUNTIME=runc
export DB_ROOT_PASSWORD="" DB_PASSWORD="search-optimization-test-only"
unset COMPOSE_PROFILES DB_PASSWORD_FILE
mkdir "$SECRETS_DIR"
cat > "$qa_dir/compose.yml" <<EOF_OVERRIDE
services:
  db:
    volumes:
      - "$PWD/migration/products.sql:/srv/app/migration/products.sql:ro"
    ports:
      - target: 3306
        host_ip: 127.0.0.1
networks:
  api_db:
    internal: false
    driver_opts:
      com.docker.network.bridge.gateway_mode_ipv4: nat
EOF_OVERRIDE
export COMPOSE_FILE="$PWD/docker-compose.yml:$qa_dir/compose.yml"

cleanup() {
    docker compose down --volumes
    rm -rf -- "$qa_dir"
}
trap cleanup EXIT
docker compose up -d --no-build --pull never --wait --wait-timeout 120 db
export DB_HOST=127.0.0.1 DB_USER=htzshop_reader
export DB_PORT

refresh_db_port() {
    local db_address
    db_address="$(docker compose port db 3306)"
    DB_PORT="${db_address##*:}"
}

refresh_db_port

export SEARCH_OPTIMIZATION_TEST=1

qa_status=0
if (( $# == 0 )); then
    "$qa_python" -m unittest discover -s tests/api || qa_status=1
    for suite in syntax unit sanity regression; do
        COMPOSE_FILE="$PWD/docker-compose.yml" "$qa_python" -m unittest discover -s "tests/db/$suite" || qa_status=1
    done
    "$qa_llm_python" -m unittest discover -s tests/llm-api || qa_status=1
    docker compose exec -T db /srv/app/scripts/csv_importer_client.sh <<<"DELETE FROM htzshop.products;"
    set -- syntax unit sanity regression api performance
fi
for suite in "$@"; do
    refresh_db_port
    "$qa_python" -m unittest discover -s "tests/search-optimization/$suite" || qa_status=1
done
exit "$qa_status"
