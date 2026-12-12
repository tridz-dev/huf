#!/usr/bin/env bash
# CI backend lane on the rts server: ONE fresh bench + fresh site, then either the given shards or a module list.
# usage: lane.sh <bench> <worktree-name> <run> [shards...]
#   RERUN_FILE=<path>  run only the modules listed in that file (one per line) instead of shards; results in
#                      rerun.log / rerun-failing.txt. Used for baseline and fresh-site classification.
#   REUSE_BENCH=1      do not create bench/site, reuse the existing ones (FRESH_SITE=1 recreates only the site)
#   KEEP_BENCH=1       skip teardown at exit (debugging)
# Environment mirrors .github/workflows/server-tests.yml: CI=true, Frappe v16, only redis (no web, socketio,
# worker or scheduler: background workers writing to the site cause 1020 "Record has changed" errors),
# MariaDB 11.8, frappe_whatsapp pinned commit, pytest installed, allow_tests=true, one `run-tests --module` per module
# with a 900 s timeout, a fresh site per shard. Teardown (redis daemons, site DBs, bench dir) always runs at exit, also on failure.
set -u
B=$1; WTN=$2; RUN=$3; shift 3
SHARDS=${*:-0 1 2 3 4 5 6 7 8 9}
SITE=$B.localhost; WT=$HOME/rts/wt/$RUN/$WTN; R=$HOME/rts/runs/$RUN/results/$B; mkdir -p $R
BDIR=$HOME/rts/frappe/benches/$B
export PATH=$HOME/rts/bin:$PATH CI=true; F=$HOME/rts/bin/fbench; exec </dev/null
WA_REF=08bc1f6af2e36022d7a5f77641c8ba2ef8c16aaa
MODULE_TIMEOUT=${MODULE_TIMEOUT:-900}

ports() { grep -hE '^port' $BDIR/config/redis_*.conf 2>/dev/null | awk '{print $2}'; }
up() { (exec 3<>/dev/tcp/127.0.0.1/$1) 2>/dev/null; }
# redis runs daemonized (setsid), outside any tmux server, so another rts job ending cannot take it down;
# it is still checked before every module.
start_redis() {
	(cd $BDIR && for c in config/redis_*.conf; do redis-server $c --daemonize yes >/dev/null; done)
	sleep 2
}
# CI shards each get a fresh redis service. Nothing consumes the RQ queue here (no workers), so enqueued jobs pile up
# and huf's "Too many queued background jobs (500+)" guard starts failing runs in later shards of a lane.
flush_redis() { local p; for p in $(ports); do redis-cli -p $p flushall >/dev/null 2>&1; done; }
stop_bench_procs() { $F stop $B >/dev/null 2>&1; tmux kill-session -t fb-$B 2>/dev/null; true; }
ensure_services() {
	local bad=0 p
	for p in $(ports); do up $p || bad=1; done
	if [ $bad = 1 ]; then
		echo "$(date +%T) redis down on $B, restarting" >> $R/service-restarts.log
		start_redis
	fi
}
teardown() {
	[ -n "${KEEP_BENCH:-}" ] && { echo "KEEP_BENCH set: $B left in place"; return; }
	local p pl; pl=$(ports)
	stop_bench_procs
	for p in $pl; do redis-cli -p $p shutdown nosave >/dev/null 2>&1; done
	[ -d $BDIR ] && $F rm $B --yes >/dev/null 2>&1
	for p in $pl; do up $p && echo "WARN redis still up on $p after teardown" | tee -a $R/lane-error; done
	echo "TEARDOWN $B done"
}
trap teardown EXIT
trap 'exit 143' TERM INT

run_mod() {  # <module> <log> <failing-file>; one module at a time per site
	ensure_services
	bench --site $SITE execute frappe.db.sql --args '["update `tabAgent Run` set status=\"Failed\" where status in (\"Queued\",\"Started\")"]' >/dev/null 2>&1
	echo "=== $1 ===" >> $2
	local rc=0 t=$SECONDS
	timeout $MODULE_TIMEOUT bench --site $SITE run-tests --app huf --module "$1" >> $2 2>&1 </dev/null || rc=$?
	echo -e "$1\t$rc\t$((SECONDS-t))" >> $R/modules.tsv
	if [ $rc -ne 0 ]; then echo "$1 $rc" >> $3; echo "FAIL($rc) $1"; fi
}

