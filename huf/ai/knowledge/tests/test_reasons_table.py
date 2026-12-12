"""T0 table-driven guard for library/reasons.py: pattern rows, first-match ordering, masking.

No frappe site, no network. Randomness is seeded. Tied to feature registry entries
knowledge.local_backends and knowledge.remote_backends.
"""

import random
import re
import unittest

from huf.ai.knowledge.library import reasons as R
from huf.ai.knowledge.library.external_errors import DB_REASONS
from huf.ai.knowledge.library.reasons import friendly_reason, search_reason

SIZE_FMT = "The embedding size ({e}) does not match this source ({t}). Change the dimension in Settings and rebuild."

# raw message -> expected sentence for friendly_reason (one row per _PATTERNS entry plus aliases).
FRIENDLY_ROWS = [
	("Missing credentials", R.NO_API_KEY),
	("GEMINI api_key missing", R.NO_API_KEY),
	("No OpenAI API key configured", R.NO_API_KEY),
	("Your default credentials were not found", R.NO_PROVIDER),
	("litellm.NotFoundError: model_not_found", R.MODEL_NOT_FOUND),
	("models/text-x is not found for API version v1beta", R.MODEL_NOT_FOUND),
	("no such model: foo", R.MODEL_NOT_FOUND),
	("HTTP 401", "Invalid API key or credentials."),
	("API key not valid. Please pass a valid API key", "Invalid API key or credentials."),
	("403 Forbidden", "Access was denied. Check the credentials and permissions."),
	("permission denied", "Access was denied. Check the credentials and permissions."),
	("rate limit exceeded", "Rate limited by the provider. Try again in a few minutes."),
	("RESOURCE_EXHAUSTED", "Rate limited by the provider. Try again in a few minutes."),
	("quota exceeded", "Rate limited by the provider. Try again in a few minutes."),
	("vector size mismatch", R.DIMENSION_MISMATCH),
	("expects 768 values", R.DIMENSION_MISMATCH),
	("collection foo is missing", "The search index is missing. Rebuild it."),
	("index not found", "The search index is missing. Rebuild it."),
	("request timed out", "Processing was interrupted. Try again."),
	("worker died", "Processing was interrupted. Try again."),
	("connection reset by peer", "Could not connect to the search store."),
	("Name or service not known", "Could not connect to the search store."),
	("This page needs a sign-in", "This address is private. Make it public, then try again."),
	("file is encrypted", "This file is protected with a password."),
	("unknown file format", "This file type is not supported."),
	("empty document", "No readable text was found in this file."),
	("something exotic", R._GENERIC),
]

# (raw, expected, why) where two rules could match and the earlier one must win.
ORDERING = [
	("missing api key (401)", R.NO_API_KEY, "api key beats 401"),
	("401 models/x is not found for API version v1", R.MODEL_NOT_FOUND, "model-not-found beats auth"),
	("model x does not exist: 404 not supported", R.MODEL_NOT_FOUND, "model-not-found beats not-supported"),
	("429 request timed out", "Rate limited by the provider. Try again in a few minutes.", "rate beats timeout"),
	("dimension AssertionError timeout", R.DIMENSION_MISMATCH, "size beats timeout"),
	("expected 768 dimensions, not 3072 timed out", SIZE_FMT.format(e=3072, t=768), "explicit sizes beat all"),
	("unsupported file, empty", "This file type is not supported.", "unsupported beats empty"),
	("Couchbase connection failed: embedding size (768) does not match this source (1536)",
	 SIZE_FMT.format(e=768, t=1536), "dimension beats couchbase prefix"),
]

HOSTILE = [
	"connect to 10.1.2.3:11210 failed",
	"/etc/passwd: permission denied",
	"s3://secret-bucket/private/key.pdf",
	"AKIAIOSFODNN7EXAMPLE rejected",
	"Traceback (most recent call last):\n  File \"/srv/app.py\", line 3",
	"{'detail': 'boom', 'host': 'db.internal'}",
	"https://user:pw@evil.example.com/x?token=abc",
	"sftp://conn-1/home/u/file.txt",
]


