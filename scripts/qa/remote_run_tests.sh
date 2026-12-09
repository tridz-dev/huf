#!/bin/bash
# Runs ON the remote test server (as an rts job): bench run-tests for one or more modules on a QA bench.
# Usage: remote_run_tests.sh BENCH MODULE [MODULE...]
set -uo pipefail
BENCH=${1:?bench}; shift
export FBENCH_ROOT=${FBENCH_ROOT:-$HOME/rts/frappe} PATH=$HOME/rts/bin:$PATH
mkdir -p "$FBENCH_ROOT/logs"
cd "$FBENCH_ROOT/benches/$BENCH" || exit 2
rc=0
for m in "$@"; do
	echo "=== $m"
	bench --site "$BENCH.localhost" run-tests --module "$m" 2>&1 | tail -n 120 || true
	[ "${PIPESTATUS[0]}" = 0 ] || rc=1
done
exit $rc
