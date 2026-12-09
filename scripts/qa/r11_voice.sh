#!/bin/bash
B=$HOME/rts/frappe/benches/r11f; W=$HOME/rts/wt/20261209-final4; mkdir -p $W/out-voice
cd $B/apps/huf || exit 2
for f in test_sidecar_frames test_realtime_default_model test_public_session; do
  $B/env/bin/python -m pytest -q huf/ai/voice/$f.py > $W/out-voice/$f.log 2>&1; echo "RESULT $f exit=$? $(tail -1 $W/out-voice/$f.log)"
done
