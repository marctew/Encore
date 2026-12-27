#!/usr/bin/env bash
# Runs every check script, three at a time, with the venv's Python, in a folder of its own that's removed afterwards.
# Prints one line each, and every FAIL line; exits non-zero if any of them fails. Takes under a minute.
#   tools/check_all.sh [python]
set -uo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PY="${1:-$REPO/venv/bin/python}"
WORK="$(mktemp -d -t encore-checks-XXXXXX)"
export WORK
trap 'rm -rf "$WORK"' EXIT
cd "$REPO" || exit 1

one() {
    local name log
    name="$(basename "$1" .py)" log="$WORK/$(basename "$1" .py).log"
    # Never the live data: each script makes its own, and nothing from the service's environment reaches it.
    if env -u ENCORE_DATA -u ENCORE_CACHE -u ENCORE_TRUSTED_PROXY TMPDIR="$WORK" PYTHONDONTWRITEBYTECODE=1 \
        timeout 300 nice "$PY" "$1" >"$log" 2>&1; then
        echo "ok      $name ($(grep -c '^PASS' "$log") passed)"
    else
        echo "FAILED  $name"
        grep '^FAIL' "$log" || tail -15 "$log"
        return 1
    fi
}
export -f one
# The slowest first, so it isn't left running by itself at the end.
{ echo tools/check_youtube.py; ls tools/check_*.py | grep -v youtube; } | xargs -P 3 -I{} bash -c 'one {}' || exit 1
