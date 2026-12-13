"""C6: rebuild after a vector_dimension change must recreate chunks_vec."""

import tempfile
import unittest
from unittest.mock import patch

from huf.ai.knowledge.backends.sqlite_vec_backend import SQLiteVecBackend, check_sqlite_vec_available


@unittest.skipUnless(check_sqlite_vec_available(), "sqlite-vec not available")
class TestSqliteVecDimensionChange(unittest.TestCase):
	def test_clear_recreates_vec_table_with_new_dimension(self):
		with tempfile.TemporaryDirectory() as tmp, patch(
			"huf.ai.knowledge.backends.sqlite_vec_backend.get_files_path", return_value=tmp
		):
			b = SQLiteVecBackend()
			b.initialize("dimtest", {"vector_dimension": 4})
			b2 = SQLiteVecBackend()
			b2.initialize("dimtest", {"vector_dimension": 6})
			b2.clear()
			with b2._get_connection() as conn:
				conn.execute("INSERT INTO chunks_vec(rowid, embedding) VALUES (1, ?)", ("[1,2,3,4,5,6]",))
				self.assertEqual(conn.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0], 1)


@unittest.skipUnless(check_sqlite_vec_available(), "sqlite-vec not available")
class TestSqliteVecRefusalKeepsData(unittest.TestCase):
	def test_wrong_embedding_size_is_refused_and_data_kept(self):
		import frappe

		with tempfile.TemporaryDirectory() as tmp, patch(
			"huf.ai.knowledge.backends.sqlite_vec_backend.get_files_path", return_value=tmp
		):
			b = SQLiteVecBackend()
			b.initialize("keep", {"vector_dimension": 4})
			with b._get_connection() as conn:
				conn.execute("INSERT INTO chunks_vec(rowid, embedding) VALUES (1, ?)", ("[1,2,3,4]",))
			with self.assertRaises(frappe.ValidationError):
				b.check_rebuild_safe(6)
			b.check_rebuild_safe(4)
			with b._get_connection() as conn:
				self.assertEqual(conn.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0], 1)