die() { echo "$1" | tee -a $R/lane-error; echo LANEDONE; exit 1; }

site_setup() {  # site + frappe_whatsapp + config, exactly the CI "New site" step
	cd $BDIR || exit 1
	rm -rf sites/$SITE
	$F new-site $B $SITE --apps huf || die NEWSITE_FAIL
	stop_bench_procs; start_redis
	bench --site $SITE install-app frappe_whatsapp 2>&1 | tail -3
	bench --site $SITE migrate > $R/migrate.log 2>&1; echo "MIGRATE_RC=$?"
	bench --site $SITE set-config allow_tests true
	bench --site $SITE set-config -p throttle_user_limit 100000
	# fbench adds dev-bench settings a CI site does not have. host_name (http://<site>:<port>) makes
	# telegram_public_url.public_base_url() ignore the tests' patched frappe.utils.get_url, so the https-only Mini App
	# captcha path queues instead of deferring; developer_mode changes doctype/cache behaviour.
	local sc=sites/$SITE/site_config.json
	jq 'del(.host_name) | .developer_mode = 0' $sc > $sc.n && mv $sc.n $sc
	bench --site $SITE list-apps
}

if [ -z "${REUSE_BENCH:-}" ]; then
	cd $HOME/rts/frappe/benches 2>/dev/null || true
	$F ls | grep -qw $B && $F rm $B --yes >/dev/null 2>&1
	$F new $B --version 16 || die NEWBENCH_FAIL
	$F link-app $B $WT --no-build || die LINK_FAIL
	cd $BDIR || exit 1
	# frappe_whatsapp at the pinned CI commit, cloned once into a shared cache
	WAC=$HOME/rts/cache/frappe_whatsapp
	if [ ! -d $WAC/.git ]; then
		git clone -q https://github.com/shridarpatil/frappe_whatsapp.git $WAC.tmp.$B && mv $WAC.tmp.$B $WAC || { rm -rf $WAC.tmp.$B; [ -d $WAC/.git ] || die WA_CLONE_FAIL; }
	fi
	git -C $WAC cat-file -e $WA_REF 2>/dev/null || git -C $WAC fetch -q origin
	git clone -q $WAC apps/frappe_whatsapp && git -C apps/frappe_whatsapp checkout -q $WA_REF || die WA_CHECKOUT_FAIL
	uv pip install -q --python env/bin/python -e apps/frappe_whatsapp pytest || die WA_PIP_FAIL
	grep -qx frappe_whatsapp sites/apps.txt || echo frappe_whatsapp >> sites/apps.txt
	site_setup
elif [ -n "${FRESH_SITE:-}" ]; then
	stop_bench_procs; start_redis; site_setup
else
	cd $BDIR || exit 1; stop_bench_procs; start_redis
fi
cd $BDIR || exit 1

if [ -n "${RERUN_FILE:-}" ]; then
	: > $R/rerun.log; : > $R/rerun-failing.txt
	while read -r mod; do [ -n "$mod" ] && run_mod "$mod" $R/rerun.log $R/rerun-failing.txt; done < "$RERUN_FILE"
	echo "RERUN DONE modules=$(grep -c . "$RERUN_FILE") failing=$(wc -l < $R/rerun-failing.txt)"
	echo LANEDONE; exit 0
fi

FIRST=1
for S in $SHARDS; do
	# CI gives every shard its own fresh site; a lane runs several shards, so recreate the site between them
	# (otherwise rows left by one shard's modules break order-dependent tests of the next).
	[ -n "$FIRST" ] || { stop_bench_procs; start_redis; flush_redis; site_setup > $R/site-setup-shard-$S.log 2>&1 || die "SITE_SETUP_FAIL shard $S"; }
	FIRST=; flush_redis
	python3 $WT/.github/scripts/shard_backend_tests.py $S 10 $WT > $R/shard-$S-modules.txt
	: > $R/shard-$S.log; : > $R/shard-$S-failing.txt
	while read -r mod; do run_mod "$mod" $R/shard-$S.log $R/shard-$S-failing.txt; done < $R/shard-$S-modules.txt
	echo "SHARD $S DONE modules=$(wc -l < $R/shard-$S-modules.txt) failing=$(wc -l < $R/shard-$S-failing.txt)"
done
echo LANEDONE
