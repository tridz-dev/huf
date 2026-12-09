#!/bin/bash
# Runs ON the remote as an rts job: every module in the touched areas, bound site r13f.
B=$HOME/rts/frappe/benches/r13f; W=$HOME/rts/wt/20261209-final6/r13-live6
export FBENCH_ROOT=$HOME/rts/frappe PATH=$HOME/rts/bin:$PATH
uv pip install -q --python $B/env/bin/python pytest >/dev/null 2>&1 || $B/env/bin/python -m pip install -q pytest
mkdir -p $W/logs
bash $W/scripts/qa/r8_py_tests.sh r13f $W/out-py "$@"
