#!/bin/bash
# Runs ON the remote test server (as an rts job). Builds a QA bench+site for this repo checkout and seeds it.
# Usage: remote_qa_up.sh RUN BENCH [PROVIDERS] [WITH_WHATSAPP=1|0]  (default 1; pass 0 to skip)
# Idempotent: re-running reuses the bench, site, and agents. Needs USE_LLM_SECRETS_DIR (rts sets it) for real keys.
set -euo pipefail
[ -z "${QA_TRACE:-}" ] || set -x
RUN=${1:?run}; BENCH=${2:?bench}; PROVIDERS=${3:-Google}
WITH_WA=${4:-1}
WA_REF=08bc1f6af2e36022d7a5f77641c8ba2ef8c16aaa   # same pin as .github/workflows/server-tests.yml
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
SITE=$BENCH.localhost
export FBENCH_ROOT=${FBENCH_ROOT:-$HOME/rts/frappe} FBENCH_SECRETS=${FBENCH_SECRETS:-$HOME/rts/secrets/fbench} FBENCH_EXTRA_PATH=$HOME/rts/bin
export PATH=$HOME/rts/bin:$PATH
FB=$HOME/rts/tools/fbench/fbench
BDIR=$FBENCH_ROOT/benches/$BENCH
OUT=$HOME/rts/runs/$RUN
mkdir -p "$OUT"

# 1. bench + empty site. new-site WITHOUT --apps: huf is not part of the master apps, so
#    `rts bench up --apps huf` / `fbench new-site --apps huf` fails until the app is linked in.
[ -d "$BDIR/sites" ] || "$FB" new "$BENCH" --version 16
[ -d "$BDIR/sites/$SITE" ] || "$FB" new-site "$BENCH" "$SITE"
# 2. link this checkout as apps/huf (editable install, assets symlink, frontend build), then install it
"$FB" link-app "$BENCH" "$REPO"
# the Huf SPA (huf/public/frontend, served at /huf) is a separate yarn build; link-app only runs `bench build`
if [ ! -d "$REPO/huf/public/frontend/assets" ]; then
  (cd "$REPO/frontend" && yarn install --frozen-lockfile && yarn build)
fi
# 2a. default on (rts_qa_site.sh --without-whatsapp opts out): frappe_whatsapp (provides the 'WhatsApp Account' DocType), same pinned commit as CI
if [ "$WITH_WA" = 1 ] && ! "$BDIR/env/bin/python" -c "import frappe_whatsapp" 2>/dev/null; then
  WAC=$HOME/rts/cache/frappe_whatsapp; mkdir -p "$HOME/rts/cache"
  [ -d "$WAC/.git" ] || git clone -q https://github.com/shridarpatil/frappe_whatsapp.git "$WAC"
  git -C "$WAC" cat-file -e "$WA_REF" 2>/dev/null || git -C "$WAC" fetch -q origin
  rm -rf "$BDIR/apps/frappe_whatsapp"   # partial clone from an earlier failed attempt
  git clone -q "$WAC" "$BDIR/apps/frappe_whatsapp" && git -C "$BDIR/apps/frappe_whatsapp" checkout -q "$WA_REF"
  uv pip install -q --python "$BDIR/env/bin/python" -e "$BDIR/apps/frappe_whatsapp"
  grep -qx frappe_whatsapp "$BDIR/sites/apps.txt" || echo frappe_whatsapp >> "$BDIR/sites/apps.txt"
fi
# 2b. start the bench BEFORE install-app/migrate: on a fresh bench redis is not running until started,
#     and install/migrate (cache, queue) fail without it. gunicorn serves /assets and /files (see static_wsgi.py).
cd "$BDIR"
cp "$HERE/static_wsgi.py" "$BDIR/sites/static_wsgi.py"
sed -i 's#frappe\.app:application#static_wsgi:application#' "$BDIR/Procfile"
st=$("$FB" status "$BENCH"); case "$st" in *" up "*) "$FB" stop "$BENCH";; esac   # restart so the Procfile change applies
"$FB" start "$BENCH"
sleep 20
apps=$(bench --site "$SITE" list-apps) || true
case " $(echo $apps | tr "\n" " ") " in *" huf "*|*"huf "*) ;; *) bench --site "$SITE" install-app huf;; esac
if [ "$WITH_WA" = 1 ]; then
  case " $(bench --site "$SITE" list-apps | tr '\n' ' ') " in *" frappe_whatsapp"*) ;; *) bench --site "$SITE" install-app frappe_whatsapp;; esac
