"""Live integration tests for the Elasticsearch / OpenSearch backends.

Env-gated: each class is skipped unless its service URL is set, e.g. with
``docker compose -f docker/compose.search-engines.yml up -d`` and::

    HUF_TEST_ELASTICSEARCH_URL=http://127.0.0.1:9200 \\
    HUF_TEST_OPENSEARCH_URL=http://127.0.0.1:9201 \\
    bench --site <site> run-tests --module huf.ai.knowledge.tests.test_search_engine_live

Covers the shared PR1 conformance suite, tenant isolation (two sources and two
sites sharing one index), typed filters against a real cluster, and the hybrid
acceptance criterion (hybrid returns a document a pure-vector query misses).
"""

import os
import unittest
import uuid
from unittest.mock import patch

import frappe

from huf.ai.knowledge.filters import FilterSpec
from huf.ai.knowledge.testing.conformance import BackendConformance, fake_embedding

ES_URL = os.environ.get("HUF_TEST_ELASTICSEARCH_URL")
OS_URL = os.environ.get("HUF_TEST_OPENSEARCH_URL")
EXPECTED = {
	"equality_filter": True,
	"unknown_filter": "empty",
	"get_chunks": True,
	"delete_idempotent": True,
	"score_descending": True,
}

ENGINES = {
	"elasticsearch": (
		ES_URL,
		"huf.ai.knowledge.backends.elasticsearch_backend",
		"ElasticsearchBackend",
	),
	"opensearch": (OS_URL, "huf.ai.knowledge.backends.opensearch_backend", "OpenSearchBackend"),
}


def _skip(prefix):
	url, module, _cls = ENGINES[prefix]
	if not url:
		return f"HUF_TEST_{prefix.upper()}_URL not set"
	try:
		__import__(module)
		mod = __import__(module, fromlist=["x"])
		if not (getattr(mod, "ES_DEPS_AVAILABLE", None) or getattr(mod, "OS_DEPS_AVAILABLE", None)):
			return f"{prefix} client not installed"
	except ImportError:
		return f"{prefix} client not installed"
	return None


def _drop_indices(prefix, pattern):
	import importlib

	url, module, cls = ENGINES[prefix]
	backend = getattr(importlib.import_module(module), cls)()
	backend.config = {f"{prefix}_url": url}
	backend.url, backend.verify_tls, backend.auth, backend.cloud_id, backend.ca_certs = (
		url,
		True,
		"none",
		"",
		"",
	)
	client = backend._create_client()
	try:
		# Wildcard deletes are refused by default (destructive_requires_name): resolve names first.
		names = list(client.indices.get(index=pattern, ignore_unavailable=True, allow_no_indices=True))
		for name in names:
			client.indices.delete(index=name, ignore_unavailable=True)
	except Exception:
		pass


