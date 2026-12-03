"""Stored error_message fields hold plain reasons only; embedding model ids route correctly.

Track-Item: L27-ERROR-FIELD-EMBEDDING-IDS
"""

import os
import re
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge.ingestion import embedding_model_id as emi
from huf.ai.knowledge.ingestion.embedding_usage import stored_error

RAW_JSON = (
	'litellm.NotFoundError: GeminiException - {"error": {"code": 404, "message": "models/foo is not found for '
	'API version v1beta", "status": "NOT_FOUND"}} host=generativelanguage.googleapis.com'
)
EXCEPTIONS = [
	Exception(RAW_JSON),
	Exception('litellm.AuthenticationError: {"error": {"message": "API key not valid. Please pass a valid API key."}}'),
	Exception("litellm.RateLimitError: 429 {'error': {'message': 'quota exceeded'}} at /usr/lib/python3/site-packages/litellm/main.py"),
	Exception("Traceback (most recent call last):\n  File \"/home/u/app/x.py\", line 3, in f\nValueError: bad"),
	Exception("DefaultCredentialsError: Your default credentials were not found. See https://cloud.google.com/docs"),
	FileNotFoundError(2, "No such file or directory", "/home/ubuntu/frappe-bench/sites/private/files/a.pdf"),
	ConnectionError("HTTPSConnectionPool(host='api.openai.com', port=443): Max retries exceeded"),
	TimeoutError("timed out waiting on http://10.0.0.5:11434/api/embeddings"),
	ValueError('{"detail": "unexpected"}'),
	RuntimeError("/srv/app/huf/ai/knowledge/indexer.py exploded"),
	Exception("litellm.BadRequestError: OpenAIException - {\"error\": \"x\"} " + "pad " * 80),
	KeyError("{'data': [1,2,3]}"),
]
BAD = re.compile(r"litellm|traceback|[{}]|https?://|/\w+/\w+|\.py", re.I)


