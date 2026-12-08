#!/usr/bin/env bash
# Bring up a Huf bench on the remote test server (rts) that works for UI runs:
#   - links the synced huf worktree as the bench app BEFORE creating the site
#     (stock `rts bench up --apps huf` creates the site first and fails with
#     "No module named 'huf'")
#   - builds the frontend and relinks sites/assets
#   - serves /assets and /files from gunicorn (frappe only adds those statics
#     in `bench serve`, never in `frappe.app:application`; production uses nginx)
#   - keeps socket.io running and prints the tunnel command for live events
#
# usage: rts_huf_bench.sh RUN BENCH [BRANCH]   (BRANCH must already be `rts sync`ed under RUN)
#        RTS_HUF_BENCH_PRINT=1 ... prints the remote script instead of running it
set -euo pipefail
RUN=${1:?run id}; BENCH=${2:?bench name}; BRANCH=${3:-}
SITE=${RTS_SITE:-$BENCH.localhost}
RHOME=${RTS_REMOTE_HOME:-/home/ubuntu/rts}
SLUG=${BRANCH//\//-}
WT=${RTS_WT:-$RHOME/wt/$RUN/$SLUG}

read -r -d '' REMOTE <<REMOTE_EOF || true
set -euo pipefail
export FBENCH_ROOT=$RHOME/frappe FBENCH_SECRETS=$RHOME/secrets/fbench FBENCH_EXTRA_PATH=$RHOME/bin
FB=$RHOME/tools/fbench/fbench
BD=\$FBENCH_ROOT/benches/$BENCH
[ -d "\$BD" ] || \$FB new '$BENCH' --version 16
\$FB link-app '$BENCH' '$WT' --no-build
if [ ! -d "\$BD/apps/huf/huf/public/frontend/assets" ]; then
  (cd '$WT/frontend' && yarn install --frozen-lockfile && yarn build)
fi
[ -d "\$BD/sites/$SITE" ] || \$FB new-site '$BENCH' '$SITE' --apps huf
\$FB assets '$BENCH' --no-build
cat > "\$BD/sites/rts_wsgi.py" <<'PY'
# gunicorn entrypoint that also serves /assets and /files (see rts_huf_bench.sh)
import frappe.app as _fa
application = _fa.application_with_statics()
PY
sed -i 's#frappe.app:application#rts_wsgi:application#' "\$BD/Procfile"
\$FB stop '$BENCH' || true
\$FB start '$BENCH'
echo "web/socketio ports:"; \$FB ports | grep -w '$BENCH' || true
REMOTE_EOF

if [ "${RTS_HUF_BENCH_PRINT:-}" = 1 ]; then printf '%s\n' "$REMOTE"; exit 0; fi
RSCRIPT=$RHOME/runs/$RUN/huf-up-$BENCH.sh
printf '%s\n' "$REMOTE" | ssh "${RTS_SSH_ALIAS:-supertester}" "cat > '$RSCRIPT'"
rts run "$RUN" --id "huf-up-$BENCH" --mem 6G --cpus 2 --timeout 40m --lock "bench:$BENCH" -- bash "$RSCRIPT"
