#!/bin/bash
# Runs ON the remote: unittest the gateway reliability + telegram management modules from checkout $1 with a bench python (no site needed).
PY=$(ls -d $HOME/rts/frappe/benches/*/env/bin/python 2>/dev/null | head -1)
echo "py=$PY"
cd "$1" || exit 2
for m in huf.ai.tests.test_gateway_reliability huf.ai.tests.test_telegram_management; do
 echo "=== $m"; PYTHONPATH=$PWD $PY -W ignore -m unittest $m 2>&1 | tail -45
done
