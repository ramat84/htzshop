#!/usr/bin/env bash
set -euo pipefail

if ! python3.14 -c 'import sys; sys.exit(sys.version_info[:3] < (3, 14, 10) or sys.version_info[:2] != (3, 14))' 2>/dev/null; then
    printf '%s\n' 'Search optimization requires Python 3.14.10 or a later Python 3.14 patch release.' >&2
    exit 1
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
env_file="$script_dir/../.env"
if [[ -f "$env_file" ]]; then
    if ! command -v uv >/dev/null; then
        printf '%s\n' 'Search optimization requires uv to read the project .env.' >&2
        exit 1
    fi
    exec uv run --no-project --env-file "$env_file" -- python3.14 "$script_dir/optimize.py" "$@"
fi
exec python3.14 "$script_dir/optimize.py" "$@"
