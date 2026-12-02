# ruff: noqa: RUF012, BLE001
"""Run the shared conformance suite against every backend runnable offline.

Run with: python -m unittest huf.ai.knowledge.tests.test_backend_conformance -v
Server-backed backends (pinecone, weaviate, pgvector, redis, chroma server) are
skipped unless the matching HUF_CONFORMANCE_<NAME>=1 env var is set and the
subclass is extended with real connection config (follow-up).
"""

import unittest

from huf.ai.knowledge.testing.conformance import BackendConformance


def _sqlite_vec_ok() -> bool:
	try:
		try:
			import pysqlite3 as sqlite3
		except ImportError:
			import sqlite3
		import sqlite_vec

		conn = sqlite3.connect(":memory:")
		try:
			conn.enable_load_extension(True)
			sqlite_vec.load(conn)
			return True
		finally:
			conn.close()
	except Exception:
		return False


def _faiss_ok() -> bool:
	try:
		from huf.ai.knowledge.backends.faiss_backend import FAISS_DEPS_AVAILABLE
		from huf.ai.knowledge.backends.llamaindex_base import LLAMAINDEX_AVAILABLE

		return bool(LLAMAINDEX_AVAILABLE and FAISS_DEPS_AVAILABLE)
	except Exception:
		return False


class TestSQLiteFTSConformance(BackendConformance, unittest.TestCase):
	backend_module = "huf.ai.knowledge.backends.sqlite_fts"
	backend_class = "SQLiteFTSBackend"
	expected = {
		"equality_filter": True,
		"unknown_filter": "empty",
		"get_chunks": True,
		"delete_idempotent": True,
		"score_descending": True,
	}


class TestSQLiteVecConformance(BackendConformance, unittest.TestCase):
	backend_module = "huf.ai.knowledge.backends.sqlite_vec_backend"
	backend_class = "SQLiteVecBackend"
	skip_reason = None if _sqlite_vec_ok() else "sqlite-vec loadable extension unavailable"
	expected = {
		"equality_filter": True,
		"unknown_filter": "empty",
		"get_chunks": True,
		"delete_idempotent": True,
		"score_descending": True,
	}


class TestSQLiteHybridConformance(BackendConformance, unittest.TestCase):
	backend_module = "huf.ai.knowledge.backends.sqlite_hybrid"
	backend_class = "SQLiteHybridBackend"
	skip_reason = None if _sqlite_vec_ok() else "sqlite-vec loadable extension unavailable"
	expected = {
		"equality_filter": True,
		"unknown_filter": "empty",
		"get_chunks": True,
		"delete_idempotent": True,
		"score_descending": True,
	}


class TestFaissConformance(BackendConformance, unittest.TestCase):
	backend_module = "huf.ai.knowledge.backends.faiss_backend"
	backend_class = "FaissBackend"
	skip_reason = None if _faiss_ok() else "faiss / llama-index faiss store unavailable"
	expected = {
		"equality_filter": False,  # FAISS has no metadata filtering; filters now raise (T02-PR3)
		"unknown_filter": "error",
		"get_chunks": True,
		"delete_idempotent": True,
		"score_descending": True,
	}
	known_failures = {
		"readd_idempotent": (
			"FAISS appends a new vector for an existing chunk_id instead of replacing it "
			"(latent backend bug, follow-up)"
		),
	}

	def test_filters_fail_loudly_by_default(self):
		from huf.ai.knowledge.filters import UnsupportedFilterError

		backend = self.loaded_backend()
		with self.assertRaises(UnsupportedFilterError):
			backend.search("policy", top_k=50, filters={"department": "finance"})

	def test_warn_ignore_legacy_mode_still_ignores(self):
		from unittest.mock import patch

		import frappe

		backend = self.loaded_backend()
		with patch.object(frappe, "conf", {"knowledge_filter_unsupported_mode": "warn_ignore"}):
			results = backend.search("policy", top_k=50, filters={"department": "finance"})
		self.assertGreater(len({(r.metadata or {}).get("department") for r in results}), 1)


if __name__ == "__main__":
	unittest.main()
