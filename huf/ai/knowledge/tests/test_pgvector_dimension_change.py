"""pgvector: a changed vector_dimension rebuilds the table; the error is not shown as a rate limit."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.backends.pgvector_backend import PGVectorBackend
from huf.ai.knowledge.library.reasons import friendly_reason, search_reason

RAW = "(psycopg.errors.DataException) expected 768 dimensions, not 3072 [SQL: INSERT ... 429 quota]"


class TestPgvectorDimensionReason(unittest.TestCase):
	def test_dimension_error_is_not_rate_limited(self):
		for text in (friendly_reason(RAW, source=True), search_reason(RAW)):
			self.assertNotIn("Rate limited", text)
			self.assertIn("3072", text)
			self.assertIn("768", text)


class TestPgvectorRebuild(unittest.TestCase):
	def _backend(self, live, remaining, dim=3072):
		b = PGVectorBackend()
		b.table_name, b.dimension, b._initialized = "t", dim, True
		patches = [
			patch.object(PGVectorBackend, "_existing_table_dimension", return_value=live),
			patch.object(PGVectorBackend, "_get_sqlalchemy_url", return_value="postgresql://x"),
			patch.object(PGVectorBackend, "_create_vector_store", return_value="new"),
			patch("llama_index.core.StorageContext.from_defaults", return_value="ctx"),
		]
		engine = MagicMock()
		conn = engine.begin.return_value.__enter__.return_value
		conn.execute.return_value.scalar.return_value = remaining
		patches.append(patch("huf.ai.knowledge.backends.pgvector_backend.create_engine", return_value=engine))
		for p in patches:
			p.start()
			self.addCleanup(p.stop)
		return b, conn

	def test_drops_and_recreates_when_dimension_differs_and_table_empty(self):
		b, conn = self._backend(live=768, remaining=0)
		b._rebuild_table_if_dimension_changed()
		sql = [str(c.args[0]) for c in conn.execute.call_args_list]
		self.assertTrue(any("DROP TABLE" in s for s in sql))
		self.assertEqual(b.vector_store, "new")

	def test_same_dimension_keeps_table(self):
		b, conn = self._backend(live=3072, remaining=0)
		b._rebuild_table_if_dimension_changed()
		conn.execute.assert_not_called()

	def test_shared_table_is_not_dropped(self):
		b, conn = self._backend(live=768, remaining=5)
		with self.assertRaises(frappe.ValidationError):
			b._rebuild_table_if_dimension_changed()
		self.assertFalse(any("DROP" in str(c.args[0]) for c in conn.execute.call_args_list))


class TestPgvectorPreflightIsNonDestructive(TestPgvectorRebuild):
	"""R7: a refused dimension change must be detected before this source's rows are deleted."""

	def _preflight(self, live, total, own, dim=3072, embedding_dim=None):
		b, conn = self._backend(live=live, remaining=total)
		with patch.object(PGVectorBackend, "_count_by_filters", return_value=(own, 1)):
			b.check_rebuild_safe(embedding_dim)
		return b, conn

	def test_shared_table_refused_without_any_write(self):
		b, conn = self._backend(live=768, remaining=7)
		with patch.object(PGVectorBackend, "_count_by_filters", return_value=(2, 1)):
			with self.assertRaises(frappe.ValidationError):
				b.check_rebuild_safe(None)
		sql = " ".join(str(c.args[0]) for c in conn.execute.call_args_list)
		self.assertNotIn("DROP", sql)
		self.assertNotIn("DELETE", sql)

	def test_own_rows_only_is_allowed(self):
		self._preflight(live=768, total=2, own=2)

	def test_same_dimension_is_allowed(self):
		self._preflight(live=3072, total=9, own=1)

	def test_wrong_embedding_size_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._preflight(live=3072, total=0, own=0, embedding_dim=1536)


class TestRebuildPreflightOrder(unittest.TestCase):
	def test_refusal_happens_before_clear(self):
		from huf.ai.knowledge import indexer

		source = MagicMock(total_chunks=4, vector_dimension=3072)
		source.name = "ks"
		backend = MagicMock()
		backend.check_rebuild_safe.side_effect = frappe.ValidationError("shared")
		with patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}), patch(
			"huf.ai.knowledge.embedding.get_embeddings", return_value=[[0.0] * 3072]
		):
			with self.assertRaises(frappe.ValidationError):
				indexer._preflight_rebuild(source, backend)
		backend.check_rebuild_safe.assert_called_once_with(3072)
		backend.clear.assert_not_called()

	def test_failed_embedding_probe_stops_before_clear(self):
		from huf.ai.knowledge import indexer

		source = MagicMock(total_chunks=4, vector_dimension=3072)
		backend = MagicMock()
		with patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}), patch(
			"huf.ai.knowledge.embedding.get_embeddings", side_effect=RuntimeError("quota exhausted")
		):
			with self.assertRaises(RuntimeError):
				indexer._preflight_rebuild(source, backend)
		backend.clear.assert_not_called()

	def test_empty_source_skips_probe(self):
		from huf.ai.knowledge import indexer

		backend = MagicMock()
		indexer._preflight_rebuild(MagicMock(total_chunks=0), backend)
		backend.check_rebuild_safe.assert_not_called()
