#!/bin/bash
# Runs ON the remote: call scripts/qa module.func on bench $1: remote_py.sh BENCH module.func ['{"kw":1}']
set -euo pipefail
BENCH=${1:?bench}; FN=${2:?module.func}; ARGS=${3:-{\}}; HERE=$(cd "$(dirname "$0")" && pwd)
export PATH=$HOME/rts/bin:$PATH
cd "$HOME/rts/frappe/benches/$BENCH/sites"
PYTHONPATH="$HERE" ../env/bin/python -W ignore "$HERE/qa_exec.py" "$BENCH.localhost" "$FN" "$ARGS"
