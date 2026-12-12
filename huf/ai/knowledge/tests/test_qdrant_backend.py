"""Tests for the Qdrant backend.

Run with: bench --site <site> run-tests --module huf.ai.knowledge.tests.test_qdrant_backend

Uses qdrant-client's in-process ``:memory:`` mode (no server); one shared client is
injected so several sources/sites can share a collection. Skipped when the
qdrant dependencies are not installed.
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.backends import _BUILTIN_BACKENDS, get_backend
from huf.ai.knowledge.testing.conformance import BackendConformance, fake_embedding

try:
	from qdrant_client import QdrantClient

	from huf.ai.knowledge.backends import qdrant_backend as qb

	DEPS = bool(qb.QDRANT_DEPS_AVAILABLE)
except ImportError:
	DEPS = False
	qb = None

SKIP = None if DEPS else "qdrant-client / llama-index-vector-stores-qdrant not installed"


class TestQdrantRegistration(unittest.TestCase):
	def test_registered_builtin(self):
		self.assertIn("qdrant", _BUILTIN_BACKENDS)

	@unittest.skipIf(SKIP, SKIP or "")
	def test_get_backend_resolves(self):
		self.assertIs(get_backend("qdrant"), qb.QdrantBackend)

	@unittest.skipIf(SKIP, SKIP or "")
	def test_schema_has_no_required_secret_default(self):
		keys = {f["key"]: f for f in qb.QdrantBackend.get_advanced_config_schema()}
		self.assertEqual(keys["qdrant_api_key"]["default"], "")
		self.assertTrue(keys["qdrant_verify_tls"]["default"])

	def test_select_option_in_doctype(self):
		import json
		import os

		path = os.path.join(
			os.path.dirname(__file__),
			"..",
			"..",
			"..",
			"huf",
			"doctype",
			"knowledge_source",
			"knowledge_source.json",
		)
		with open(path) as fh:
			doc = json.load(fh)
		field = next(f for f in doc["fields"] if f["fieldname"] == "knowledge_type")
		self.assertIn("qdrant", field["options"].split("\n"))


@unittest.skipIf(SKIP, SKIP or "")
class TestQdrantConfig(unittest.TestCase):
	def _backend(self, config):
		b = qb.QdrantBackend()
		b.knowledge_source = "My Source/1"
		b.config = config
		return b

	def setUp(self):
		patcher = patch.object(frappe.local, "site", "a.localhost", create=True)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_default_collection_sanitized(self):
		b = self._backend({"qdrant_url": ":memory:"})
		b._validate_config()
		self.assertEqual(b.collection_name, "huf_a_localhost_My_Source_1")

	def test_bad_override_rejected(self):
		b = self._backend({"qdrant_url": ":memory:", "qdrant_collection": "bad name;drop"})
		with self.assertRaises(frappe.ValidationError):
			b._validate_config()

	def test_bad_url_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self._backend({"qdrant_url": "ftp://x"})._validate_config()

	def test_api_key_refused_over_http_remote(self):
		with self.assertRaises(frappe.ValidationError):
			self._backend(
				{"qdrant_url": "http://qdrant.example.com:6333", "qdrant_api_key": "k"}
			)._validate_config()

	def test_api_key_allowed_https_and_localhost(self):
		self._backend({"qdrant_url": "https://q.example.com", "qdrant_api_key": "k"})._validate_config()
		self._backend({"qdrant_url": "http://localhost:6333", "qdrant_api_key": "k"})._validate_config()

	def test_tls_verify_default_on_and_passed_off(self):
		b = self._backend({"qdrant_url": "https://q.example.com"})
		b._validate_config()
		self.assertTrue(b.verify_tls)
		b = self._backend({"qdrant_url": "https://q.example.com", "qdrant_verify_tls": 0})
		b._validate_config()
		with patch.object(qb.qdrant_client, "QdrantClient") as client:
			b._create_client()
		self.assertIs(client.call_args.kwargs["verify"], False)

	def test_env_api_key_fallback(self):
		with patch.dict("os.environ", {"QDRANT_API_KEY": "envkey"}):
			b = self._backend({"qdrant_url": "https://q.example.com"})
			b._validate_config()
		self.assertEqual(b.api_key, "envkey")

	def test_connection_error_masks_key(self):
		b = self._backend({"qdrant_url": "https://q.example.com", "qdrant_api_key": "s3cret"})
		b._validate_config()
		client = MagicMock()
		client.get_collections.side_effect = RuntimeError("401 bad key s3cret")
		b.client = client
		ok, msg = b.test_connection()
		self.assertFalse(ok)
		self.assertNotIn("s3cret", msg)

	def test_stats_never_expose_key(self):
		b = self._backend({"qdrant_url": ":memory:", "qdrant_api_key": "s3cret"})
		b._validate_config()
		self.assertNotIn("s3cret", str(b.get_stats()))


@unittest.skipIf(SKIP, SKIP or "")
class TestQdrantConformance(BackendConformance, unittest.TestCase):
	backend_module = "huf.ai.knowledge.backends.qdrant_backend"
	backend_class = "QdrantBackend"
	backend_config = {"qdrant_url": ":memory:"}
	skip_reason = SKIP
	expected = {
		"equality_filter": True,
		"unknown_filter": "empty",
		"get_chunks": True,
		"delete_idempotent": True,
		"score_descending": True,
	}

	def test_deterministic_ordering(self):
		# Local (:memory:) qdrant picks arbitrarily among exact score ties beyond the
		# over-fetch window, so compare only the leading results.
		backend = self.loaded_backend()
		for q in self.corpus["queries"][:4]:
			first = [r.chunk_id for r in backend.search(q["query"], top_k=5)[:2]]
			second = [r.chunk_id for r in backend.search(q["query"], top_k=5)[:2]]
			self.assertEqual(first, second)


@unittest.skipIf(SKIP, SKIP or "")
class TestQdrantTenantIsolation(unittest.TestCase):
	"""Two sources and two sites sharing ONE collection must never see each other."""

	def setUp(self):
		self.shared = QdrantClient(location=":memory:")
		for p in (
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "fake"}),
			patch(
				"huf.ai.knowledge.embedding.get_embeddings",
				side_effect=lambda texts, **k: [fake_embedding(t) for t in texts],
			),
			patch(
				"huf.ai.knowledge.embedding.get_embedding", side_effect=lambda text, **k: fake_embedding(text)
			),
			patch.object(qb.QdrantBackend, "_create_client", lambda self_: self.shared),
		):
			p.start()
			self.addCleanup(p.stop)

	def _make(self, site, source):
		with patch.object(frappe.local, "site", site, create=True):
			b = qb.QdrantBackend()
			b.initialize(
				source,
				{"qdrant_url": ":memory:", "qdrant_collection": "shared_huf", "vector_dimension": 64},
			)
		b._site = site
		return b

	def _call(self, backend, fn, *a, **k):
		with patch.object(frappe.local, "site", backend._site, create=True):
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
		a1 = self._make("site1", "SrcA")
		a2 = self._make("site1", "SrcB")
		b1 = self._make("site2", "SrcA")  # same source name on another site
		self._call(a1, a1.add_chunks, self._chunks("i1", "alpha refund policy"))
		self._call(a2, a2.add_chunks, self._chunks("i2", "alpha refund policy"))
		self._call(b1, b1.add_chunks, self._chunks("i3", "alpha refund policy"))

		for backend, own in ((a1, "i1"), (a2, "i2"), (b1, "i3")):
			res = self._call(backend, backend.search, "alpha refund policy", top_k=10)
			self.assertEqual({r.source for r in res}, {own})
			self.assertEqual(self._call(backend, backend.get_stats)["chunk_count"], 1)

	def test_delete_and_clear_do_not_cross_tenants(self):
		a1 = self._make("site1", "SrcA")
		b1 = self._make("site2", "SrcA")
		# identical input_id on both tenants
		self._call(a1, a1.add_chunks, self._chunks("same", "beta text"))
		self._call(b1, b1.add_chunks, self._chunks("same", "beta text"))
		self.assertEqual(self._call(a1, a1.delete_chunks, "same"), 1)
		self.assertEqual(self._call(b1, b1.get_stats)["chunk_count"], 1)
		self.assertIsNotNone(self._call(b1, b1.get_chunks, "same")[0])
		self._call(a1, a1.clear)
		self.assertEqual(self._call(b1, b1.get_stats)["chunk_count"], 1)

	def test_user_filter_cannot_widen_scope(self):
		a1 = self._make("site1", "SrcA")
		b1 = self._make("site2", "SrcA")
		self._call(a1, a1.add_chunks, self._chunks("i1", "gamma"))
		self._call(b1, b1.add_chunks, self._chunks("i3", "gamma"))
		from huf.ai.knowledge.filters import FilterSpec

		res = self._call(a1, a1.search, "gamma", top_k=10, filters={"site_name": "site2"})
		self.assertEqual(res, [])

	def test_dimension_mismatch_rejected(self):
		self._make("site1", "SrcA")
		with (
			patch.object(frappe.local, "site", "site1", create=True),
			self.assertRaises(frappe.ValidationError),
		):
			qb.QdrantBackend().initialize(
				"SrcA", {"qdrant_url": ":memory:", "qdrant_collection": "shared_huf", "vector_dimension": 32}
			)

	def test_payload_indexes_requested(self):
		with patch.object(self.shared, "create_payload_index", wraps=self.shared.create_payload_index) as m:
			self._make("site1", "SrcA")
		fields = {c.kwargs["field_name"] for c in m.call_args_list}
		self.assertEqual(fields, set(qb.PAYLOAD_INDEX_FIELDS))

	def test_uninitialized_raises(self):
		from huf.ai.knowledge.backends import BackendNotInitializedError

		with self.assertRaises(BackendNotInitializedError):
			qb.QdrantBackend().delete_chunks("x")
