#!/bin/bash
# Remote: run scripts/qa/health_modules.txt N times (default 3) on a fresh CI-like bench (lane.sh RERUN_FILE mode).
# usage: rts_health_rerun.sh RUN WORKTREE_NAME [N]
set -u
[ $# -ge 2 ] || { echo "usage: $0 RUN WORKTREE_NAME [N]" >&2; exit 2; }
RUN=$1; WTN=$2; N=${3:-3}
case $N in ''|*[!0-9]*) echo "N must be a positive integer" >&2; exit 2;; esac
HERE=$(cd "$(dirname "$0")" && pwd)
for i in $(seq "$N"); do cat "$HERE/health_modules.txt"; done > "$HOME/rts/rerun-$RUN.txt"
RERUN_FILE=$HOME/rts/rerun-$RUN.txt exec bash "$HERE/../ci_local/lane.sh" fg-b "$WTN" "$RUN"
