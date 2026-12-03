#!/usr/bin/env bash
# Offline test of ci_local.sh argument parsing and the --dry-run path. No remote, no rts, no network.
# usage: scripts/ci_local/test_dry_run.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
CI=$HERE/ci_local.sh
fails=0
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fails=$((fails+1)); }
# expect <name> <expected-rc> <stdout-pattern or -> -- args...
expect() {
	local name=$1 want=$2 pat=$3 out rc; shift 4
	out=$("$CI" "$@" 2>&1); rc=$?
	[ "$rc" = "$want" ] || { bad "$name (rc=$rc want $want): $out"; return; }
	{ [ "$pat" = - ] || printf '%s' "$out" | grep -q -- "$pat"; } && ok "$name" || bad "$name (output lacks '$pat'): $out"
}
expect no-args            2 -          -
expect unknown-option     2 "unknown option" -- --bogus HEAD
expect too-many-args      2 -          -- HEAD 3 extra
expect unknown-commit     2 "unknown commit" -- --dry-run no-such-ref-xyz
expect bad-lanes-text     2 "positive integer" -- --dry-run HEAD abc
expect bad-lanes-zero     2 "positive integer" -- --dry-run HEAD 0
expect bad-lanes-too-many 2 "1..10" -- --dry-run HEAD 11
expect help               0 "ci_local.sh" -- --help
expect dry-run-default    0 "lane-2: bench" -- --dry-run HEAD
expect dry-run-lanes      0 "lane-0: bench .* shards 0 1 2 3 4 5 6 7 8 9" -- --dry-run HEAD 1
DRY_RUN=1 NO_STATIC=1 "$CI" HEAD 2 2>&1 | grep -q "static: skipped" && ok dry-run-env-no-static || bad dry-run-env-no-static
# dry run must not create the throwaway ref used by a real run
git -C "$HERE" branch --list 'rts-ci-*' | grep -q . && bad "dry-run left a ref" || ok dry-run-leaves-no-ref
for f in "$HERE"/*.sh; do bash -n "$f" && ok "bash -n $(basename "$f")" || bad "bash -n $f"; done
[ "$fails" = 0 ] && echo "all passed" || { echo "$fails failed"; exit 1; }
