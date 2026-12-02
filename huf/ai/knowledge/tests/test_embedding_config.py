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
