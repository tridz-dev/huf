"""Plain error mapping (dimension, model, auth, rate, timeout, quota) and embedding usage record."""

import unittest
from types import SimpleNamespace
from unittest import mock

import frappe

from huf.ai.knowledge.ingestion import embedding_usage as eu
from huf.ai.knowledge.library.reasons import MODEL_NOT_FOUND, friendly_reason

SIZE = "The embedding size (3072) does not match this source (1536). Change the dimension in Settings and rebuild."
GEMINI_404 = (
	"litellm.NotFoundError: GeminiException - models/does-not-exist is not found for API version v1beta, "
	"or is not supported for embedContent."
)


class TestReasons(unittest.TestCase):
	def test_model_not_found_beats_not_supported(self):
		for src in (False, True):
			self.assertEqual(friendly_reason(GEMINI_404, source=src), MODEL_NOT_FOUND)
		self.assertEqual(friendly_reason("litellm.NotFoundError: 404 model_not_found"), MODEL_NOT_FOUND)

	def test_sized_message_roundtrips(self):
		self.assertEqual(friendly_reason(SIZE), SIZE)

	def test_bare_assertion_is_dimension_not_unreadable(self):
		self.assertIn("embedding size", friendly_reason("AssertionError"))

	def test_auth_rate_timeout_quota(self):
		self.assertIn("API key", friendly_reason("API key not valid. Please pass a valid API key."))
		self.assertIn("API key", friendly_reason("litellm.AuthenticationError: 401"))
		self.assertIn("Rate limited", friendly_reason("litellm.RateLimitError: 429"))
		self.assertIn("Rate limited", friendly_reason("RESOURCE_EXHAUSTED: quota exceeded"))
		self.assertIn("interrupted", friendly_reason("litellm.Timeout: Request timed out"))

	def test_no_raw_text(self):
		for raw in (GEMINI_404, "AssertionError", "litellm.APIConnectionError: boom"):
			self.assertNotIn("litellm", friendly_reason(raw).lower())
			self.assertNotIn("Gemini", friendly_reason(raw))


class TestStoredError(unittest.TestCase):
	def setUp(self):
		frappe.local.huf_embed_dim = 3072

	def tearDown(self):
		frappe.local.huf_embed_dim = None

	def test_faiss_bare_assertion(self):
		self.assertEqual(eu.stored_error(AssertionError(), 1536), SIZE)

	def test_sqlite_vec_text(self):
		self.assertEqual(eu.stored_error(ValueError("expects 1536 dimensions, got 3072"), 1536), SIZE)

	def test_unrelated_error_kept(self):
		self.assertEqual(eu.stored_error(RuntimeError("boom"), 1536), "boom")

	def test_same_dimension_not_rewritten(self):
		self.assertEqual(eu.stored_error(AssertionError("x"), 3072), "x")


class TestUsage(unittest.TestCase):
	def setUp(self):
		eu.pop_usage()

	def test_accumulates_and_pops(self):
		resp = SimpleNamespace(
			data=[{"embedding": [0.0] * 8}], usage=SimpleNamespace(total_tokens=120, prompt_tokens=120)
		)
		with mock.patch("litellm.cost_per_token", return_value=(0.0006, 0.0)):
			eu.record_response(resp, "gemini/x")
			eu.record_response(resp, "gemini/x")
		self.assertEqual(eu.last_dimension(), 8)
		got = eu.pop_usage()
		self.assertEqual(got["tokens"], 240)
		self.assertAlmostEqual(got["cost"], 0.0012)
		self.assertEqual(eu.pop_usage()["tokens"], 0)

	def test_no_price_data_keeps_tokens(self):
		resp = SimpleNamespace(data=[], usage=SimpleNamespace(total_tokens=50))
		with mock.patch("litellm.cost_per_token", side_effect=Exception("unmapped")):
			eu.record_response(resp, "custom/m")
		got = eu.pop_usage()
		self.assertEqual((got["tokens"], got["cost"]), (50, 0.0))

	def test_record_increments_source_sql(self):
		from huf.ai.knowledge.ingestion import usage as u

		sql = mock.MagicMock()
		with mock.patch.object(u.frappe, "db", SimpleNamespace(sql=sql)):
			u.record_embedding_usage("KS-1", {"tokens": 10, "cost": 0.5})
			self.assertEqual(sql.call_args[0][1], (10, 0.5, "KS-1"))
			sql.reset_mock()
			u.record_embedding_usage("KS-1", {"tokens": 0, "cost": 0})
			sql.assert_not_called()


class TestMissingApiKeyReason(unittest.TestCase):
	def test_missing_key_is_not_reported_as_unsupported_file(self):
		from huf.ai.knowledge.library.reasons import NO_API_KEY

		for raw in (
			"Missing Gemini API key",
			"Missing Gemini API key. Unsupported provider configuration",
			"litellm.AuthenticationError: Missing Gemini API key for model gemini-embedding-001 (unsupported)",
			"No API key configured for provider Google",
			"litellm.InternalServerError: MistralException - Missing credentials. Please pass an `api_key`, or set the "
			"`MISTRAL_API_KEY` environment variable.",
		):
			self.assertEqual(friendly_reason(raw), NO_API_KEY, raw)
