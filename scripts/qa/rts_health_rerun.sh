#!/bin/bash
# Remote: run scripts/qa/health_modules.txt N times (default 3) on a fresh CI-like bench (lane.sh RERUN_FILE mode).
# usage: rts_health_rerun.sh RUN WORKTREE_NAME [N]
set -u
RUN=$1; WTN=$2; N=${3:-3}
HERE=$(cd "$(dirname "$0")" && pwd)
for i in $(seq "$N"); do cat "$HERE/health_modules.txt"; done > "$HOME/rts/rerun-$RUN.txt"
RERUN_FILE=$HOME/rts/rerun-$RUN.txt exec bash "$HERE/../ci_local/lane.sh" fg-b "$WTN" "$RUN"