class TestStoredErrorIsPlain(unittest.TestCase):
	def test_no_raw_text_for_representative_exceptions(self):
		for exc in EXCEPTIONS:
			out = stored_error(exc, 768)
			self.assertFalse(BAD.search(out), f"{exc!r} -> {out!r}")
			self.assertTrue(out)

	def test_clean_own_message_is_kept(self):
		self.assertEqual(stored_error(RuntimeError("boom"), None), "boom")

	def test_missing_provider_vertex_text_gets_provider_message(self):
		out = stored_error(Exception(EXCEPTIONS[4].args[0]), None)
		self.assertEqual(out, emi.NO_PROVIDER_MESSAGE)

	def test_ingestion_status_for_maps_raw(self):
		from huf.ai.knowledge.ingestion.direct import ingestion_status_for

		status, msg = ingestion_status_for({"status": "error", "error": RAW_JSON})
		self.assertEqual(status, "Failed")
		self.assertFalse(BAD.search(msg), msg)

	def test_scan_failure_stores_plain_reason(self):
		import huf.ai.knowledge.sources.scanners as sc

		boom = Exception(RAW_JSON)
		with patch.object(sc, "frappe") as fr, patch.object(sc, "ScanContext"), patch.object(
			sc, "load_limits"
		), patch.dict(sc.SCANNERS, {"S3": MagicMock(side_effect=boom)}), patch.object(sc, "_fail_scan") as fail:
			fr.db.get_value.return_value = "SRC"
			res = sc.run_scan("ING", "S3", {})
		self.assertFalse(BAD.search(fail.call_args[0][1]))
		self.assertFalse(BAD.search(res["error"]))
		fr.log_error.assert_called_once()

	def test_bulk_item_failure_stores_plain_reason(self):
		import huf.ai.knowledge.bulk_runner as br

		row = MagicMock()
		row.name, row.attempts = "KI1", 0
		with patch.object(br, "frappe") as fr, patch(
			"huf.ai.knowledge.indexer.process_knowledge_input", side_effect=Exception(RAW_JSON)
		):
			fr.get_all.return_value = [row]
			fr.db.get_value.return_value = "Running"
			br._processed_slice("ING", "lock")
		stored = [c for c in fr.db.set_value.call_args_list if "error_message" in (c[0][2] if len(c[0]) > 2 else {})]
		self.assertEqual(len(stored), 1)
		self.assertFalse(BAD.search(stored[0][0][2]["error_message"]))
		fr.log_error.assert_called_once()  # raw text goes to the Error Log

	def test_run_ingestion_failure_stores_plain_reason(self):
		import huf.ai.knowledge.bulk_runner as br

		with patch.object(br, "frappe") as fr, patch.object(br, "_set_if_running") as setter, patch.object(
			br, "_processed_slice", side_effect=Exception(RAW_JSON)
		), patch.object(br, "load_manifest", return_value=None), patch.object(br, "now_datetime"):
			fr.db.get_value.return_value = "Running"
			fr.cache.return_value.set.return_value = True
			res = br.run_ingestion("ING")
		stored = [c[0][1]["error_message"] for c in setter.call_args_list if "error_message" in c[0][1]]
		self.assertEqual(len(stored), 1)
		self.assertFalse(BAD.search(stored[0]), stored[0])
		self.assertFalse(BAD.search(res["error"]))

	def test_input_failure_stores_and_returns_plain_reason(self):
		import huf.ai.knowledge.indexer as ix

		doc, src = MagicMock(), MagicMock()
		doc.knowledge_source, src.name, src.vector_dimension = "SRC", "SRC", 768
		docs = {"Knowledge Input": doc, "Knowledge Source": src}
		with patch.object(ix, "frappe") as fr, patch.object(ix, "_extract_text", side_effect=Exception(RAW_JSON)):
			fr.get_doc.side_effect = lambda dt, *_a: docs[dt]
			fr.cache.return_value.set.return_value = True
			res = ix.process_knowledge_input("KI")
		for text in (doc.error_message, src.error_message, res["error"]):
			self.assertFalse(BAD.search(text), text)
		fr.log_error.assert_called_once()  # the raw text lives in the Error Log only

	def test_rebuild_failure_stores_plain_reason(self):
		import huf.ai.knowledge.indexer as ix

		src = MagicMock()
		src.name = "SRC"
		with patch.object(ix, "frappe") as fr, patch.object(ix, "get_backend", side_effect=Exception(RAW_JSON)):
			fr.get_doc.return_value = src
			fr.cache.return_value.set.return_value = True
			res = ix.rebuild_knowledge_index("SRC")
		self.assertFalse(BAD.search(src.error_message), src.error_message)
		self.assertFalse(BAD.search(res["error"]))
		fr.log_error.assert_called_once()


class TestEmbeddingModelIds(unittest.TestCase):
	def test_slash_name_is_not_a_route(self):
		self.assertEqual(emi.effective_embedding_model("BAAI/bge-m3", "Local", "ollama"), "ollama/BAAI/bge-m3")
		self.assertEqual(
			emi.effective_embedding_model("BAAI/bge-m3", "My Server", "custom", "http://x/v1"), "openai/BAAI/bge-m3"
		)
		self.assertEqual(emi.effective_embedding_model("BAAI/bge-m3", "OpenAI", "openai"), "openai/BAAI/bge-m3")

	def test_known_route_is_kept(self):
		for m in ("openai/text-embedding-3-small", "gemini/x", "huggingface/BAAI/bge-m3", "voyage/voyage-3"):
			self.assertEqual(emi.effective_embedding_model(m, "P", "openai"), m)

	def test_api_base_unknown_brand_bare_name_goes_openai(self):
		self.assertEqual(emi.effective_embedding_model("bge-m3", "My Server", None, "http://x/v1"), "openai/bge-m3")

	def test_openrouter_embedding_is_supported_by_installed_litellm(self):
		import inspect

		import litellm.main as lm

		src = inspect.getsource(lm.embedding)
		self.assertIn('custom_llm_provider == "openrouter"', src)
		self.assertEqual(emi.effective_embedding_model("openai/text-embedding-3-small", "OpenRouter", "openrouter"),
			"openrouter/openai/text-embedding-3-small")

	def test_needs_provider(self):
		with patch.dict(os.environ, {}, clear=False):
			os.environ.pop("OPENAI_API_KEY", None)
			self.assertTrue(emi.needs_provider("gemini-embedding-001"))
			self.assertTrue(emi.needs_provider("openai/text-embedding-3-small"))  # no key configured
		with patch.dict(os.environ, {"OPENAI_API_KEY": "k"}):
			self.assertFalse(emi.needs_provider("openai/text-embedding-3-small"))
			self.assertTrue(emi.needs_provider("text-embedding-3-small"))
			self.assertTrue(emi.needs_provider("BAAI/bge-m3"))
		self.assertFalse(emi.needs_provider(None))
		self.assertFalse(emi.needs_provider("ollama/nomic-embed-text"))  # site-config Ollama fallback


