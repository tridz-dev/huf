#!/bin/bash
# Runs ON the remote: call scripts/qa module.func on bench $1: remote_py.sh BENCH module.func [BASE64_JSON_KWARGS]
# (kwargs travel base64-encoded because rts run re-parses the command line and eats quotes)
set -euo pipefail
BENCH=${1:?bench}; FN=${2:?module.func}; B64=${3:-}; HERE=$(cd "$(dirname "$0")" && pwd)
ARGS='{}'; [ -n "$B64" ] && ARGS=$(printf '%s' "$B64" | base64 -d)
export PATH=$HOME/rts/bin:$PATH
cd "$HOME/rts/frappe/benches/$BENCH/sites"
PYTHONPATH="$HERE" ../env/bin/python -W ignore "$HERE/qa_exec.py" "$BENCH.localhost" "$FN" "$ARGS"
