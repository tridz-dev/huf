#!/usr/bin/env bash
# CI static job: repo layout, guard tests (pytest venv), standards, frontend npm ci / typecheck / vitest / build.
# usage: static.sh <run> <wtname>. Writes results/static/steps.tsv (name, rc, seconds) and <name>.log per step.
set -u
RUN=$1; WT=$HOME/rts/wt/$RUN/$2; OUT=$HOME/rts/runs/$RUN/results/static; mkdir -p $OUT
export PATH=$HOME/rts/bin:$PATH CI=true; exec </dev/null
: > $OUT/steps.tsv
step() { local n=$1 rc t; shift; t=$(date +%s); "$@" >$OUT/$n.log 2>&1; rc=$?
	echo -e "$n\t$rc\t$(( $(date +%s)-t ))" >> $OUT/steps.tsv; echo "STEP $n rc=$rc"; }
cd $WT || { echo -e "checkout\t1\t0" >> $OUT/steps.tsv; echo STATICDONE; exit 1; }
step repo-layout python3 scripts/check_repo_layout.py
V=$HOME/rts/cache/static-venv-$RUN   # outside results/ so the evidence stays small; removed below
uv venv -q $V && uv pip install -q --python $V/bin/python pytest
step guard-tests $V/bin/python -m pytest scripts/tests -q
step standards-run python3 scripts/run_standards.py
rm -rf $V
cd frontend || exit 1
step npm-ci npm ci
step typecheck npm run typecheck
step vitest npm run test
step build npm run build
echo STATICDONE
