#!/usr/bin/env bash
#
# run_knowledge_tests.sh - run every knowledge test module and say plainly how many tests each ran.
#
# Why: a module that collects 0 tests looks like a pass in a combined run (the verifier once counted 7
# such modules as green). Here every module runs on its own, prints "Ran N" and FAILS when N is 0.
#
# Modes (picked per module):
#   pytest-style (top-level `def test_` or a plain `class TestX:` with no unittest base)  -> python -m pytest, site bound through HUF_TEST_SITE
#   everything else (unittest / IntegrationTestCase) -> bench --site <site> run-tests --module <dotted>
#     ... but only when the bench's apps/huf IS this checkout. `bench run-tests` imports huf from apps/huf, so
#     from a lane worktree it would silently test another checkout (and miss new files). In that case these
#     modules run through pytest with the site bound (same tests, same site, this checkout's code); the mode
#     column says "pytest-site" and the header line says why.
#
# Usage: scripts/run_knowledge_tests.sh [module_file ...]       (default: every test_*.py)
# Env:   BENCH_DIR (default ~/frappe/benches/ragllm)  SITE (default ragllm.localhost)
#        HEAVY_LOCK (default /tmp/huf-heavy.lock; set to "" to run without the shared lock)
# Exit:  0 only if every module ran >= 1 test and none failed.
set -u
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BENCH_DIR="${BENCH_DIR:-$HOME/frappe/benches/ragllm}"
SITE="${SITE:-ragllm.localhost}"
HEAVY_LOCK="${HEAVY_LOCK-/tmp/huf-heavy.lock}"
TESTS="$REPO/huf/ai/knowledge/tests"
export PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}" HUF_TEST_SITE="$SITE"
mkdir -p "$BENCH_DIR/logs"
BENCH_HUF="$(readlink -f "$BENCH_DIR/apps/huf" 2>/dev/null)"
if [ "$BENCH_HUF" = "$REPO" ]; then UNIT_MODE=bench; else
  UNIT_MODE=pytest-site
  echo "note: bench apps/huf is $BENCH_HUF, not $REPO: unittest modules run via pytest with the site bound"
fi

# Take the shared heavy-command lock once for the whole run (not per module), by re-running this script under it.
if [ -n "$HEAVY_LOCK" ] && [ -z "${KNOWLEDGE_TESTS_LOCKED:-}" ]; then
  KNOWLEDGE_TESTS_LOCKED=1 exec flock -w 1800 "$HEAVY_LOCK" "$0" "$@"
fi
locked() { "$@"; }

if [ $# -gt 0 ]; then files=("$@"); else files=("$TESTS"/test_*.py); fi
fail=0; total=0; bad=()
printf '%-42s %-8s %6s  %s\n' MODULE MODE RAN RESULT
for f in "${files[@]}"; do
  mod="$(basename "$f" .py)"; dotted="huf.ai.knowledge.tests.$mod"
  cd "$BENCH_DIR" || exit 2
  if [ "$UNIT_MODE" = pytest-site ] || grep -Eq '^(async )?def test_|^class Test[A-Za-z0-9_]*[[:space:]]*(\([[:space:]]*(object)?[[:space:]]*\))?:' "$TESTS/$mod.py"; then
    mode=pytest; [ "$UNIT_MODE" = pytest-site ] && mode=pytest-site
    out="$(locked "$BENCH_DIR/env/bin/python" -W ignore -m pytest -c "$REPO/pyproject.toml" --rootdir="$REPO" \
      "$TESTS/$mod.py" -q --no-header -p no:cacheprovider 2>&1)"; rc=$?
    ran="$(printf '%s\n' "$out" | grep -Eo '[0-9]+ (passed|failed|error)' | awk '{s+=$1} END{print s+0}')"
    skipped="$(printf '%s\n' "$out" | grep -Eo '[0-9]+ skipped' | awk '{s+=$1} END{print s+0}')"
    ran=$((ran))
  else
    mode=bench
    out="$(locked bench --site "$SITE" run-tests --module "$dotted" 2>&1)"; rc=$?
    ran="$(printf '%s\n' "$out" | grep -Eo '^Ran [0-9]+ test' | grep -Eo '[0-9]+' | tail -1)"; ran="${ran:-0}"
  fi
  if [ "$rc" -ne 0 ]; then res=FAIL; elif [ "$ran" -eq 0 ]; then res="FAIL (ran 0 tests)"; else res=ok; fi
  [ "$res" = ok ] || { fail=1; bad+=("$mod"); printf '%s\n' "$out" | tail -25 > "/tmp/knowledge_tests_${mod}.log"; }
  total=$((total + ran))
  printf '%-42s %-8s %6s  %s\n' "$mod" "$mode" "Ran $ran" "$res"
done
echo "TOTAL tests run: $total; failing modules: ${#bad[@]} ${bad[*]:-}"
[ ${#bad[@]} -gt 0 ] && echo "tail of each failing module: /tmp/knowledge_tests_<module>.log"
exit "$fail"
