#!/usr/bin/env bash
# Verified-run driver: Temporal dev server + stub HUF API + worker, then each claim in turn.
# usage: verify.sh <work-dir>      env: TEMPORAL_BIN (default temporal on PATH), PY (python with temporalio)
# Everything binds 127.0.0.1. Stops everything it started on exit.
set -u
W=${1:?work dir}; HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-python3}; TEMPORAL=${TEMPORAL_BIN:-temporal}
export TEMPORAL_ADDRESS=127.0.0.1:17233 HUF_BASE_URL=http://127.0.0.1:18110 HUF_SITE=stub.localhost HUF_API_KEY=stub-key
mkdir -p "$W"; cd "$HERE"
PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done; sleep 1; for p in "${PIDS[@]}"; do kill -9 "$p" 2>/dev/null; done; true; }
trap cleanup EXIT
log() { echo "[$(date +%T.%N | cut -c1-12)] $*"; }
stats() { curl -s "$HUF_BASE_URL/_stub/stats" | jq -c 'del(.runs)'; }
rss() { ps -o rss= -p "$1" | awk '{printf "%.0f MB", $1/1024}'; }
start_stub() { env "$@" $PY "$HERE/fake_huf_api.py" 18110 2>>"$W/stub.log" & STUB=$!; PIDS+=($STUB); sleep 1; }
start_worker() { $PY worker.py >>"$W/worker.log" 2>&1 & WORKER=$!; PIDS+=($WORKER); sleep 2; }
wfid() { $PY start.py begin stub-agent "$1" | awk '/workflow id/{print $3}'; }

log "versions: $($TEMPORAL --version | head -1); python $($PY -V 2>&1); temporalio $($PY -c 'import temporalio.service as s;import importlib.metadata as m;print(m.version("temporalio"))')"
$TEMPORAL server start-dev --ip 127.0.0.1 --port 17233 --http-port 17243 --ui-port 18233 --metrics-port 17253 --headless \
	--db-filename "$W/temporal.db" --log-level warn >"$W/temporal.log" 2>&1 & TSRV=$!; PIDS+=($TSRV)
for i in $(seq 40); do (exec 3<>/dev/tcp/127.0.0.1/17233) 2>/dev/null && break; sleep 0.5; done
log "temporal dev server up after ~$((i/2))s, rss $(rss $TSRV)"
start_stub STUB_X=1; start_worker
log "worker up, rss $(rss $WORKER)"

log "== A. no-approval run to completion"
t0=$SECONDS; $PY start.py stub-agent "hello noapproval"; log "A elapsed $((SECONDS-t0))s; stub $(stats)"

log "== B. approval via signal (approve), signal sent after approval.required appears"
WF=$(wfid "please act"); sleep 5; $PY start.py signal "$WF" approve; t0=$SECONDS
$PY start.py result "$WF"; log "B after-signal elapsed $((SECONDS-t0))s; stub $(stats)"
$PY start.py history "$WF"

log "== B2. early signal (before approval.required) is held and relayed later"
WF=$(wfid "please act early"); $PY start.py signal "$WF" approve; $PY start.py result "$WF"; log "B2 stub $(stats)"

log "== B3. deny"
WF=$(wfid "please act deny"); sleep 5; $PY start.py signal "$WF" deny; $PY start.py result "$WF"; log "B3 stub $(stats)"

log "== C. cancel a slow run"
WF=$(wfid "slow work"); sleep 3; t0=$SECONDS; $PY start.py cancel "$WF"; $PY start.py result "$WF"
log "C cancel->ended $((SECONDS-t0))s; stub $(stats)"; curl -s "$HUF_BASE_URL/_stub/stats" | jq -c '.runs|to_entries[]|select(.value.input=="slow work")|.value'
$PY start.py history "$WF"

log "== D. kill -9 the worker mid-run, signal while no worker is up, restart"
before=$(curl -s "$HUF_BASE_URL/_stub/stats" | jq .runs_created)
WF=$(wfid "please act crash"); sleep 1; kill -9 $WORKER; log "worker killed (run mid-poll)"
sleep 5; $PY start.py signal "$WF" approve; log "signal sent while no worker is running"; sleep 3
log "restarting worker"; t0=$SECONDS; start_worker
$PY start.py result "$WF"; log "D restart->done $((SECONDS-t0))s; stub $(stats)"
after=$(curl -s "$HUF_BASE_URL/_stub/stats" | jq .runs_created); log "D runs created for this workflow: $((after-before))"
$PY start.py history "$WF"

log "== E. lost reply on POST /responses (stub creates the run, answers 500)"
kill $STUB; sleep 1; start_stub STUB_FAIL_FIRST_RESPONSES=1
WF=$(wfid "hello noapproval"); $PY start.py result "$WF"; log "E stub $(stats)"

log "== F. history size of a 40 s run (polling every 2 s)"
kill $STUB; sleep 1; start_stub STUB_X=1
WF=$(wfid "slow long run"); $PY start.py result "$WF"; $PY start.py history "$WF"

log "footprint: temporal rss $(rss $TSRV), worker rss $(rss $WORKER), db $(du -k "$W/temporal.db" | cut -f1) KB"
log "done"
