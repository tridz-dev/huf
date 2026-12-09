#!/bin/bash
# rts job: realtime sidecar + same-origin proxy for the round 8 live-call check
B=$HOME/rts/frappe/benches/rfinal; cd $B/sites || exit 2
FRAPPE_SITE=rfinal.localhost REALTIME_SIDECAR_PORT=8091 $B/env/bin/python -m huf.ai.voice.sidecar.app > $2/sidecar.log 2>&1 &
$B/env/bin/python $1/scripts/qa/r8_proxy.py 8362 8120 8091 rfinal.localhost 9120 > $2/proxy.log 2>&1 &
wait