class _LiveConformance(BackendConformance):
	prefix = ""
	expected = EXPECTED

	@classmethod
	def setUpClass(cls):
		cls.backend_module = ENGINES[cls.prefix][1]
		cls.backend_class = ENGINES[cls.prefix][2]
		cls.backend_config = {f"{cls.prefix}_url": ENGINES[cls.prefix][0]}
		cls.skip_reason = _skip(cls.prefix)
		super().setUpClass()

	def setUp(self):
		super().setUp()
		_drop_indices(self.prefix, "huf_conformance_site_*")
		self.addCleanup(_drop_indices, self.prefix, "huf_conformance_site_*")

	def test_hybrid_returns_document_vector_misses(self):
		"""Acceptance: lexical leg surfaces an exact-term chunk the vector leg ranks below top-k."""
		backend = self.loaded_backend()
		rare = {
			"chunk_id": "rare-0",
			"input_id": "rare",
			"input_type": "Text",
			"source_title": "Rare",
			"chunk_index": 0,
			"text": "xylophonic quasar manifest",
		}
		backend.add_chunks([rare])
		# Query embedding is pinned to an unrelated chunk (a semantic miss for the rare term).
		pinned = fake_embedding("leave policy vacation days")
		query = "xylophonic"
		with patch("huf.ai.knowledge.embedding.get_embedding", return_value=pinned):
			backend.search_mode = "vector"
			vector_ids = [r.chunk_id for r in backend.search(query, top_k=2)]
			backend.search_mode = "hybrid"
			hybrid = backend.search(query, top_k=5)
		self.assertNotIn("rare-0", vector_ids)
		self.assertIn("rare-0", [r.chunk_id for r in hybrid])
		self.assertTrue(backend.supports_hybrid_search())
		scores = [r.score for r in hybrid]
		self.assertEqual(scores, sorted(scores, reverse=True))
		backend.search_mode = "lexical"
		with patch("huf.ai.knowledge.embedding.get_embedding", return_value=pinned):
			self.assertEqual([r.chunk_id for r in backend.search(query, top_k=3)], ["rare-0"])

	def test_typed_filters_live(self):
		backend = self.loaded_backend()
		hr_or_it = backend.search(
			"policy",
			top_k=50,
			filters={
				"or": [
					{"field": "department", "op": "eq", "value": "hr"},
					{"field": "department", "op": "eq", "value": "it"},
				]
			},
		)
		self.assertTrue(hr_or_it)
		self.assertLessEqual({(r.metadata or {}).get("department") for r in hr_or_it}, {"hr", "it"})
		ranged = backend.search("policy", top_k=50, filters={"field": "year", "op": "gte", "value": 2025})
		self.assertTrue(all(r.metadata["year"] >= 2025 for r in ranged))
		not_hr = backend.search(
			"policy", top_k=50, filters={"not": {"field": "department", "op": "eq", "value": "hr"}}
		)
		self.assertTrue(not_hr)
		self.assertNotIn("hr", {(r.metadata or {}).get("department") for r in not_hr})
		nin = backend.search(
			"policy", top_k=50, filters={"field": "department", "op": "nin", "value": ["hr", "it"]}
		)
		self.assertFalse({"hr", "it"} & {(r.metadata or {}).get("department") for r in nin})

	def test_unsupported_filter_raises(self):
		from huf.ai.knowledge.filters import UnsupportedFilterError

		backend = self.loaded_backend()
		with self.assertRaises(UnsupportedFilterError):
			backend.search("policy", filters={"field": "department", "op": "contains", "value": "h"})

	def test_connection_and_health(self):
		backend = self.make_backend()
		self.assertEqual(backend.test_connection(), (True, "Connected"))
		self.assertTrue(backend.health_check()[0])

	def test_bad_server_masks_secret(self):
		backend = self.make_backend()
		backend.client = None
		backend.url = "http://127.0.0.1:1"
		backend.password = "s3cret"
		ok, msg = backend.test_connection()
		self.assertFalse(ok)
		self.assertNotIn("s3cret", msg)