def _leaks(text: str) -> bool:
	return bool(re.search(r"https?://|s3://|sftp://|/etc/|/srv/|/home/|Traceback|[{}]|\d+\.\d+\.\d+\.\d+|AKIA|internal", text))


class TestFriendlyRows(unittest.TestCase):
	def test_every_row_hits_its_sentence(self):
		for raw, want in FRIENDLY_ROWS:
			with self.subTest(raw=raw):
				self.assertEqual(friendly_reason(raw), want)

	def test_ordering_pairs(self):
		for raw, want, why in ORDERING:
			with self.subTest(why=why):
				self.assertEqual(friendly_reason(raw), want)

	def test_empty_none_and_case(self):
		self.assertEqual(friendly_reason(None), R._GENERIC)
		self.assertEqual(friendly_reason(""), R._GENERIC)
		self.assertEqual(friendly_reason("WORKER DIED"), friendly_reason("worker died"))
		self.assertEqual(friendly_reason("", source=True), R._GENERIC_SOURCE)
		self.assertEqual(friendly_reason("zzz", source=True), R._GENERIC_SOURCE)

	def test_passthrough_of_known_sentences(self):
		for sentence in sorted(R.SEARCH_REASONS | R.BACKEND_REASONS):
			with self.subTest(sentence=sentence):
				self.assertEqual(friendly_reason(sentence), sentence)

	def test_pgvector_sizes_order(self):
		self.assertEqual(friendly_reason("expected 768 dimensions, not 3072"), SIZE_FMT.format(e=3072, t=768))
		self.assertEqual(friendly_reason("expected 1 dimension, not 2"), SIZE_FMT.format(e=2, t=1))
		own = "embedding size (3072) does not match this source (1536)"
		self.assertEqual(friendly_reason(own), SIZE_FMT.format(e=3072, t=1536))

	def test_remapping_a_sentence_stays_a_safe_sentence(self):
		# friendly_reason is not idempotent for every sentence (e.g. "This file is protected with a password."
		# degrades to the generic one), so stored reasons must be mapped once. It must still never echo anything.
		safe = {s for s in vars(R).values() if isinstance(s, str) and s.endswith(".")} | {r for _, r in R._PATTERNS}
		for raw, _ in FRIENDLY_ROWS:
			once = friendly_reason(raw)
			self.assertIn(once, safe, raw)
			self.assertIn(friendly_reason(once), safe, once)


class TestBackendAndOcr(unittest.TestCase):
	def test_backend_only_with_prefix(self):
		self.assertEqual(friendly_reason("Couchbase connection failed: x"), R.BACKEND_SETUP_FAILED)
		self.assertEqual(friendly_reason("create index failed"), R._GENERIC)

	def test_similarity_and_file_only_never_leak(self):
		self.assertEqual(
			friendly_reason("Couchbase connection failed: Invalid similarity metric cosine"), R.BACKEND_COUCHBASE_SIMILARITY
		)
		for tail in ("unsupported file", "no text", "encrypted", "password protected"):
			self.assertEqual(friendly_reason("Couchbase connection failed: " + tail), R.BACKEND_SETUP_FAILED, tail)

	def test_backend_keeps_auth_rate_timeout(self):
		self.assertEqual(friendly_reason("Couchbase connection failed: 401 unauthorized"), "Invalid API key or credentials.")
		self.assertEqual(friendly_reason("Couchbase connection failed: timed out"), "Processing was interrupted. Try again.")

	def test_ocr_size_words_vs_tokens(self):
		self.assertEqual(friendly_reason("ocr failed: image too large"), R.OCR_IMAGE_SIZE)
		self.assertEqual(friendly_reason("ocr failed: payload exceeds 20 MB"), R.OCR_IMAGE_SIZE)
		self.assertEqual(friendly_reason("ocr failed: expects 3 channels"), R.OCR_MODEL_UNUSABLE)
		self.assertEqual(friendly_reason("ocr failed: AssertionError"), R.OCR_MODEL_UNUSABLE)
		self.assertEqual(friendly_reason("ocr failed: RESOURCE_EXHAUSTED"), "Rate limited by the provider. Try again in a few minutes.")

	def test_ocr_stage_specific_reasons(self):
		self.assertEqual(friendly_reason("stage extract_ocr: missing api key"), R.OCR_NO_API_KEY)
		self.assertEqual(friendly_reason("stage extract_vision: model_not_found"), R.OCR_MODEL_UNUSABLE)
		self.assertEqual(friendly_reason("ocr failed: connection refused"), R.OCR_UNREACHABLE)
		self.assertEqual(friendly_reason("ocr failed: page/cost cap hit"), R.OCR_PAGE_CAP)
		self.assertEqual(friendly_reason("ocr failed: weird"), R.OCR_MODEL_UNUSABLE)