fi
bench --site "$SITE" set-config allow_tests true
bench --site "$SITE" migrate
"$FB" stop "$BENCH"; "$FB" start "$BENCH"   # pick up the migrated schema/hooks
sleep 20
# 3b. migrate seeds ~270 ERPNext docs Knowledge Inputs that the site worker indexes for several minutes. While it does,
#     any test that writes Knowledge Input / tabSeries rows (external http backend, delete safety, channel and gateway
#     fixtures) fails with QueryDeadlockError 1020, so report the site ready only after the worker has drained them (max 20 min).
drained=0; query_failures=0
for _ in $(seq 1 120); do
  if pending=$(bench --site "$SITE" mariadb -N -e "select count(*) from \`tabKnowledge Input\` where status in ('Pending','Processing') and knowledge_source like 'erpnext-%'" 2>/dev/null | tail -1) && [[ "$pending" =~ ^[0-9]+$ ]]; then
    [ "$pending" = 0 ] && { drained=1; break; }
  else
    query_failures=$((query_failures + 1))   # a failed or empty answer is NOT "drained": warn and look again
    echo "WARNING: could not read the pending Knowledge Input count on $SITE (failure $query_failures); retrying" >&2
  fi
  sleep 10
done
if [ "$drained" != 1 ]; then
  echo "WARNING: $SITE not drained after 20 min (last pending count: ${pending:-unknown}, query failures: $query_failures); the site worker is still indexing the seeded ERPNext docs, so Knowledge Input/tabSeries tests may fail with QueryDeadlockError 1020" >&2
fi
PORT=$(echo "$("$FB" status "$BENCH")" | sed -n 's/.*web=127\.0\.0\.1:\([0-9]*\).*/\1/p' | head -1)
# 4. keys, agents, API token, known admin password
mkdir -p "$HOME/rts/secrets/$RUN"; chmod 700 "$HOME/rts/secrets/$RUN"
PW=$(openssl rand -base64 12 | tr -d '/+=' | cut -c1-14)
bench --site "$SITE" set-admin-password "$PW" >/dev/null
(cd "$BDIR/sites" && PYTHONPATH="$HERE" ../env/bin/python -W ignore "$HERE/qa_exec.py" "$SITE" seed_qa_agents.run "{\"providers\": \"$PROVIDERS\"}") | grep -E '^QA_SEED::' | cut -c1-1500
bench --site "$SITE" execute frappe.core.doctype.user.user.generate_keys --kwargs '{"user":"Administrator"}' >/dev/null
bench --site "$SITE" execute frappe.db.commit >/dev/null
python3 - "$BDIR" "$SITE" "$PORT" "$PW" "$OUT" "$RUN" <<'PY'
import json, subprocess, sys
bdir, site, port, pw, out, run = sys.argv[1:]
code = ("import frappe;frappe.init(site=%r,sites_path='.');frappe.connect();"
        "u=frappe.get_doc('User','Administrator');print('K::'+u.api_key+':'+u.get_password('api_secret'))") % site
r = subprocess.run([bdir + "/env/bin/python", "-c", code], cwd=bdir + "/sites", capture_output=True, text=True)
tok = [l for l in r.stdout.splitlines() if l.startswith("K::")][0][3:]
k, s = tok.split(":", 1)
import os
d = os.path.expanduser("~/rts/secrets/%s" % run)
with open(d + "/qa-api.env", "w") as f:
    f.write("KEY=%s\nSECRET=%s\n" % (k, s))
os.chmod(d + "/qa-api.env", 0o600)
info = {"bench": bdir.rsplit("/", 1)[1], "site": site, "web_port": int(port), "admin_user": "Administrator", "admin_password": pw,
        "api_env": d + "/qa-api.env", "host_header": site}
open(out + "/qa-site.json", "w").write(json.dumps(info, indent=1))
print("QA_SITE::" + json.dumps({x: info[x] for x in ("bench", "site", "web_port")}))
PY
echo "QA site ready: http://127.0.0.1:$PORT (Host: $SITE). Details: $OUT/qa-site.json"
