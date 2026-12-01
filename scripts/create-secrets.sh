#!/usr/bin/env bash
set -euo pipefail

repository="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repository"

secrets_dir="${SECRETS_DIR:-${repository}/secrets}"
secret_file="${secrets_dir}/db_root_password"

mkdir -p -- "$secrets_dir"
chmod 0700 -- "$secrets_dir"

if [[ -e "$secret_file" || -L "$secret_file" ]]; then
    printf 'exists, not changed: %s\n' "$secret_file"
    exit 0
fi

password="$(od -An -v -tx1 -N32 /dev/urandom | tr -d ' \n')"
(
    umask 077
    set -o noclobber
    printf '%s' "$password" > "$secret_file"
)
chmod 0444 -- "$secret_file"
printf 'created: %s\n' "$secret_file"
