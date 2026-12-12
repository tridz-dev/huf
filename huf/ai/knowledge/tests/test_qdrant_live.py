"""T2: real Qdrant with seeded fake embeddings (no LLM): conformance, paging, tenant isolation, auth, dimension.

Env-gated, skips cleanly when absent:

    HUF_TEST_QDRANT_URL=http://127.0.0.1:6333                      # docker qdrant/qdrant:v1.14.1
    HUF_TEST_QDRANT_AUTH_URL=http://127.0.0.1:6334                 # same image with QDRANT__SERVICE__API_KEY set
    HUF_TEST_QDRANT_API_KEY=<that key>
    bench --site <site> run-tests --module huf.ai.knowledge.tests.test_qdrant_live

Collections are unique per run (``huf_t_<random>``) and deleted in addCleanup.
"""

import os
import unittest
import uuid
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.testing.conformance import DIMENSION, BackendConformance, fake_embedding, load_corpus

URL = os.environ.get("HUF_TEST_QDRANT_URL")
AUTH_URL = os.environ.get("HUF_TEST_QDRANT_AUTH_URL")
API_KEY = os.environ.get("HUF_TEST_QDRANT_API_KEY")
MODULE = "huf.ai.knowledge.backends.qdrant_backend"


def _skip_reason(url=URL):
	if not url:
		return "HUF_TEST_QDRANT_URL not set"
	try:
		import llama_index.vector_stores.qdrant
		import qdrant_client
	except ImportError:
		return "qdrant client libraries not installed"
	return None


def _name():
	return f"huf_t_{uuid.uuid4().hex[:10]}"


def _drop(name, url=URL, key=None):
	import qdrant_client

	try:
		qdrant_client.QdrantClient(url=url, api_key=key).delete_collection(name)
	except Exception:  # noqa: BLE001, S110 - best effort cleanup
		pass


class TestQdrantConformance(BackendConformance, unittest.TestCase):
	backend_module = MODULE
	backend_class = "QdrantBackend"
	expected = {  # noqa: RUF012
		"equality_filter": True, "unknown_filter": "empty", "get_chunks": True,
		"delete_idempotent": True, "score_descending": True,
	}

	@classmethod
	def setUpClass(cls):
		cls.skip_reason = _skip_reason()
		super().setUpClass()

	def setUp(self):
		from huf.ai.knowledge.backends import qdrant_backend as qb

		if not hasattr(qb, "get_files_path"):  # the harness patches it; Qdrant has no local files
			qb.get_files_path = lambda *a, **k: ""
			self.addCleanup(delattr, qb, "get_files_path")
		name = _name()
		self.backend_config = {"qdrant_url": URL, "qdrant_collection": name}
		self.addCleanup(_drop, name)
		super().setUp()


