"""resolve_embedding_config must honour the AI Provider's real ``api_base_url`` field (Track-Item: STUB-E2E)."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge.embedding import resolve_embedding_config


def _provider(**fields):
	p = MagicMock()
	p.get.side_effect = lambda k, d=None: fields.get(k, d)
	p.api_key = "x"
	p.get_password.return_value = "secret"
	p.is_local_llm = fields.get("is_local_llm", 0)
	return p


def _source(provider="P"):
	s = MagicMock()
	s.embedding_model = "openai/stub-embed"
	s.vector_dimension = 256
	s.embedding_provider = provider
	return s


class TestResolveEmbeddingConfig(unittest.TestCase):
	def _resolve(self, provider):
		docs = {"Knowledge Source": _source(), "AI Provider": provider}
		with patch("frappe.get_doc", side_effect=lambda dt, *_a, **_k: docs[dt]), patch(
			"frappe.conf", {}
		):
			return resolve_embedding_config("S")

	def test_api_base_url_is_used(self):
		cfg = self._resolve(_provider(api_base_url="http://127.0.0.1:1/v1", is_local_llm=1))
		self.assertEqual(cfg["api_base"], "http://127.0.0.1:1/v1")

	def test_url_and_port_fallback_for_local(self):
		cfg = self._resolve(_provider(url="http://localhost", port=11434, is_local_llm=1))
		self.assertEqual(cfg["api_base"], "http://localhost:11434")

	def test_hosted_provider_without_base_has_none(self):
		self.assertIsNone(self._resolve(_provider())["api_base"])


class TestEmbeddingModelId(unittest.TestCase):
	"""Track-Item: L1-EMBED-ID. Bare names must route by AI Provider brand, not LiteLLM's guess."""

	def _model(self, bare, brand, name="My Provider", **fields):
		src = _source()
		src.embedding_model = bare
		docs = {"Knowledge Source": src, "AI Provider": _provider(provider_brand=brand, provider_name=name, **fields)}
		with patch("frappe.get_doc", side_effect=lambda dt, *_a, **_k: docs[dt]), patch("frappe.conf", {}):
			return resolve_embedding_config("S")["model"]

	def test_existing_source_bare_gemini_name(self):
		self.assertEqual(self._model("gemini-embedding-001", "google"), "gemini/gemini-embedding-001")

	def test_each_brand(self):
		cases = {
			"openai": ("text-embedding-3-small", "openai/text-embedding-3-small"),
			"openrouter": ("openai/text-embedding-3-small", "openrouter/openai/text-embedding-3-small"),
			"ollama": ("nomic-embed-text", "ollama/nomic-embed-text"),
			"mistral": ("mistral-embed", "mistral/mistral-embed"),
			"cohere": ("embed-english-v3.0", "cohere/embed-english-v3.0"),
			"voyage": ("voyage-3", "voyage/voyage-3"),
		}
		for brand, (bare, want) in cases.items():
			self.assertEqual(self._model(bare, brand, name="Team " + brand), want, brand)

	def test_idempotent_when_prefixed(self):
		self.assertEqual(self._model("gemini/gemini-embedding-001", "google"), "gemini/gemini-embedding-001")

	def test_anthropic_has_no_embeddings(self):
		from huf.ai.knowledge.ingestion.embedding_model_id import EmbeddingModelError

		with self.assertRaises(EmbeddingModelError):
			self._model("claude-x", "anthropic")

	def test_ollama_api_base_fallback_kept(self):
		src = _source()
		src.embedding_model = "nomic-embed-text"
		docs = {"Knowledge Source": src, "AI Provider": _provider(provider_brand="ollama", provider_name="O")}
		with patch("frappe.get_doc", side_effect=lambda dt, *_a, **_k: docs[dt]), patch(
			"frappe.conf", {"ollama_api_base": "http://h:11434"}
		):
			cfg = resolve_embedding_config("S")
		self.assertEqual((cfg["model"], cfg["api_base"]), ("ollama/nomic-embed-text", "http://h:11434"))
