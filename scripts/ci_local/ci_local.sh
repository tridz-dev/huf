#!/usr/bin/env bash
# shellcheck disable=SC2206
# Reproduce the GitHub CI gate for one commit on the rts remote test server, in ONE command. Never pushes to GitHub.
#   ci_local.sh [--dry-run] <sha|ref> [lanes=3]
# Does: sync the commit (throwaway local branch -> rts bare repo on the server, not GitHub) -> NB fresh benches/sites
# (CI-like: only redis) running the 10 backend shards of .github/scripts/shard_backend_tests.py + the static job
# (repo layout, guard tests in a pytest venv, standards, npm ci, tsc, vitest, build) in parallel -> fetch evidence ->
# classify every failing module (baseline bench of BASELINE_REF vs second fresh site of the same sha) -> print one
# summary table -> tear everything down (benches, redis daemons, containers, remote run dir) even on failure.
# Exit 0 = clean pass relative to baseline: no static failure, all 10 shards reported, and every failing module is
# either in KNOWN_FAILURES, proven to fail on the baseline too (PRE-EXISTING), or passes on a fresh site (FLAKY).
# Exit 1 = REAL failure(s) or infrastructure problem. Exit 2 = usage / missing tool / unknown commit. Exit 4 = server unreachable.
# Env: BASELINE_REF (default: merge-base of <sha> and BASE_BRANCH_REF, or <sha>^ when they coincide), BASE_BRANCH_REF
#      (default github/pre-develop), RTS_SERVER (server key in the rts servers file, default: the first one), CLASSIFY=0 (skip classification, every
#      unknown failure is then fatal), KEEP_RUN=1 (keep remote run dir + benches), STRICT_FLAKY=1 (flaky is fatal),
#      HUF_REPO (default: the repo containing this script), EVIDENCE_ROOT (default ~/.local/state/huf-ci-local),
#      NO_STATIC=1. --dry-run (or DRY_RUN=1): parse arguments, resolve commits, print the plan, touch nothing remote.
# KNOWN_FAILURES (next to this script): one module per line, "module  # why / proof"; known modules are not classified.
set -uo pipefail
DRY_RUN=${DRY_RUN:-}
ARGS=()
for a in "$@"; do case "$a" in
	--dry-run) DRY_RUN=1;;
	-h|--help) sed -n 3,4p "$0"; exit 0;;
	-*) echo "unknown option $a"; exit 2;;
	*) ARGS+=("$a");;
