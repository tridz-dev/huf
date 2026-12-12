#!/bin/bash
# Run the pytest-style tests listed in scripts/qa/pytest_style_modules.txt (bench run-tests collects none of them).
#   scripts/qa/run_pytest_style.sh BENCH_DIR SITE [N]
# Uses the bench virtualenv with HUF_TEST_SITE bound (see scripts/pytest_frappe_site.py). Each listed entry (a file or
# a path::Node id) gets its own pytest call; the whole list runs N times (default 1). Exits non-zero if any entry
# fails or collects nothing (pytest exit 5), and prints one RESULT line per entry.
set -u
[ $# -ge 2 ] || { echo "usage: $0 BENCH_DIR SITE [N]" >&2; exit 2; }
BENCH=$1; SITE=$2; N=${3:-1}
case $N in ''|*[!0-9]*) echo "N must be a positive integer" >&2; exit 2;; esac
[ "$N" -ge 1 ] || { echo "N must be >= 1" >&2; exit 2; }
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd)
MODS=$(grep -v -E '^\s*(#|$)' "$HERE/pytest_style_modules.txt")
PY=$BENCH/env/bin/python
# the bench env ships without pytest (lane.sh installs it for CI); install it once when missing
"$PY" -c 'import pytest' 2>/dev/null || uv pip install -q --python "$PY" pytest || { echo "pytest missing and not installable" >&2; exit 2; }
rc=0
for i in $(seq "$N"); do
  echo "== pass $i/$N"
  for m in $MODS; do
    env -C "$BENCH/sites" HUF_TEST_SITE="$SITE" "$PY" -m pytest -q -p no:cacheprovider --rootdir "$REPO" -c "$REPO/pyproject.toml" "$REPO/$m" > "${TMPDIR:-/tmp}/pstyle.$$.log" 2>&1
    e=$?
    echo "RESULT pass=$i exit=$e $m $(tail -1 "${TMPDIR:-/tmp}/pstyle.$$.log")"
    [ "$e" = 0 ] || { rc=1; tail -40 "${TMPDIR:-/tmp}/pstyle.$$.log"; }
  done
done
rm -f "${TMPDIR:-/tmp}/pstyle.$$.log"
exit $rc
