"""Generate the golden JSON that ties library/reasons.py to the frontend reason mapper.

    python -m huf.ai.knowledge.testing.export_reasons_golden          # rewrite the file
    python -m huf.ai.knowledge.testing.export_reasons_golden --check  # exit 1 when it is stale

The frontend vitest suite (storageReason.test.ts) reads the file; test_reasons_golden.py fails when it
drifts from reasons.py, so there is no manual sync.
"""

import json
import os
import sys

from huf.ai.knowledge.library import external_errors as ee
from huf.ai.knowledge.library import reasons as R

GOLDEN_PATH = os.path.normpath(
	os.path.join(os.path.dirname(__file__), "../../../../frontend/src/components/knowledge/import/reasons.golden.json")
)

# Raw messages a person could hit; the expected sentence is computed from reasons.py, never typed here.
RAW_CASES = [
	"litellm.NotFoundError: GeminiException - models/x is not found for API version v1beta",
	"embedding size (3072) does not match this source (1536)",
	"expected 768 dimensions, not 3072",
	"AssertionError",
	"API key not valid",
	"HTTP 401 Unauthorized",
	"403 Forbidden",
	"RESOURCE_EXHAUSTED",
	"429 Too many requests",
	"worker died",
	"request timed out",
	"Missing credentials",
	"This page needs a sign-in",
	"file is encrypted",
	"unsupported file type",
	"empty document",
	"KeyError: secret-bucket",
	"Couchbase connection failed: connect to 10.1.2.3:11210 failed",
	"Couchbase connection failed: Invalid similarity metric cosine",
]


def _sentences() -> dict[str, list[str]]:
	def pick(mod, prefixes):
		return sorted({v for k, v in vars(mod).items() if isinstance(v, str) and k.startswith(prefixes)})

	return {
		"storage": pick(ee, ("STORAGE_",)),
		"database": pick(ee, ("DB_",)) and sorted(ee.DB_REASONS),
		"backend": sorted(R.BACKEND_REASONS),
		"search": sorted(R.SEARCH_REASONS),
		"ocr": pick(R, ("OCR_",)),
		"embedding": sorted({R.NO_PROVIDER, R.NO_API_KEY, R.MODEL_NOT_FOUND, R.DIMENSION_MISMATCH}),
	}


def build() -> dict:
	return {
		"sentences": _sentences(),
		"cases": [{"raw": raw, "reason": R.friendly_reason(raw)} for raw in RAW_CASES],
		"generic": R._GENERIC,
	}


def render() -> str:
	return json.dumps(build(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
	text = render()
	if "--check" in argv:
		current = open(GOLDEN_PATH, encoding="utf-8").read() if os.path.exists(GOLDEN_PATH) else ""
		if current != text:
			print("reasons.golden.json is stale: run python -m huf.ai.knowledge.testing.export_reasons_golden")
			return 1
		return 0
	with open(GOLDEN_PATH, "w", encoding="utf-8") as handle:
		handle.write(text)
	return 0


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
