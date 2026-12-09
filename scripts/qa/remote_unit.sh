#!/bin/bash
# Runs ON the remote: unittest the gateway reliability + telegram management modules from checkout $1 with a bench python (no site needed).
# Python: $UNIT_PY, else the bench named by $UNIT_BENCH, else the lexically last bench env (deterministic).
# Limit: no site means frappe.flags/frappe.local are unbound, so tests that reach _commit_unless_testing
# error with "object is not bound". Run those through remote_run_tests.sh on a site instead.
PY=${UNIT_PY:-}
if [ -z "$PY" ] && [ -n "${UNIT_BENCH:-}" ]; then PY="$HOME/rts/frappe/benches/$UNIT_BENCH/env/bin/python"; fi
if [ -z "$PY" ]; then PY=$(ls -d "$HOME"/rts/frappe/benches/*/env/bin/python 2>/dev/null | sort | tail -1); fi
echo "py=$PY"
cd "$1" || exit 2
rc=0
MODS=("${@:2}")
[ ${#MODS[@]} -eq 0 ] && MODS=(huf.ai.tests.test_gateway_reliability huf.ai.tests.test_telegram_management)
for m in "${MODS[@]}"; do
 echo "=== $m"; PYTHONPATH="$PWD" "$PY" -W ignore -m unittest "$m" 2>&1 | tail -45; [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
done
exit $rc
