#!/bin/bash
# Runs ON the remote as an rts job. Usage: r8_frontend.sh OUTDIR
OUT=$1; mkdir -p "$OUT"; cd "$(dirname "$0")/../../frontend" || exit 2
export CI=1
node node_modules/vitest/vitest.mjs run --config vitest.config.ts > "$OUT/vitest.log" 2>&1; echo "RESULT vitest exit=$?" | tee -a "$OUT/summary.txt"
node node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json > "$OUT/tsc.log" 2>&1; echo "RESULT tsc exit=$?" | tee -a "$OUT/summary.txt"
yarn build > "$OUT/build.log" 2>&1; echo "RESULT build exit=$?" | tee -a "$OUT/summary.txt"