class TestSaveTimeProviderCheck(unittest.TestCase):
	def _doc(self, new=True, changed=True, provider=None, model="gemini-embedding-001"):
		from huf.huf.doctype.knowledge_source.knowledge_source import KnowledgeSource

		d = MagicMock(spec=KnowledgeSource)
		d.embedding_model, d.embedding_provider = model, provider
		d.is_new.return_value = new
		d.has_value_changed.return_value = changed
		return d

	def test_rejects_model_without_provider(self):
		from huf.huf.doctype.knowledge_source.knowledge_source import KnowledgeSource

		with patch("frappe.throw", side_effect=RuntimeError("thrown")) as thr:
			with self.assertRaises(RuntimeError):
				KnowledgeSource.require_embedding_provider(self._doc())
		self.assertIn("Choose an AI provider", thr.call_args[0][0])

	def test_provider_set_is_fine(self):
		from huf.huf.doctype.knowledge_source.knowledge_source import KnowledgeSource

		with patch("frappe.throw") as thr:
			KnowledgeSource.require_embedding_provider(self._doc(provider="P"))
		thr.assert_not_called()

	def test_untouched_legacy_source_still_saves(self):
		from huf.huf.doctype.knowledge_source.knowledge_source import KnowledgeSource

		with patch("frappe.throw") as thr:
			KnowledgeSource.require_embedding_provider(self._doc(new=False, changed=False))
		thr.assert_not_called()


class TestWiring(unittest.TestCase):
	def test_resolve_config_passes_api_base_to_the_model_id(self):
		from huf.ai.knowledge.embedding import resolve_embedding_config

		src = MagicMock()
		src.embedding_model, src.vector_dimension, src.embedding_provider = "BAAI/bge-m3", 1024, "P"
		src.get.return_value = None
		prov = MagicMock()
		fields = {"provider_name": "My Server", "provider_brand": None, "api_base_url": "http://h/v1"}
		prov.get.side_effect = lambda k, d=None: fields.get(k, d)
		prov.api_key = "x"
		prov.get_password.return_value = "s"
		docs = {"Knowledge Source": src, "AI Provider": prov}
		with patch("frappe.get_doc", side_effect=lambda dt, *_a, **_k: docs[dt]), patch("frappe.conf", {}):
			self.assertEqual(resolve_embedding_config("S")["model"], "openai/BAAI/bge-m3")

	def test_wizard_options_use_the_providers_base_url(self):
		from huf.ai.knowledge.api import embedding_models as em

		provider = {"name": "P", "provider_name": "My Server", "provider_brand": None, "api_base_url": "http://h/v1", "is_local_llm": 1}

		def get_list(doctype, **_k):
			return [provider] if doctype == "AI Provider" else [{"model_name": "BAAI/bge-m3", "provider": "P"}]

		with patch.object(em.frappe, "has_permission", return_value=True), patch.object(
			em.frappe, "get_list", side_effect=get_list
		):
			out = em.get_embedding_options.__wrapped__() if hasattr(em.get_embedding_options, "__wrapped__") else em.get_embedding_options()
		self.assertEqual(out["models"][0]["model_id"], "openai/BAAI/bge-m3")

	def test_validate_vector_settings_requires_a_provider(self):
		from huf.huf.doctype.knowledge_source.knowledge_source import KnowledgeSource

		d = MagicMock(spec=KnowledgeSource)
		d.knowledge_type, d.embedding_model, d.vector_dimension = "sqlite_hybrid", "gemini-embedding-001", 768
		with patch("huf.ai.knowledge.library.embedding_dimensions.apply_embedding_size"), patch(
			"huf.huf.doctype.knowledge_source.knowledge_source.VECTOR_KNOWLEDGE_TYPES", ["sqlite_hybrid"]
		), patch("frappe.throw", side_effect=RuntimeError):
			KnowledgeSource.validate_vector_settings(d)
		d.require_embedding_provider.assert_called_once()
