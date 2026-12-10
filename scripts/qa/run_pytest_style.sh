#!/bin/bash
# Run the pytest-style modules listed in scripts/qa/pytest_style_modules.txt (bench run-tests collects none of them).
#   scripts/qa/run_pytest_style.sh BENCH_DIR SITE [N]
# Uses the bench virtualenv with HUF_TEST_SITE bound (see scripts/pytest_frappe_site.py); runs the whole list N times
# (default 1) and exits non-zero if any pass fails or any listed module collects nothing (exit 5).
# The 16 empty doctype test stubs (no tests at all) are deliberately not listed.
set -u
[ $# -ge 2 ] || { echo "usage: $0 BENCH_DIR SITE [N]" >&2; exit 2; }
BENCH=$1; SITE=$2; N=${3:-1}
case $N in ''|*[!0-9]*) echo "N must be a positive integer" >&2; exit 2;; esac
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd)
MODS=$(grep -v -E '^\s*(#|$)' "$HERE/pytest_style_modules.txt")
PY=$BENCH/env/bin/python
# the bench env ships without pytest (lane.sh installs it for CI); install it once when missing
"$PY" -c 'import pytest' 2>/dev/null || uv pip install -q --python "$PY" pytest || { echo "pytest missing and not installable" >&2; exit 2; }
rc=0
for i in $(seq "$N"); do
  echo "== pass $i/$N"
  # shellcheck disable=SC2086
  env -C "$BENCH/sites" HUF_TEST_SITE="$SITE" "$PY" -m pytest -q --rootdir "$REPO" -c "$REPO/pyproject.toml" $(for m in $MODS; do echo "$REPO/$m"; done) || rc=1
done
exit $rc
