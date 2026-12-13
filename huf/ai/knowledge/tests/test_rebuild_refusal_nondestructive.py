# Track-Item: r8-knowledge-safety
"""A refused rebuild (embedding size != Vector Dimension) must not clear the existing index.

Covers sqlite_vec, pgvector and redis with a mocked embedding model and mocked backends: the point is
the ORDER (probe before clear), which is backend independent.
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge import indexer
from huf.ai.knowledge.ingestion import rebuild_preflight

BACKENDS = ("sqlite_vec", "pgvector", "redis")
CFG = {"model": "gemini/gemini-embedding-001", "dimension": 768, "api_key": "x", "api_base": None}


def _source(kind, dim=768):
	s = MagicMock()
	s.name = f"KS-{kind}"
	s.knowledge_type = kind
	s.vector_dimension = dim
	s.status = "Ready"
	data = {"embedding_model": "gemini-embedding-001", "embedding_dimensions": None}
	s.get.side_effect = lambda k, d=None: data.get(k, d)
	return s


class TestRebuildRefusal(unittest.TestCase):
	def _rebuild(self, kind, returned_len=None, probe_error=None):
		src = _source(kind)
		backend = MagicMock()
		with patch.object(frappe, "get_doc", return_value=src), \
				patch.object(frappe, "cache") as cache, \
				patch.object(frappe.db, "commit"), patch.object(frappe.db, "rollback"), \
				patch.object(frappe.db, "set_value") as set_value, \
				patch.object(frappe.db, "sql"), \
				patch.object(indexer, "get_backend", return_value=lambda: backend), \
				patch.object(indexer, "_build_backend_config", return_value={}), \
				patch.object(indexer, "update_source_stats"), \
				patch.object(indexer, "process_knowledge_input", return_value={"status": "success", "chunks_created": 1}), \
				patch.object(frappe, "get_all", return_value=[]), \
				patch("huf.ai.knowledge.parent_store.delete_parents_for_source"), \
				patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value=CFG), \
				patch("huf.ai.knowledge.embedding.get_embedding",
					side_effect=probe_error or (lambda *a, **k: [0.0] * returned_len)):
			cache.return_value.set.return_value = True
			result = indexer.rebuild_knowledge_index(src.name)
		return result, src, backend, set_value, cache

	def test_mismatch_refused_before_clear_on_every_backend(self):
		for kind in BACKENDS:
			with self.subTest(backend=kind):
				result, src, backend, set_value, cache = self._rebuild(kind, returned_len=3072)
				self.assertEqual(result["status"], "error")
				self.assertTrue(result["refused"])
				self.assertIn("3072", result["error"])
				self.assertIn("768", result["error"])
				backend.clear.assert_not_called()
				backend.initialize.assert_not_called()
				self.assertNotEqual(src.status, "Rebuilding")
				src.save.assert_not_called()  # status/chunk counts untouched
				self.assertEqual(set_value.call_args.args[2], "error_message")
				cache.return_value.delete.assert_called()  # lock released

	def test_unreachable_model_refused_before_clear(self):
		for kind in BACKENDS:
			with self.subTest(backend=kind):
				result, _, backend, _, _ = self._rebuild(kind, probe_error=RuntimeError("503 unavailable"))
				self.assertTrue(result["refused"])
				backend.clear.assert_not_called()

	def test_shared_table_refused_before_status_change_and_clear(self):
		src = _source("pgvector")
		backend = MagicMock()
		backend.check_rebuild_safe.side_effect = frappe.ValidationError("table is shared")
		with patch.object(frappe, "get_doc", return_value=src), \
				patch.object(frappe, "cache") as cache, \
				patch.object(frappe.db, "commit"), patch.object(frappe.db, "rollback"), \
				patch.object(frappe.db, "set_value") as set_value, \
				patch.object(indexer, "get_backend", return_value=lambda: backend), \
				patch.object(indexer, "_build_backend_config", return_value={}), \
				patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value=CFG), \
				patch("huf.ai.knowledge.embedding.get_embedding", return_value=[0.0] * 768):
			cache.return_value.set.return_value = True
			result = indexer.rebuild_knowledge_index(src.name)
		self.assertTrue(result["refused"])
		self.assertIn("table is shared", result["error"])
		backend.clear.assert_not_called()
		src.save.assert_not_called()
		self.assertNotEqual(src.status, "Rebuilding")
		self.assertEqual(set_value.call_args.args[2], "error_message")

	def test_matching_dimension_proceeds_and_clears(self):
		for kind in BACKENDS:
			with self.subTest(backend=kind):
				result, src, backend, _, _ = self._rebuild(kind, returned_len=768)
				self.assertNotIn("refused", result)
				backend.clear.assert_called_once()

	def test_non_vector_source_skips_probe(self):
		src = _source("sqlite_fts")
		self.assertIsNone(rebuild_preflight.dimension_refusal(src))


if __name__ == "__main__":
	unittest.main()
