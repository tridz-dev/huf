"""Embedding size pass-through and pgvector search note (Track-Item: L14-PGVECTOR-DIMS)."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge import embedding as emb
from huf.ai.knowledge.backends import pgvector_backend as pb
from huf.ai.knowledge.backends.pgvector_backend import PGVectorBackend
from huf.ai.knowledge.library.embedding_dimensions import (
	check_embedding_dimensions,
	supports_dimensions,
)


def _resp(n=1, dim=3):
	return SimpleNamespace(
		data=[{"index": i, "embedding": [0.0] * dim} for i in range(n)], usage=None
	)


def _src(size):
	return frappe._dict(
		embedding_model="gemini/gemini-embedding-001",
		vector_dimension=3072,
		embedding_dimensions=size,
		embedding_provider=None,
	)


class TestDimensionsPassThrough(unittest.TestCase):
	def _call(self, fn, model, dims):
		with patch("litellm.embedding", return_value=_resp()) as m, patch.object(
			emb, "record_response", create=True
		), patch.object(frappe, "conf", {}):
			if fn == "one":
				emb.get_embedding("t", model, dimensions=dims)
			else:
				emb.get_embeddings(["t"], model, dimensions=dims)
		return m.call_args.kwargs

	def test_dimensions_forwarded_single_and_batch(self):
		for fn in ("one", "many"):
			kw = self._call(fn, "gemini/gemini-embedding-001", 768)
			self.assertEqual(kw["dimensions"], 768)

	def test_default_omits_dimensions(self):
		kw = self._call("many", "gemini/gemini-embedding-001", None)
		self.assertNotIn("dimensions", kw)

	def test_supported_models(self):
		self.assertTrue(supports_dimensions("openai/text-embedding-3-small"))
		self.assertTrue(supports_dimensions("gemini/gemini-embedding-001"))
		self.assertFalse(supports_dimensions("openai/text-embedding-ada-002"))
		self.assertFalse(supports_dimensions("ollama/nomic-embed-text"))

	def test_validation_message(self):
		self.assertIsNone(check_embedding_dimensions("gemini/gemini-embedding-001", None))
		self.assertIsNone(check_embedding_dimensions("gemini/gemini-embedding-001", 768))
		msg = check_embedding_dimensions("openai/text-embedding-ada-002", 512)
		self.assertIn("does not support", msg)

	def test_resolve_dimension_follows_chosen_size(self):
		src = _src(768)
		with patch("frappe.get_doc", return_value=src), patch("frappe.conf", {}):
			cfg = emb.resolve_embedding_config("S")
		self.assertEqual(cfg["dimensions"], 768)
		self.assertEqual(cfg["dimension"], 768)

	def test_resolve_empty_means_model_default(self):
		src = _src(None)
		with patch("frappe.get_doc", return_value=src), patch("frappe.conf", {}):
			cfg = emb.resolve_embedding_config("S")
		self.assertIsNone(cfg["dimensions"])
		self.assertEqual(cfg["dimension"], 3072)


def _fake_from_params(*, use_halfvec=False, **kwargs):
	pass


class TestPgvectorSearchNote(unittest.TestCase):
	def setUp(self):
		self.b = PGVectorBackend()
		self.b.knowledge_source = "KS-1"
		self.b.config = {"index_type": "hnsw", "distance_metric": "cosine"}
		for p in (
			patch.object(frappe, "logger", return_value=MagicMock()),
			patch.object(PGVectorBackend, "_get_database_params", return_value={"host": "h"}),
		):
			p.start()
			self.addCleanup(p.stop)
		store = MagicMock()
		store.from_params = _fake_from_params
		p = patch.object(pb, "PGVectorStore", store)
		p.start()
		self.addCleanup(p.stop)

	def _params(self, dim, existing):
		self.b.dimension = dim
		with patch.object(
			PGVectorBackend, "_get_existing_embedding_column_type", return_value=existing
		), patch("huf.ai.knowledge.library.search_note.set_search_note") as note:
			self.b._get_connection_params()
		return note

	def test_exact_scan_note_is_surfaced(self):
		note = self._params(3072, "vector")
		note.assert_called_once()
		self.assertEqual(note.call_args[0][0], "KS-1")
		self.assertIn("exact scan", note.call_args[0][1])

	def test_indexed_clears_note(self):
		note = self._params(768, None)
		note.assert_called_once_with("KS-1", None)
