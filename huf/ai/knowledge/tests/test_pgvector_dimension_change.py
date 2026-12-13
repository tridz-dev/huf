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
		self.assertTrue(b._dimension_rebuild_needed())
		b._rebuild_table()
		sql = [str(c.args[0]) for c in conn.execute.call_args_list]
		self.assertTrue(any("LOCK TABLE" in s for s in sql))
		self.assertTrue(any("DROP TABLE" in s for s in sql))
		self.assertEqual(b.vector_store, "new")

	def test_same_dimension_keeps_table(self):
		b, conn = self._backend(live=3072, remaining=0)
		self.assertFalse(b._dimension_rebuild_needed())
		conn.execute.assert_not_called()

	def test_shared_table_is_refused(self):
		b, conn = self._backend(live=768, remaining=5)
		with self.assertRaises(frappe.ValidationError):
			b._dimension_rebuild_needed()
		self.assertFalse(any("DROP" in str(c.args[0]) for c in conn.execute.call_args_list))

	def test_check_rebuild_safe_refuses_a_shared_table_and_changes_nothing(self):
		b, conn = self._backend(live=768, remaining=5)
		with self.assertRaises(frappe.ValidationError):
			b.check_rebuild_safe()
		self.assertFalse(any("DROP" in str(c.args[0]) for c in conn.execute.call_args_list))

	def test_check_rebuild_safe_passes_an_unshared_table(self):
		b, _conn = self._backend(live=768, remaining=0)
		b.check_rebuild_safe()

	def test_clear_refuses_a_shared_table_before_deleting_this_sources_rows(self):
		b, _conn = self._backend(live=768, remaining=5)
		b.vector_store = MagicMock()
		with self.assertRaises(frappe.ValidationError):
			b.clear()
		b.vector_store.delete_nodes.assert_not_called()

	def test_table_name_is_lowercased_like_llama_index(self):
		b, _conn = self._backend(live=None, remaining=0)
		b.table_name = "MixedCase"
		self.assertEqual(b._get_sql_table_name(), "data_mixedcase")

	def test_engines_are_disposed(self):
		b, _conn = self._backend(live=768, remaining=0)
		b._dimension_rebuild_needed()
		b._rebuild_table()
		from huf.ai.knowledge.backends import pgvector_backend as pb

		self.assertGreaterEqual(pb.create_engine.return_value.dispose.call_count, 2)