esac; done
[ ${#ARGS[@]} -ge 1 ] && [ ${#ARGS[@]} -le 2 ] || { sed -n 3,4p "$0"; exit 2; }
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=${HUF_REPO:-$(git -C "$HERE" rev-parse --show-toplevel)}
NB=${ARGS[1]:-3}
case "$NB" in ''|*[!0-9]*|0) echo "lanes must be a positive integer"; exit 2;; esac
[ "$NB" -le 10 ] || { echo "lanes must be 1..10 (there are 10 shards)"; exit 2; }
SHA=$(git -C "$REPO" rev-parse --verify "${ARGS[0]}^{commit}") || { echo "unknown commit ${ARGS[0]} (git fetch github first?)"; exit 2; }
if [ -z "${BASELINE_REF:-}" ]; then
	BASELINE_REF=$(git -C "$REPO" merge-base "$SHA" "${BASE_BRANCH_REF:-github/pre-develop}" 2>/dev/null || true)
	{ [ -z "$BASELINE_REF" ] || [ "$BASELINE_REF" = "$SHA" ]; } && BASELINE_REF="$SHA^"
fi
BASE=$(git -C "$REPO" rev-parse --verify "$BASELINE_REF^{commit}") || { echo "unknown BASELINE_REF"; exit 2; }
SHORT=${SHA:0:9}; BSHORT=${BASE:0:9}
RUN=$(date +%Y%m%d)-ci-$SHORT-$(date +%H%M)
REF=rts-ci-$SHORT; BREF=rts-ci-base-$BSHORT
if [ -n "$DRY_RUN" ]; then
	echo "DRY RUN (nothing is synced, started or written)"
	echo "  repo=$REPO sha=$SHA baseline=$BASE lanes=$NB run=$RUN"
	for i in $(seq 0 $((NB-1))); do echo "  lane-$i: bench ci$SHORT$i shards $(seq $i $NB 9 | tr '\n' ' ')"; done
	[ -n "${NO_STATIC:-}" ] && echo "  static: skipped" || echo "  static: repo-layout, guard-tests, standards-run, npm-ci, typecheck, vitest, build"
	echo "  classify unknown failures: $([ "${CLASSIFY:-1}" = 0 ] && echo off || echo on)"
	exit 0
fi
for t in rts jq ssh scp git; do command -v $t >/dev/null || { echo "missing required tool: $t"; exit 2; }; done
ALIAS=$(jq -r ".servers[\"${RTS_SERVER:-$(jq -r '.servers|keys[0]' ~/.config/rts/servers.yaml 2>/dev/null)}\"].ssh_alias" ~/.config/rts/servers.yaml 2>/dev/null) && [ -n "$ALIAS" ] && [ "$ALIAS" != null ] || { echo "no ssh_alias for RTS_SERVER in ~/.config/rts/servers.yaml"; exit 2; }
EV=${EVIDENCE_ROOT:-${XDG_STATE_HOME:-$HOME/.local/state}/huf-ci-local}/$RUN; mkdir -p "$EV"
RHOME=$(ssh -o BatchMode=yes "$ALIAS" 'echo $HOME' 2>/dev/null) && [ -n "$RHOME" ] || { echo "cannot reach $ALIAS"; exit 4; }
T0=$SECONDS; BENCHES=()
log() { echo "[$(date +%T) +$((SECONDS-T0))s] $*" | tee -a "$EV/ci_local.log" >&2; }
rssh() { ssh -o BatchMode=yes "$ALIAS" "$@" 2> >(grep -v -e distutils -e '^$' >&2 || true); }
rts_q() { rts "$@" 2> >(grep -v -e distutils -e _distutils_hack -e 'Traceback' -e 'site.py' -e 'File "' -e 'Remainder of file' -e 'addpackage' -e '^$' >&2 || true); }

teardown() {
	local rc=$?
	trap - EXIT
	log "teardown: benches, redis daemons, containers, run dir"
	git -C "$REPO" branch -D "$REF" "$BREF" >/dev/null 2>&1
	if [ -z "${KEEP_RUN:-}" ]; then
		for b in "${BENCHES[@]:-}"; do [ -n "$b" ] || continue
			rssh "pkill -TERM -f 'rts/runs/$RUN/jobs' 2>/dev/null; B=\$HOME/rts/frappe/benches/$b
			 for p in \$(grep -hE '^port' \$B/config/redis_*.conf 2>/dev/null | awk '{print \$2}'); do redis-cli -p \$p shutdown nosave >/dev/null 2>&1; done
			 [ -d \$B ] && \$HOME/rts/bin/fbench rm $b --yes >/dev/null 2>&1; tmux kill-session -t fb-$b 2>/dev/null; true"
		done
		rssh "docker ps -aq --filter name=rts-$RUN | xargs -r docker rm -f >/dev/null 2>&1; rm -rf \$HOME/rts/cache/static-venv-$RUN; true"
		if [ -s "$EV/.fetched" ]; then rts_q destroy "$RUN" --yes >/dev/null 2>&1; else log "evidence not fetched: remote run dir kept for inspection"; fi
	fi
	log "teardown done; leftovers on server:"
	rssh 'echo "benches left: $(ls $HOME/rts/frappe/benches 2>/dev/null | grep -c .)"; n=0; for p in $(pgrep redis-server); do readlink /proc/$p/cwd | grep -q "benches/ci" && n=$((n+1)); done; echo "ci redis daemons left: $n"; echo "rts containers left: $(docker ps -aq --filter name=rts- | wc -l)"' | sed 's/^/    /' >&2
	exit $rc
}
trap teardown EXIT
trap 'exit 130' INT TERM

# ---- 1. sync
log "run $RUN sha $SHORT baseline $BSHORT lanes $NB"
git -C "$REPO" branch -f "$REF" "$SHA"                          # throwaway local ref, never pushed to GitHub
rts_q sync "$RUN" --repo "$REPO" --branch "$REF" >"$EV/sync.json" || { log "sync failed"; exit 1; }
scp -q "$HERE/lane.sh" "$HERE/static.sh" "$ALIAS:rts/runs/$RUN/" || { log "scp failed"; exit 1; }

# ---- 2. launch lanes + static
JOBS=()
for i in $(seq 0 $((NB-1))); do
	shards=$(seq $i $NB 9 | tr '\n' ' '); b=ci$SHORT$i; BENCHES+=("$b"); JOBS+=("lane-$i")
	rts_q run "$RUN" --id "lane-$i" --mem 6G --cpus 2 --timeout 300m -- bash "$RHOME/rts/runs/$RUN/lane.sh" "$b" "$REF" "$RUN" $shards >/dev/null
done
if [ -z "${NO_STATIC:-}" ]; then
	rts_q run "$RUN" --id static --mem 4G --cpus 2 --timeout 90m -- bash "$RHOME/rts/runs/$RUN/static.sh" "$RUN" "$REF" >/dev/null; JOBS+=(static)
fi

wait_jobs() {  # wait_jobs <job...>; polls the exit files on the server
	local last=0 pending j
	while :; do
		pending=""
		for j in "$@"; do rssh "[ -f \$HOME/rts/runs/$RUN/jobs/$j/exit ]" || pending="$pending $j"; done
		[ -z "$pending" ] && return 0
		if [ $((SECONDS-last)) -ge 300 ]; then last=$SECONDS
			log "waiting for:$pending | $(rssh "cd \$HOME/rts/runs/$RUN/results 2>/dev/null && cat */shard-*-failing.txt 2>/dev/null | wc -l; ls */shard-*-modules.txt 2>/dev/null | wc -l" | tr '\n' ' ') (failing-so-far, shards-started)"
		fi
		sleep 30
	done
}
wait_jobs "${JOBS[@]}"; log "all jobs finished"

fetch() { rts_q fetch "$RUN" --to "$EV" >"$EV/fetch.log" 2>&1; local rc=$?; grep -q '^fetched' "$EV/fetch.log" && echo ok > "$EV/.fetched"; return $rc; }
fetch || log "WARNING fetch/leakscan returned nonzero (see $EV/fetch.log)"

# ---- 3. collect
declare -A FAILRC KNOWN VERDICT
FAILING=(); PROBLEMS=()
while read -r m rest; do case "$m" in ''|\#*) ;; *) KNOWN[$m]=1;; esac; done < "$HERE/KNOWN_FAILURES" 2>/dev/null
shopt -s nullglob
for s in $(seq 0 9); do
	f=("$EV"/results/ci"$SHORT"*/shard-$s-failing.txt)
	if [ ${#f[@]} -ne 1 ]; then PROBLEMS+=("shard $s produced no result"); continue; fi
	while read -r m rc; do [ -n "$m" ] && { FAILING+=("$m"); FAILRC[$m]=$rc; }; done < "${f[0]}"
done
for e in "$EV"/results/*/lane-error; do PROBLEMS+=("$(basename "$(dirname "$e")"): $(tr '\n' ' ' < "$e")"); done

# ---- 4. classify unknown failures
UNKNOWN=(); for m in "${FAILING[@]:-}"; do [ -n "$m" ] || continue; if [ -n "${KNOWN[$m]:-}" ]; then VERDICT[$m]=KNOWN; else UNKNOWN+=("$m"); fi; done
declare -A BASEF FRESHF BASENA
if [ ${#UNKNOWN[@]} -gt 0 ] && [ "${CLASSIFY:-1}" != 0 ]; then
	log "classifying ${#UNKNOWN[@]} unknown failing modules: baseline bench ($BSHORT) + second fresh site ($SHORT)"
	printf '%s\n' "${UNKNOWN[@]}" > "$EV/unknown-failing.txt"
	rts_q sync "$RUN" --repo "$REPO" --branch "$BREF" >/dev/null 2>&1 || { git -C "$REPO" branch -f "$BREF" "$BASE" && rts_q sync "$RUN" --repo "$REPO" --branch "$BREF" >/dev/null; }
	scp -q "$EV/unknown-failing.txt" "$ALIAS:rts/runs/$RUN/rerun-modules.txt"
	bb=cibase$SHORT; bf=cifresh$SHORT; BENCHES+=("$bb" "$bf")
	rts_q run "$RUN" --id rerun-base --mem 6G --cpus 2 --timeout 240m -- RERUN_FILE=$RHOME/rts/runs/$RUN/rerun-modules.txt bash "$RHOME/rts/runs/$RUN/lane.sh" "$bb" "$BREF" "$RUN" >/dev/null
	rts_q run "$RUN" --id rerun-fresh --mem 6G --cpus 2 --timeout 240m -- RERUN_FILE=$RHOME/rts/runs/$RUN/rerun-modules.txt bash "$RHOME/rts/runs/$RUN/lane.sh" "$bf" "$REF" "$RUN" >/dev/null
	wait_jobs rerun-base rerun-fresh; fetch || true
	for m in "${UNKNOWN[@]}"; do
		grep -qE "^$m " "$EV/results/$bb/rerun-failing.txt" 2>/dev/null && BASEF[$m]=1
		grep -qE "^$m " "$EV/results/$bf/rerun-failing.txt" 2>/dev/null && FRESHF[$m]=1
		# module file absent at baseline (added by the stack): cannot be pre-existing
		p=huf/${m#huf.}; p=${p//.//}.py
		git -C "$REPO" cat-file -e "$BASE:$p" 2>/dev/null || { BASENA[$m]=1; unset 'BASEF[$m]'; }
		if [ -n "${BASENA[$m]:-}" ]; then   [ -n "${FRESHF[$m]:-}" ] && VERDICT[$m]=REAL-NEW-MODULE || VERDICT[$m]=FLAKY
		elif [ -n "${BASEF[$m]:-}" ]; then   [ -n "${FRESHF[$m]:-}" ] && VERDICT[$m]=PRE-EXISTING || VERDICT[$m]=FLAKY
		else                                 [ -n "${FRESHF[$m]:-}" ] && VERDICT[$m]=REAL || VERDICT[$m]=FLAKY; fi
	done
else
	for m in "${UNKNOWN[@]:-}"; do [ -n "$m" ] && VERDICT[$m]=UNCLASSIFIED; done
fi

# ---- 5. summary + exit code
OUTF="$EV/SUMMARY.txt"
{
echo "CI local gate  sha=$SHA  baseline=$BASE  run=$RUN  wall=$((SECONDS-T0))s"
echo
printf '%-34s %-6s %s\n' STATIC RESULT SECS
if [ -n "${NO_STATIC:-}" ]; then echo "(skipped)"; else
	[ -f "$EV/results/static/steps.tsv" ] || { echo "static: no results"; PROBLEMS+=("static produced no results"); }
	while IFS=$'\t' read -r n rc t; do printf '%-34s %-6s %s\n' "$n" "$([ "$rc" = 0 ] && echo PASS || echo "FAIL($rc)")" "$t"; [ "$rc" = 0 ] || PROBLEMS+=("static step $n rc=$rc"); done < "$EV/results/static/steps.tsv" 2>/dev/null
fi
echo
printf '%-8s %-8s %-8s %s\n' SHARD MODULES FAILING MODULE-SECONDS
for s in $(seq 0 9); do
	f=("$EV"/results/ci"$SHORT"*/shard-$s-modules.txt); [ ${#f[@]} -eq 1 ] || { printf '%-8s %s\n' $s MISSING; continue; }
	d=$(dirname "${f[0]}"); tot=$(awk -F'\t' -v s="$s" 'NR==FNR{m[$1]=1;next} ($1 in m){t+=$3} END{print t+0}' "${f[0]}" "$d/modules.tsv" 2>/dev/null)
	printf '%-8s %-8s %-8s %s\n' $s "$(wc -l < "${f[0]}")" "$(wc -l < "$d/shard-$s-failing.txt" 2>/dev/null || echo ?)" "$tot"
done
echo
if [ ${#FAILING[@]} -gt 0 ]; then
	printf '%-62s %-6s %-9s %-9s %s\n' FAILING-MODULE RC BASELINE FRESH-SITE VERDICT
	for m in "${FAILING[@]}"; do v=${VERDICT[$m]:-?}
		printf '%-62s %-6s %-9s %-9s %s\n' "$m" "${FAILRC[$m]}" "$([ -n "${BASENA[$m]:-}" ] && echo n/a || { [ -n "${BASEF[$m]:-}" ] && echo FAIL || { [ "$v" = KNOWN ] && echo - || echo pass; }; })" \
			"$([ "$v" = KNOWN ] && echo - || { [ -n "${FRESHF[$m]:-}" ] && echo FAIL || echo pass; })" "$v"
		case "$v" in REAL|REAL-NEW-MODULE|UNCLASSIFIED|\?) PROBLEMS+=("$m: $v");; FLAKY) [ -n "${STRICT_FLAKY:-}" ] && PROBLEMS+=("$m: FLAKY");; esac
	done
else echo "no failing modules"; fi
echo
echo "legend: KNOWN = listed in KNOWN_FAILURES; PRE-EXISTING = fails on baseline and on a fresh site (add to KNOWN_FAILURES);"
echo "        FLAKY = passed on rerun (warning only); REAL = passes on baseline, fails on fresh site of the same sha"
echo
if [ ${#PROBLEMS[@]} -gt 0 ]; then echo "RESULT: FAIL"; printf '  - %s\n' "${PROBLEMS[@]}"; else echo "RESULT: PASS (relative to baseline)"; fi
echo "evidence: $EV"
} | tee "$OUTF"
# recompute FAIL outside the subshell-free pipe (tee runs in a subshell for the group): derive from the file
grep -q '^RESULT: PASS' "$OUTF" && exit 0 || exit 1
