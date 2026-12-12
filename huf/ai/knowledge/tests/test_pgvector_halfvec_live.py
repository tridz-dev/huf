"""T2: real pgvector with seeded fake embeddings (no LLM). halfvec above 2000 dims, rebuild, shared-table refusal.

Env-gated, skips cleanly when absent. Example (docker pgvector/pgvector:0.8.0-pg17):

    HUF_TEST_PGVECTOR_URL=postgresql://huf:huf@127.0.0.1:55432/huf \\
    bench --site <site> run-tests --module huf.ai.knowledge.tests.test_pgvector_halfvec_live

Tables are unique per run (``huf_t_<random>``) and dropped in addCleanup.
"""

import os
import unittest
import uuid
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

import frappe

from huf.ai.knowledge.testing.conformance import BackendConformance, fake_embedding, load_corpus

URL = os.environ.get("HUF_TEST_PGVECTOR_URL")


def _skip_reason():
	if not URL:
		return "HUF_TEST_PGVECTOR_URL not set"
	try:
		import psycopg2

		from huf.ai.knowledge.backends import pgvector_backend as pb
	except ImportError:
		return "pgvector client libraries not installed"
	return None if pb.PGVECTOR_DEPS_AVAILABLE else "llama-index-vector-stores-postgres not installed"


def _conn_config(table):
	u = urlparse(URL)
	return {
		"connection_mode": "External PostgreSQL", "table_name": table, "host": u.hostname, "port": u.port or 5432,
		"database": u.path.lstrip("/"), "user": u.username, "password": u.password or "", "sslmode": "disable",
		"index_type": "hnsw", "distance_metric": "cosine",
	}


def _sql(statement, **params):
	import psycopg2

	u = urlparse(URL)
	conn = psycopg2.connect(host=u.hostname, port=u.port or 5432, dbname=u.path.lstrip("/"), user=u.username, password=u.password or "")
	conn.autocommit = True
	try:
		with conn.cursor() as cur:
			cur.execute(statement, params or None)
			return cur.fetchall() if cur.description else None
	finally:
		conn.close()


def _table_name():
	return f"huf_t_{uuid.uuid4().hex[:10]}"


def _column_type(table):
	rows = _sql(
		"SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
		"WHERE a.attrelid = to_regclass(%(t)s) AND a.attname = 'embedding' AND NOT a.attisdropped",
		t=f"public.{table}",
	)
	return rows[0][0] if rows else None


def _index_defs(table):
	return [r[0] for r in _sql("SELECT indexdef FROM pg_indexes WHERE tablename = %(t)s", t=table)]


class TestPgvectorConformance(BackendConformance, unittest.TestCase):
	backend_module = "huf.ai.knowledge.backends.pgvector_backend"
	backend_class = "PGVectorBackend"
	expected = {  # noqa: RUF012
		"equality_filter": True, "unknown_filter": "empty", "get_chunks": True,
		"delete_idempotent": True, "score_descending": True,
	}
	known_failures = {  # noqa: RUF012
		"readd_idempotent": (
			"pgvector inserts a second row for an existing chunk_id instead of replacing it; "
			"the indexer deletes by input before re-adding, so only direct add_chunks callers see it"
		),
	}

	@classmethod
	def setUpClass(cls):
		cls.skip_reason = _skip_reason()
		super().setUpClass()

	def setUp(self):
		from huf.ai.knowledge.backends import pgvector_backend as pb

		# The shared harness patches get_files_path in the backend module; pgvector has none.
		if not hasattr(pb, "get_files_path"):
			pb.get_files_path = lambda *a, **k: ""
			self.addCleanup(delattr, pb, "get_files_path")
		# A fresh table per test: the cases assume an empty store.
		table = _table_name()
		self.backend_config = _conn_config(table)
		self.addCleanup(_sql, f'DROP TABLE IF EXISTS "data_{table}"')
		super().setUp()


