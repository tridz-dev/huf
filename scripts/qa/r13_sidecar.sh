#!/bin/bash
# rts job: realtime sidecar + same-origin proxy for the round 13 live-call check. Usage: r13_sidecar.sh REPO_WT LOGDIR
B=$HOME/rts/frappe/benches/r13f; cd $B/sites || exit 2
FRAPPE_SITE=r13f.localhost REALTIME_SIDECAR_PORT=8099 $B/env/bin/python -m huf.ai.voice.sidecar.app > $2/sidecar.log 2>&1 &
$B/env/bin/python $1/scripts/qa/r8_proxy.py 28365 8410 8099 r13f.localhost 9410 > $2/proxy.log 2>&1 &
wait