class _LiveIsolation:
	"""Two sources and two sites sharing ONE index must never see each other."""

	prefix = ""

	@classmethod
	def setUpClass(cls):
		reason = _skip(cls.prefix)
		if reason:
			raise unittest.SkipTest(reason)

	def setUp(self):
		import importlib

		_url, module, cls = ENGINES[self.prefix]
		self.cls = getattr(importlib.import_module(module), cls)
		self.index = f"huf_iso_{uuid.uuid4().hex[:8]}"
		for p in (
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "fake"}),
			patch(
				"huf.ai.knowledge.embedding.get_embeddings",
				side_effect=lambda texts, **k: [fake_embedding(t) for t in texts],
			),
			patch(
				"huf.ai.knowledge.embedding.get_embedding", side_effect=lambda text, **k: fake_embedding(text)
			),
		):
			p.start()
			self.addCleanup(p.stop)
		self.addCleanup(_drop_indices, self.prefix, self.index)
		self._saved_site = getattr(frappe.local, "site", None)
		self.addCleanup(setattr, frappe.local, "site", self._saved_site)

	def _make(self, site, source, dim=64):
		frappe.local.site = site
		b = self.cls()
		b.initialize(
			source,
			{
				f"{self.prefix}_url": ENGINES[self.prefix][0],
				f"{self.prefix}_index": self.index,
				"vector_dimension": dim,
			},
		)
		b._site = site
		return b

	def _call(self, backend, fn, *a, **k):
		frappe.local.site = backend._site
		return fn(*a, **k)

	def _chunks(self, input_id, text):
		return [
			{
				"chunk_id": f"{input_id}-0",
				"input_id": input_id,
				"input_type": "Text",
				"text": text,
				"source_title": "t",
				"chunk_index": 0,
			}
		]

	def test_sources_and_sites_isolated(self):
		a1, a2, b1 = self._make("site1", "SrcA"), self._make("site1", "SrcB"), self._make("site2", "SrcA")
		for b, i in ((a1, "i1"), (a2, "i2"), (b1, "i3")):
			self._call(b, b.add_chunks, self._chunks(i, "alpha refund policy"))
		for mode in ("vector", "lexical", "hybrid"):
			for backend, own in ((a1, "i1"), (a2, "i2"), (b1, "i3")):
				backend.search_mode = mode
				res = self._call(backend, backend.search, "alpha refund policy", top_k=10)
				self.assertEqual({r.source for r in res}, {own}, mode)
		for backend in (a1, a2, b1):
			self.assertEqual(self._call(backend, backend.get_stats)["chunk_count"], 1)

	def test_delete_clear_and_filters_do_not_cross_tenants(self):
		a1, b1 = self._make("site1", "SrcA"), self._make("site2", "SrcA")
		self._call(a1, a1.add_chunks, self._chunks("same", "beta text"))
		self._call(b1, b1.add_chunks, self._chunks("same", "beta text"))
		self.assertEqual(self._call(a1, a1.delete_chunks, "same"), 1)
		self.assertEqual(self._call(b1, b1.get_stats)["chunk_count"], 1)
		self.assertEqual(self._call(b1, b1.get_chunks, "same")[1], 1)
		self._call(a1, a1.clear)
		self.assertEqual(self._call(b1, b1.get_stats)["chunk_count"], 1)
		# user filters cannot widen the scope
		self._call(a1, a1.add_chunks, self._chunks("i9", "gamma"))
		self.assertEqual(self._call(a1, a1.search, "gamma", top_k=10, filters={"site_name": "site2"}), [])
		hostile = {
			"or": [
				{"field": "site_name", "op": "eq", "value": "site2"},
				{"field": "input_id", "op": "eq", "value": "same"},
			]
		}
		self.assertEqual(self._call(a1, a1.search, "beta text", top_k=10, filters=hostile), [])
		self.assertEqual(
			self._call(a1, a1.search_with_filter, "beta text", 10, FilterSpec.parse(hostile)), []
		)

	def test_readd_is_idempotent_and_clear_scoped(self):
		a1 = self._make("site1", "SrcA")
		for _ in range(2):
			self._call(a1, a1.add_chunks, self._chunks("i1", "delta"))
		self.assertEqual(self._call(a1, a1.get_stats)["chunk_count"], 1)

	def test_dimension_mismatch_rejected(self):
		self._make("site1", "SrcA")
		with self.assertRaises(frappe.ValidationError):
			self._make("site1", "SrcA", dim=32)

	def test_wrong_credentials_rejected_by_config(self):
		frappe.local.site = "site1"
		with self.assertRaises(frappe.ValidationError):
			self.cls().initialize(
				"S",
				{
					f"{self.prefix}_url": "http://example.com:9200",
					f"{self.prefix}_auth": "basic",
					f"{self.prefix}_username": "u",
					f"{self.prefix}_password": "p",
				},
			)


class TestElasticsearchLiveConformance(_LiveConformance, unittest.TestCase):
	prefix = "elasticsearch"


class TestOpenSearchLiveConformance(_LiveConformance, unittest.TestCase):
	prefix = "opensearch"


class TestElasticsearchLiveIsolation(_LiveIsolation, unittest.TestCase):
	prefix = "elasticsearch"


class TestOpenSearchLiveIsolation(_LiveIsolation, unittest.TestCase):
	prefix = "opensearch"
