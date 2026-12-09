#!/bin/bash
# Runs ON the remote as an rts job: bench run-tests for each module, one summary line per module.
# Usage: r8_py_tests.sh BENCH OUTDIR MODULE...   (module starting with "pytest:" is run with the bench python -m pytest)
BENCH=$1; OUT=$2; shift 2
export FBENCH_ROOT=$HOME/rts/frappe PATH=$HOME/rts/bin:$PATH
BDIR=$FBENCH_ROOT/benches/$BENCH; SITE=$BENCH.localhost
mkdir -p "$OUT"; cd "$BDIR" || exit 2
for m in "$@"; do
  case "$m" in
    pytest:*) f=${m#pytest:}; (cd "$BDIR/apps/huf" && "$BDIR/env/bin/python" -m pytest -q "$f") > "$OUT/$(basename "$f").log" 2>&1; rc=$?; n=$(basename "$f");;
    *) bench --site "$SITE" run-tests --module "$m" > "$OUT/$m.log" 2>&1; rc=$?; n=$m;;
  esac
  echo "RESULT $n exit=$rc" | tee -a "$OUT/summary.txt"
done
