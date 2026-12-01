#!/bin/sh
set +x
set -eu
umask 077

secret_path=/run/mysqld/htzshop-root-password
if [ ! -f "$secret_path" ]; then
    secret_path=${MARIADB_ROOT_PASSWORD_FILE:-/run/secrets/db_root_password}
fi
if [ ! -f "$secret_path" ]; then
    secret_path=/var/lib/mysql/.htzshop-root-password
fi
if [ ! -f "$secret_path" ] || [ ! -r "$secret_path" ]; then
    printf '%s\n' 'HTZSHOP_IMPORT_SECRET_ERROR' >&2
    exit 1
fi

if ! secret_size=$(wc -c < "$secret_path") ||
    ! text_size=$(LC_ALL=C tr -d '\000' < "$secret_path" | wc -c) ||
    [ "$secret_size" -ne "$text_size" ] ||
    ! password=$(cat -- "$secret_path") || [ -z "$password" ]; then
    printf '%s\n' 'HTZSHOP_IMPORT_SECRET_ERROR' >&2
    exit 1
fi

options_file=$(mktemp /tmp/htzshop-csv-import.XXXXXXXX)
trap 'rm -f -- "$options_file"' EXIT
trap 'exit 1' HUP INT TERM

{
    printf '[client]\npassword="'
    printf '%s' "$password" | LC_ALL=C awk '
        NR > 1 { printf "\\n" }
        {
            for (i = 1; i <= length($0); i++) {
                ch = substr($0, i, 1)
                if (ch == "\\" || ch == "\"") printf "\\%s", ch
                else if (ch == "\t") printf "\\t"
                else if (ch == "\b") printf "\\b"
                else if (ch == "\r") printf "\\r"
                else printf "%s", ch
            }
        }
    '
    printf '"\n'
} > "$options_file"
unset password

exec 3<&0
mariadb --defaults-file="$options_file" --protocol=socket --user=root \
    --default-character-set=utf8mb4 --batch --binary-mode --skip-reconnect \
    --skip-column-names --unbuffered <&3 3<&- &
client_pid=$!
trap 'kill "$client_pid" 2>/dev/null || :; wait "$client_pid" || :; exit 1' HUP INT TERM
exec 3<&-
wait "$client_pid"
