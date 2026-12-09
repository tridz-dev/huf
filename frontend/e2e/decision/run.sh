#!/usr/bin/env bash
# Decision Runtime E2E runner (live site, no mocks).
# usage: run.sh [s0|full]   env: HUF_E2E_BASE_URL HUF_E2E_USER HUF_E2E_PASS HUF_E2E_API_KEY
#                               HUF_E2E_MOCK_URL HUF_E2E_POLICY HUF_E2E_QA_DIR PW_CHANNEL
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
export HUF_E2E_PHASE="${1:-${HUF_E2E_PHASE:-full}}"
origin="$(printf '%s' "${HUF_E2E_BASE_URL:-http://127.0.0.1:8000/huf/}" | sed -E 's#^(https?://[^/]+).*#\1#')"
export HUF_E2E_SITE_URL="${HUF_E2E_SITE_URL:-$origin}"
export HUF_E2E_QA_DIR="${HUF_E2E_QA_DIR:-$root/../workspace/Research/decision-swarm/qa/run-$(date +%Y%m%d-%H%M%S)-$HUF_E2E_PHASE}"
mkdir -p "$HUF_E2E_QA_DIR"
cd "$here"
status=0
npx --prefix "$root" playwright test -c playwright.config.ts "${@:2}" || status=$?
python3 "$here/../../../huf/ai/decision/tests/e2e/test_rest_v1_live.py" 2>&1 | tee "$HUF_E2E_QA_DIR/rest-v1.txt" || status=$?
# secret hygiene: no key material in evidence
if [ -n "${HUF_E2E_API_KEY:-}" ] && grep -rIlF -- "$HUF_E2E_API_KEY" "$HUF_E2E_QA_DIR" >/dev/null 2>&1; then
  echo "FAIL: API key found in evidence" >&2; status=1
fi
echo "evidence: $HUF_E2E_QA_DIR"
exit $status
