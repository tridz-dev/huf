"""Both sqlite-vec backends must actually load the extension on a stock connection (Track-Item: STUB-E2E).

``sqlite_vec.load`` does not enable extension loading itself, so a plain ``sqlite3.connect`` failed with
"not authorized" until the backends enabled it around the load.
"""

import sqlite3
import unittest

from huf.ai.knowledge.backends.sqlite_hybrid import SQLiteHybridBackend
from huf.ai.knowledge.backends.sqlite_vec_backend import SQLiteVecBackend, check_sqlite_vec_available


@unittest.skipUnless(check_sqlite_vec_available(), "sqlite-vec cannot be loaded in this environment")
class TestSqliteVecLoad(unittest.TestCase):
	def _check(self, backend_cls):
		conn = sqlite3.connect(":memory:")
		try:
			backend_cls()._load_sqlite_vec(conn)
			self.assertTrue(conn.execute("select vec_version()").fetchone()[0])
			with self.assertRaises(sqlite3.OperationalError):  # loading is switched off again afterwards
				conn.load_extension("nonexistent")
		finally:
			conn.close()

	def test_sqlite_vec_backend(self):
		self._check(SQLiteVecBackend)

	def test_sqlite_hybrid_backend(self):
		self._check(SQLiteHybridBackend)
