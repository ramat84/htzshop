#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1

npm --prefix src/react run build || exit 1

status=0
python3 -B -m unittest discover -v -s tests/shop -t . || status=1
shopt -s nullglob
browser_tests=(tests/shop/automation/*.test.mjs tests/shop/visual/*.test.mjs)
if (("${#browser_tests[@]}" == 0)); then
    printf '%s\n' 'No shop browser tests found.' >&2
    status=1
else
    node --test --test-concurrency=1 "${browser_tests[@]}" || status=1
fi
exit "$status"
