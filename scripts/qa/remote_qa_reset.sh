#!/bin/bash
# Runs ON the remote: delete QA test-data leftovers on bench $1 (site $1.localhost). See seed_qa_agents.reset.
set -euo pipefail
BENCH=${1:?bench}; HERE=$(cd "$(dirname "$0")" && pwd)
export PATH=$HOME/rts/bin:$PATH
cd "$HOME/rts/frappe/benches/$BENCH"
PYTHONPATH="$HERE" bench --site "$BENCH.localhost" execute seed_qa_agents.reset