@unittest.skipIf(_skip_reason(), _skip_reason() or "")
class TestPgvectorHalfvec(unittest.TestCase):
	def setUp(self):
		from huf.ai.knowledge.backends.pgvector_backend import PGVectorBackend

		self.cls = PGVectorBackend
		self.table = _table_name()
		self.addCleanup(self._drop)
		self.dim = 3072
		for p in (
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "fake"}),
			patch("huf.ai.knowledge.embedding.get_embeddings", side_effect=lambda texts, **_k: [fake_embedding(x, self.dim) for x in texts]),
			patch("huf.ai.knowledge.embedding.get_embedding", side_effect=lambda text, **_k: fake_embedding(text, self.dim)),
			patch.object(frappe, "logger", MagicMock()),
			patch.object(frappe.local, "site", "live.local", create=True),
		):
			p.start()
			self.addCleanup(p.stop)
		self.chunks = load_corpus()["chunks"]

	def _drop(self):
		for name in (self.table, f"data_{self.table}"):
			_sql(f'DROP TABLE IF EXISTS "{name}"')

	def _stored_table(self):
		return f"data_{self.table}"

	def _backend(self, dim, source="Live A", table=None):
		self.dim = dim
		b = self.cls()
		b.initialize(source, {**_conn_config(table or self.table), "vector_dimension": dim, "embedding_model": "fake"})
		return b

	def _load(self, b):
		b.add_chunks([dict(c) for c in self.chunks])

	def test_3072_creates_halfvec_with_halfvec_index_and_finds_nearest(self):
		b = self._backend(3072)
		self._load(b)
		self.assertEqual(_column_type(self._stored_table()), "halfvec(3072)")
		self.assertTrue(any("halfvec_cosine_ops" in d for d in _index_defs(self._stored_table())))
		q = load_corpus()["queries"][0]
		self.assertEqual(b.search(q["query"], top_k=3)[0].chunk_id, q["expected"][0])

	def test_2000_stays_vector_and_is_indexed(self):
		b = self._backend(2000)
		self._load(b)
		self.assertEqual(_column_type(self._stored_table()), "vector(2000)")
		self.assertTrue(any("vector_cosine_ops" in d for d in _index_defs(self._stored_table())))

	def test_2001_uses_halfvec(self):
		self._load(self._backend(2001))
		self.assertEqual(_column_type(self._stored_table()), "halfvec(2001)")

	def test_rebuild_3072_to_768_when_only_this_source_is_stored(self):
		b = self._backend(3072)
		self._load(b)
		smaller = self._backend(768)
		smaller.clear()
		self.assertEqual(smaller.get_stats()["chunk_count"], 0)
		self._load(smaller)  # the new table is created on first write
		self.assertEqual(_column_type(self._stored_table()), "vector(768)")
		q = load_corpus()["queries"][0]
		self.assertEqual(smaller.search(q["query"], top_k=3)[0].chunk_id, q["expected"][0])

	def test_rebuild_768_to_3072_switches_to_halfvec(self):
		self._load(self._backend(768))
		big = self._backend(3072)
		big.clear()
		self._load(big)
		self.assertEqual(_column_type(self._stored_table()), "halfvec(3072)")

	def test_shared_table_refuses_dimension_change_and_keeps_other_rows(self):
		other = self._backend(3072, source="Live B")
		self._load(other)
		smaller = self._backend(768, source="Live A")
		with self.assertRaises(frappe.ValidationError):
			smaller.clear()
		self.assertEqual(_column_type(self._stored_table()), "halfvec(3072)")
		self.assertEqual(other.get_stats()["chunk_count"], len(self.chunks))

	def test_two_sources_are_isolated_on_one_table(self):
		a, b = self._backend(3072, "Live A"), self._backend(3072, "Live B")
		self._load(a)
		self.assertEqual(b.get_stats()["chunk_count"], 0)
		self.assertEqual(b.search("leave policy", top_k=5), [])


if __name__ == "__main__":
	unittest.main()
