"""Plain error mapping (dimension, model, auth, rate, timeout, quota) and embedding usage record."""

import unittest
from types import SimpleNamespace
from unittest import mock

import frappe

from huf.ai.knowledge.ingestion import embedding_usage as eu
from huf.ai.knowledge.library.reasons import (
	BACKEND_COUCHBASE_SIMILARITY,
	BACKEND_SETUP_FAILED,
	MODEL_NOT_FOUND,
	friendly_reason,
)

SIZE = "The embedding size (3072) does not match this source (1536). Change the dimension in Settings and rebuild."
GEMINI_404 = (
	"litellm.NotFoundError: GeminiException - models/does-not-exist is not found for API version v1beta, "
	"or is not supported for embedContent."
)


class TestReasons(unittest.TestCase):
	def test_dimension_rule_wins_over_couchbase_prefix(self):
		raw = "Couchbase connection failed: embedding size (768) does not match this source (1536)"
		self.assertEqual(friendly_reason(raw), friendly_reason("embedding size (768) does not match this source (1536)"))
		self.assertNotIn("Couchbase rejected", friendly_reason(raw))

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


CB_SIMILARITY = (
	"RuntimeError: Couchbase connection failed: InvalidArgumentException(<ec=3, context=HTTPErrorContext("
	"{'path': '/api/bucket/huf/scope/_default/index/x_idx', 'http_body': '{\"error\":\"Mapping err: field: "
	"'embedding', invalid similarity metric: 'cosine', valid metrics are: [l2_norm dot_product]\"}'}))"
)


class TestBackendFailure(unittest.TestCase):
	def test_similarity_is_not_a_file_error(self):
		for src in (False, True):
			reason = friendly_reason(CB_SIMILARITY, source=src)
			self.assertEqual(reason, BACKEND_COUCHBASE_SIMILARITY)
		self.assertNotIn("file", reason.lower())

	def test_other_backend_failure_is_masked(self):
		raw = "Couchbase connection failed: unsupported thing at cb.internal.example:18091 password=***"
		reason = friendly_reason(raw)
		self.assertEqual(reason, BACKEND_SETUP_FAILED)
		for leaked in ("example", "18091", "password", "cb.internal"):
			self.assertNotIn(leaked, reason)

	def test_auth_and_timeout_keep_their_reason(self):
		auth = friendly_reason("Couchbase connection failed: AuthenticationException(invalid credentials)")
		self.assertEqual(auth, "Invalid API key or credentials.")
		self.assertIn("interrupted", friendly_reason("Couchbase connection failed: timed out"))

	def test_unreachable_backend(self):
		self.assertIn("connect", friendly_reason("Couchbase connection failed: connection refused"))

	def test_reason_is_idempotent_and_file_rules_unchanged(self):
		self.assertEqual(friendly_reason(BACKEND_COUCHBASE_SIMILARITY), BACKEND_COUCHBASE_SIMILARITY)
		self.assertEqual(friendly_reason(BACKEND_SETUP_FAILED), BACKEND_SETUP_FAILED)
		self.assertEqual(friendly_reason("unsupported format"), "This file type is not supported.")

	def test_similarity_help_text_mentions_server_version(self):
		from huf.ai.knowledge.backends.couchbase_backend.config import advanced_config_schema

		field = next(f for f in advanced_config_schema() if f["key"] == "couchbase_similarity")
		self.assertEqual(field["default"], "cosine")
		self.assertIn("8.0", field["help_text"])
		self.assertIn("dot_product", field["help_text"])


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


