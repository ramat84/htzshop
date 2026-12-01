#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

docker compose build
PYTHONPATH=src uv run --project src/product_api --locked python -m unittest discover -s tests/api

temporary_directory="$(mktemp -d)"
trap 'rm -rf -- "$temporary_directory"' EXIT
(
    unset COMPOSE_FILE COMPOSE_PROFILES
    export COMPOSE_PROJECT_NAME="htzshop-db-verify-finalize-${temporary_directory##*.}"
    COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME,,}"
    export DB_IMPORT_TEST_PROJECT="$COMPOSE_PROJECT_NAME"
    export SECRETS_DIR="$temporary_directory/secrets"
    export SUBNET_PREFIX="${FINALIZE_DB_SUBNET_PREFIX:-10.217}"
    export CONTAINER_RUNTIME=runc
    export DB_ROOT_PASSWORD="" DB_PASSWORD=""
    mkdir "$SECRETS_DIR"
    trap 'docker compose down --volumes' EXIT
    docker compose up -d --wait --wait-timeout 120 db
    for suite in syntax unit sanity regression; do
        python3 -m unittest discover -s "tests/db/$suite"
    done
)
llm_venv="$temporary_directory/llm-venv"
uv venv --python 3.14 "$llm_venv"
uv pip sync --python "$llm_venv/bin/python" --require-hashes services/llm-api/requirements.txt
PYTHONPATH=services/llm-api "$llm_venv/bin/python" -m unittest discover -s tests/llm-api

python3 -m unittest discover -s tests/docker
bash tests/shop/run.sh

FINALIZE_COMPOSE_TEST=1 python3 -m unittest discover -s tests/finalize
