#!/usr/bin/env bash
# Bring up a Huf bench on the remote test server (rts) that works for UI runs:
#   - links the synced huf worktree as the bench app BEFORE creating the site
#     (stock `rts bench up --apps huf` creates the site first and fails with
#     "No module named 'huf'")
#   - builds the frontend and relinks sites/assets
#   - serves /assets and /files from gunicorn (frappe only adds those statics
#     in `bench serve`, never in `frappe.app:application`; production uses nginx)
#   - verifies socket.io answers after start (fails otherwise) and prints an ssh tunnel
#     command for live events
#
# usage: rts_huf_bench.sh RUN BENCH BRANCH   (BRANCH must already be `rts sync`ed under RUN)
#        RTS_HUF_BENCH_PRINT=1 ... prints the remote script instead of running it
set -euo pipefail
RUN=${1:?run id}; BENCH=${2:?bench name}; BRANCH=${3:?branch (already rts synced under RUN)}
SITE=${RTS_SITE:-$BENCH.localhost}
RHOME=${RTS_REMOTE_HOME:-/home/ubuntu/rts}
SLUG=${BRANCH//\//-}
WT=${RTS_WT:-$RHOME/wt/$RUN/$SLUG}
# shell-quoted copies for embedding in the remote script
QBENCH=$(printf %q "$BENCH"); QSITE=$(printf %q "$SITE"); QWT=$(printf %q "$WT")

read -r -d '' REMOTE <<REMOTE_EOF || true
set -euo pipefail
export FBENCH_ROOT=$RHOME/frappe FBENCH_SECRETS=$RHOME/secrets/fbench FBENCH_EXTRA_PATH=$RHOME/bin
FB=$RHOME/tools/fbench/fbench
BD=\$FBENCH_ROOT/benches/$QBENCH
[ -d "\$BD" ] || \$FB new $QBENCH --version 16
\$FB link-app $QBENCH $QWT --no-build
AS="\$BD/apps/huf/huf/public/frontend/assets"
if [ ! -d "\$AS" ] || [ -n "\$(find $QWT/frontend -path '*/node_modules' -prune -o -type f -newer "\$AS" -print -quit)" ]; then
  (cd $QWT/frontend && yarn install --frozen-lockfile && yarn build)
fi
[ -d "\$BD/sites/"$QSITE ] || \$FB new-site $QBENCH $QSITE --apps huf
\$FB assets $QBENCH --no-build
cat > "\$BD/sites/rts_wsgi.py" <<'PY'
# gunicorn entrypoint that also serves /assets and /files (see rts_huf_bench.sh)
import frappe.app as _fa
application = _fa.application_with_statics()
PY
sed -i 's#frappe.app:application#rts_wsgi:application#' "\$BD/Procfile"
\$FB stop $QBENCH || true
\$FB start $QBENCH
echo "web/socketio ports:"; \$FB ports | grep -w $QBENCH || true
SP=\$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('socketio_port',''))" "\$BD/sites/common_site_config.json")
ok=
for _ in \$(seq 30); do
  [ -n "\$SP" ] && curl -s -o /dev/null "http://127.0.0.1:\$SP/socket.io/" && { ok=1; break; }
  sleep 2
done
[ -n "\$ok" ] || { echo "socket.io not answering on port '\$SP'" >&2; exit 1; }
echo "socket.io OK on \$SP"
REMOTE_EOF

if [ "${RTS_HUF_BENCH_PRINT:-}" = 1 ]; then printf '%s\n' "$REMOTE"; exit 0; fi
RSCRIPT=$RHOME/runs/$RUN/huf-up-$BENCH.sh
printf '%s\n' "$REMOTE" | ssh "${RTS_SSH_ALIAS:-supertester}" "cat > '$RSCRIPT'"
rts run "$RUN" --id "huf-up-$BENCH" --mem 6G --cpus 2 --timeout 40m --lock "bench:$BENCH" -- bash "$RSCRIPT"
echo "live events tunnel (run locally): ssh -N -L <local_web>:127.0.0.1:<web_port> -L <local_sio>:127.0.0.1:<socketio_port> ${RTS_SSH_ALIAS:-supertester}  # ports from 'web/socketio ports' above"
