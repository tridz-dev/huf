#!/bin/bash
# One command: a QA Huf site on the remote test server with real LLM keys and the QA agents.
#
#   scripts/qa/rts_qa_site.sh SLUG [--providers Google,Anthropic,OpenAI] [--branch BRANCH] [--run RUN] [--bench NAME] [--without-whatsapp] [--reset]
#
# --bench    reuse/choose the bench name (default r-SLUG)
# SLUG        short id; bench is r-SLUG, site r-SLUG.localhost, rts run YYYYMMDD-qa-SLUG (override with --run)
# --branch    branch of THIS repo to test (default: the checked-out branch; commit first, rts syncs commits)
# --providers first one owns qa-prompt/qa-tables/qa-tools/qa-knowledge, others get -anthropic/-openai copies
# --without-whatsapp  skip frappe_whatsapp. Default is to install it (pinned CI ref) so the 'WhatsApp Account'
#                     DocType exists (needed by ~25 test modules); --with-whatsapp is accepted as a no-op
# --reset     only delete test-data leftovers (runs, conversations, approvals, ToDos, QA Items) on an existing site
# Keys come from `use-llm` (~/.config/secrets/huf-ai.env), shipped with `rts secrets push`; values are never printed.
# Tear down: rts reap  or  rts destroy RUN --yes
set -euo pipefail
SLUG=${1:?usage: rts_qa_site.sh SLUG [--providers ...] [--branch B] [--run RUN] [--bench NAME] [--without-whatsapp] [--reset]}; shift
PROVIDERS=Google; BRANCH=$(git rev-parse --abbrev-ref HEAD); RUN=$(date +%Y%m%d)-qa-$SLUG; RESET=0; BENCH=; WA=1
while [ $# -gt 0 ]; do case "$1" in
  --providers) PROVIDERS=$2; shift 2;; --branch) BRANCH=$2; shift 2;; --run) RUN=$2; shift 2;; --reset) RESET=1; shift;; --with-whatsapp) WA=1; shift;; --without-whatsapp) WA=0; shift;; --bench) BENCH=$2; shift 2;;
  *) echo "unknown arg $1" >&2; exit 2;; esac; done
REPO=$(cd "$(git rev-parse --git-common-dir)/.." && pwd)   # main checkout: rts names the remote repo after it
BENCH=${BENCH:-r-$SLUG}
WT=/home/ubuntu/rts/wt/$RUN/$(echo "$BRANCH" | tr / - | tr '[:upper:]' '[:lower:]')   # rts lowercases the synced dir name
ENVF=$HOME/.config/secrets/huf-ai.env
rts() { command rts "$@" 2> >(grep -v -E 'distutils|_distutils_hack|frozen|<string>|Remainder|Traceback|^\s*$' >&2); }

rts sync "$RUN" --repo "$REPO" --branch "$BRANCH" >/dev/null
echo "synced $BRANCH -> $WT"
if [ "$RESET" = 1 ]; then
  JOB=reset-$(date +%H%M%S)
  rts run "$RUN" --id "$JOB" --timeout 10m -- bash "$WT/scripts/qa/remote_qa_reset.sh" "$BENCH" >/dev/null
else
  [ "$(stat -c %a "$ENVF")" = 600 ] || { echo "chmod 600 $ENVF first" >&2; exit 2; }
  rts secrets push "$RUN" "$ENVF"
  JOB=up-$(date +%H%M%S)
  rts run "$RUN" --id "$JOB" --mem 6G --cpus 2 --timeout 40m --lock "bench:$BENCH" -- bash "$WT/scripts/qa/remote_qa_up.sh" "$RUN" "$BENCH" "$PROVIDERS" "$WA" >/dev/null
fi
echo "job $JOB started; waiting"
while :; do
  sleep 15; st=$(rts logs "$RUN" "$JOB" -n 1 2>/dev/null | head -1 || true)
  case "$st" in *state=done*|*state=failed*) break;; esac
done
rts logs "$RUN" "$JOB" -n 15
case "$st" in *"exit=0"*) echo "OK: run=$RUN bench=$BENCH site=$BENCH.localhost (details: ~/rts/runs/$RUN/qa-site.json on the remote)";; *) echo "FAILED: $st" >&2; exit 1;; esac
