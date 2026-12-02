#!/usr/bin/env bash
# Regenerate huf_sdk/models.py from the committed OpenAPI snapshot.
# Usage: scripts/gen.sh [--check]   (--check fails if the committed file is stale)
set -euo pipefail
cd "$(dirname "$0")/.."
SNAPSHOT=../../huf/api/v1/tests/openapi_snapshot.json
OUT=huf_sdk/models.py
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
datamodel-codegen --input "$SNAPSHOT" --input-file-type openapi \
  --output-model-type pydantic_v2.BaseModel --target-python-version 3.10 \
  --use-standard-collections --use-union-operator --disable-timestamp \
  --output "$TMP"
if [ "${1:-}" = "--check" ]; then
  diff -u "$OUT" "$TMP" >/dev/null || { echo "huf_sdk/models.py is stale: run sdk/python/scripts/gen.sh" >&2; exit 1; }
else
  cp "$TMP" "$OUT"
fi
