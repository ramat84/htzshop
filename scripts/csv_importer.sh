#!/usr/bin/env bash
set -eu

if ! python3.14 -c 'import sys; sys.exit(sys.version_info[:3] < (3, 14, 10) or sys.version_info[:2] != (3, 14))' 2>/dev/null; then
    printf '%s\n' 'CSV importer requires Python 3.14.10 or a later Python 3.14 patch release.' >&2
    exit 1
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3.14 "$script_dir/csv_importer.py" "$@"