@unittest.skipIf(_skip_reason(), _skip_reason() or "")
class TestQdrantLive(unittest.TestCase):
	dim = 16

	def setUp(self):
		from huf.ai.knowledge.backends.qdrant_backend import QdrantBackend

		self.cls = QdrantBackend
		self.collection = _name()
		self.addCleanup(_drop, self.collection)
		for p in (
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "fake"}),
			patch("huf.ai.knowledge.embedding.get_embeddings", side_effect=lambda texts, **_k: [fake_embedding(x, self.dim) for x in texts]),
			patch("huf.ai.knowledge.embedding.get_embedding", side_effect=lambda text, **_k: fake_embedding(text, self.dim)),
			patch.object(frappe, "logger", MagicMock()),
			patch.object(frappe.local, "site", "live-a.local", create=True),
		):
			p.start()
			self.addCleanup(p.stop)

	def _backend(self, source="Live A", site="live-a.local", dim=None, url=None, key=None, collection=None):
		frappe.local.site = site
		b = self.cls()
		cfg = {"qdrant_url": url or URL, "qdrant_collection": collection or self.collection, "vector_dimension": dim or self.dim, "embedding_model": "fake"}
		if key:
			cfg["qdrant_api_key"] = key
		b.initialize(source, cfg)
		return b

	@staticmethod
	def _chunks(prefix, n, input_id="in-1"):
		return [
			{"chunk_id": f"{prefix}-{i}", "input_id": input_id, "input_type": "Text", "source_title": "T",
			 "chunk_index": i, "text": f"alpha beta {prefix} token{i}"}
			for i in range(n)
		]

	def test_many_chunks_are_all_stored_counted_and_cleared(self):
		b = self._backend()
		self.assertEqual(b.add_chunks(self._chunks("m", 250)), 250)
		self.assertEqual(b.get_stats()["chunk_count"], 250)
		self.assertEqual(b.delete_chunks("in-1"), 250)
		self.assertEqual(b.get_stats()["chunk_count"], 0)

	def test_clear_pages_past_one_batch(self):
		b = self._backend()
		b.add_chunks(self._chunks("c", 230))
		b.clear()
		self.assertEqual(b.get_stats()["chunk_count"], 0)

	def test_two_sites_two_sources_never_see_each_other(self):
		combos = [("Src1", "live-a.local"), ("Src2", "live-a.local"), ("Src1", "live-b.local"), ("Src2", "live-b.local")]
		backends = {}
		for i, (src, site) in enumerate(combos):
			backends[(src, site)] = b = self._backend(src, site)
			b.add_chunks(self._chunks(f"s{i}", 3, input_id=f"in-{i}"))
		for i, key in enumerate(combos):
			frappe.local.site = key[1]
			ids = {r.chunk_id for r in backends[key].search("alpha beta", top_k=50)}
			self.assertEqual(ids, {f"s{i}-{n}" for n in range(3)}, key)
		frappe.local.site = "live-a.local"
		backends[("Src1", "live-a.local")].clear()
		for key in combos[1:]:
			frappe.local.site = key[1]
			self.assertEqual(backends[key].get_stats()["chunk_count"], 3, key)

	def test_delete_input_then_search_is_empty(self):
		b = self._backend()
		b.add_chunks(self._chunks("d", 4, input_id="gone"))
		self.assertEqual(b.delete_chunks("gone"), 4)
		self.assertEqual(b.search("alpha beta", top_k=5), [])
		self.assertEqual(b.delete_chunks("gone"), 0)

	def test_dimension_mismatch_on_existing_collection_is_refused(self):
		self._backend(dim=16)
		with self.assertRaises(frappe.ValidationError):
			self._backend(dim=32)

	def test_probe_collection_is_removed_and_foreign_one_is_kept(self):
		import qdrant_client

		client = qdrant_client.QdrantClient(url=URL)
		probe = _name()
		self.addCleanup(_drop, probe)
		b = self._backend(collection=probe)
		self.assertTrue(client.collection_exists(probe))
		b.discard_created_collection()
		self.assertFalse(client.collection_exists(probe))
		self._backend(collection=probe)  # created by "someone else"
		again = self._backend(collection=probe)  # attaches to the existing collection
		again.discard_created_collection()
		self.assertTrue(client.collection_exists(probe))


@unittest.skipIf(_skip_reason(AUTH_URL) or not API_KEY, "HUF_TEST_QDRANT_AUTH_URL/HUF_TEST_QDRANT_API_KEY not set")
class TestQdrantApiKey(unittest.TestCase):
	def setUp(self):
		from huf.ai.knowledge.backends.qdrant_backend import QdrantBackend

		self.cls = QdrantBackend
		self.name = _name()
		self.addCleanup(_drop, self.name, AUTH_URL, API_KEY)
		for p in (patch.object(frappe, "logger", MagicMock()), patch.object(frappe.local, "site", "auth.local", create=True)):
			p.start()
			self.addCleanup(p.stop)

	def _init(self, key):
		b = self.cls()
		cfg = {"qdrant_url": AUTH_URL, "qdrant_collection": self.name, "vector_dimension": DIMENSION}
		if key:
			cfg["qdrant_api_key"] = key
		b.initialize("Auth", cfg)
		return b

	def test_right_key_works_and_is_never_in_stats(self):
		stats = self._init(API_KEY).get_stats()
		self.assertNotIn(API_KEY, str(stats))
		self.assertEqual(stats["chunk_count"], 0)

	def test_missing_or_wrong_key_fails_without_leaking_it(self):
		for key in ("", "wrong-key-xyz"):
			with self.subTest(key=key), self.assertRaises(Exception) as ctx:
				self._init(key)
			self.assertNotIn(API_KEY, str(ctx.exception))


if __name__ == "__main__":
	unittest.main()