class TestSearchReason(unittest.TestCase):
	def test_ordering(self):
		cases = [
			("401 unauthorized", R.SEARCH_AUTH),
			("403 forbidden timed out", R.SEARCH_AUTH),
			("429 timed out", R.SEARCH_BUSY),
			("dimension mismatch timeout", R.DIMENSION_MISMATCH),
			("connection refused 404", R.SEARCH_UNREACHABLE),
			("index_not_found", R.SEARCH_NOT_FOUND),
			("no such collection", R.SEARCH_NOT_FOUND),
			("kaboom", R.SEARCH_FAILED),
		]
		for raw, want in cases:
			with self.subTest(raw=raw):
				self.assertEqual(search_reason(raw), want)

	def test_exception_type_fallbacks(self):
		for exc in (OSError("x"), TimeoutError(), ConnectionResetError("x")):
			self.assertEqual(search_reason(exc), R.SEARCH_UNREACHABLE, type(exc).__name__)
		self.assertEqual(search_reason(ValueError("x")), R.SEARCH_FAILED)
		self.assertEqual(search_reason(""), R.SEARCH_FAILED)

	def test_postgres_reasons_and_dimension(self):
		self.assertIn(search_reason("psycopg.OperationalError: password authentication failed"), DB_REASONS)
		self.assertEqual(search_reason("expected 768 dimensions, not 3072"), SIZE_FMT.format(e=3072, t=768))


class TestNoLeaks(unittest.TestCase):
	def _corpus(self):
		rng = random.Random(20261212)
		words = ["timed out", "401", "429", "dimension", "refused", "not found", "unsupported", "", "couchbase connection failed"]
		out = list(HOSTILE)
		for _ in range(200):
			parts = rng.sample(words, rng.randint(1, 3)) + [rng.choice(HOSTILE)]
			rng.shuffle(parts)
			out.append(" ".join(parts))
		return out

	def test_outputs_never_contain_raw_text(self):
		known = set(R.SEARCH_REASONS | R.BACKEND_REASONS)
		for raw in self._corpus():
			for out in (friendly_reason(raw), friendly_reason(raw, source=True), search_reason(raw)):
				self.assertFalse(_leaks(out), (raw, out))
				self.assertNotIn(raw.strip(), out) if raw.strip() else None
		self.assertTrue(known)  # corpus guard: constants are non-empty

	def test_deterministic(self):
		c = self._corpus()
		self.assertEqual([friendly_reason(x) for x in c], [friendly_reason(x) for x in c])


if __name__ == "__main__":
	unittest.main()


class TestAnchoredReasons(unittest.TestCase):
	def test_file_not_found_is_not_model_not_found(self):
		for raw in ("FileNotFoundError", "FileNotFoundError: [Errno 2] No such file or directory: 'a.pdf'"):
			self.assertNotEqual(friendly_reason(raw), R.MODEL_NOT_FOUND, raw)
			self.assertNotEqual(search_reason(raw), R.SEARCH_NOT_FOUND, raw)

	def test_real_not_found_errors_still_map(self):
		for raw in ("litellm.NotFoundError: x", "NotFoundError", "openai.NotFoundError: 404"):
			self.assertEqual(friendly_reason(raw), R.MODEL_NOT_FOUND, raw)

	def test_bare_rate_limit_error_class_name(self):
		for raw in ("RateLimitError", "litellm.RateLimitError: slow down"):
			self.assertEqual(friendly_reason(raw), "Rate limited by the provider. Try again in a few minutes.", raw)