class TestOcrStageReasons(unittest.TestCase):
	STAGE = "Stage extract_ocr failed: OCR failed: Vision model error: litellm.NotFoundError: NotFoundError: OpenAIException - This is not a chat model"

	def test_failed_ocr_stage_never_blames_embedding_model(self):
		from huf.ai.knowledge.library.reasons import OCR_MODEL_UNUSABLE

		for src in (False, True):
			self.assertEqual(friendly_reason(self.STAGE, source=src), OCR_MODEL_UNUSABLE)
		self.assertNotIn("embedding", OCR_MODEL_UNUSABLE)

	def test_missing_ocr_model_names_models_not_embedding(self):
		from huf.ai.knowledge.library.reasons import OCR_MODEL_MISSING

		raw = "Stage extract_ocr failed: OCR failed: OCR model 'nope' was not found under AI Models, and no AI Provider is set for it."
		self.assertEqual(friendly_reason(raw), OCR_MODEL_MISSING)

	def _ocr(self, detail):
		return friendly_reason(f"Stage extract_ocr failed: OCR failed: {detail}")

	def test_other_ocr_failures_keep_their_own_reasons(self):
		self.assertEqual(self._ocr("litellm.RateLimitError: 429 quota exceeded"), "Rate limited by the provider. Try again in a few minutes.")
		self.assertEqual(self._ocr("Request timed out"), "Processing was interrupted. Try again.")
		self.assertEqual(self._ocr("file is password-protected"), "This file is protected with a password.")
		self.assertEqual(self._ocr("no text found"), "No readable text was found in this file.")
		self.assertEqual(friendly_reason("Stage extract_ocr failed: OCR page/cost cap leaves no pages to process"), friendly_reason.__globals__["OCR_PAGE_CAP"])

	def test_no_model_configured_and_provider_missing(self):
		g = friendly_reason.__globals__
		self.assertEqual(self._ocr("No AI Model configured for ocr: add an AI Model with the OCR or Vision modality"), g["OCR_MODEL_MISSING"])
		raw = self._ocr("OCR model 'm1' points to the AI Provider 'Ghost', which does not exist.")
		self.assertEqual(raw, g["OCR_PROVIDER_MISSING"])
		self.assertNotEqual(raw, g["OCR_MODEL_MISSING"])

	def test_provider_404_model_does_not_exist_is_unusable_not_missing_record(self):
		g = friendly_reason.__globals__
		self.assertEqual(self._ocr("OpenAIException - The model `x` does not exist"), g["OCR_MODEL_UNUSABLE"])

	def test_ocr_missing_key_uses_ocr_wording(self):
		out = self._ocr("API key is not configured for OCR provider 'Google'")
		self.assertEqual(out, friendly_reason.__globals__["OCR_NO_API_KEY"])

	def test_ocr_size_wording_only_for_size_words(self):
		g = friendly_reason.__globals__
		self.assertEqual(self._ocr("image exceeds 5 MB"), g["OCR_IMAGE_SIZE"])
		self.assertEqual(self._ocr("image dimensions too large"), g["OCR_IMAGE_SIZE"])
		self.assertEqual(self._ocr("AssertionError"), g["OCR_MODEL_UNUSABLE"])
		self.assertEqual(self._ocr("model expects 768 dims"), g["OCR_MODEL_UNUSABLE"])

	def test_ocr_size_wording_not_applied_to_tokens_or_quota(self):
		g = friendly_reason.__globals__
		self.assertNotEqual(self._ocr("request too large: 128000 tokens"), g["OCR_IMAGE_SIZE"])
		self.assertEqual(self._ocr("quota exceeded"), "Rate limited by the provider. Try again in a few minutes.")
		self.assertEqual(self._ocr("exceeds rate limit"), "Rate limited by the provider. Try again in a few minutes.")
		self.assertEqual(self._ocr("the file is too large"), g["OCR_IMAGE_SIZE"])

	def test_ocr_shared_rules_reworded(self):
		g = friendly_reason.__globals__
		self.assertEqual(self._ocr("image input not supported for this model"), g["OCR_MODEL_UNUSABLE"])
		self.assertEqual(self._ocr("image dimensions too large"), g["OCR_IMAGE_SIZE"])
		self.assertEqual(self._ocr("could not resolve host api.example.com"), g["OCR_UNREACHABLE"])
		self.assertEqual(self._ocr("Connection refused"), g["OCR_UNREACHABLE"])
		for k in ("OCR_IMAGE_SIZE", "OCR_UNREACHABLE"):
			self.assertNotIn("embedding", g[k])
			self.assertNotIn("search store", g[k])

	def test_embedding_errors_unchanged(self):
		self.assertEqual(friendly_reason("litellm.NotFoundError: 404 model_not_found"), MODEL_NOT_FOUND)


class TestResolveModelProviderNames(unittest.TestCase):
	def test_unknown_model_without_provider_names_model(self):
		from huf.ai.handlers import media

		with mock.patch.object(media, "_lookup_ai_model", return_value=None):
			with self.assertRaises(ValueError) as cm:
				media._resolve_model_provider("nope-ocr", "", "OCR")
		self.assertIn("'nope-ocr'", str(cm.exception))
		self.assertNotIn("AI Provider  not found", str(cm.exception))

	def test_missing_provider_doc_names_both(self):
		from huf.ai.handlers import media

		model = SimpleNamespace(provider="Ghost", model_name="m")
		with mock.patch.object(media, "_lookup_ai_model", return_value=model), mock.patch.object(
			media.frappe, "get_doc", side_effect=frappe.DoesNotExistError("x")
		):
			with self.assertRaises(ValueError) as cm:
				media._resolve_model_provider("m1", "", "OCR")
		self.assertIn("'Ghost'", str(cm.exception))
		self.assertIn("'m1'", str(cm.exception))
