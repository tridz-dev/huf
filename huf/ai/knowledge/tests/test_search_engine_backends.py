"""Offline tests for the Elasticsearch and OpenSearch backends (no server needed).

Run with: bench --site <site> run-tests --module huf.ai.knowledge.tests.test_search_engine_backends
"""

import json
import os
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.backends import _BUILTIN_BACKENDS, get_backend
from huf.ai.knowledge.backends import elasticsearch_backend as eb
from huf.ai.knowledge.backends import opensearch_backend as ob
from huf.ai.knowledge.filters import FilterSpec, UnsupportedFilterError, check_supported


def _spec_query(raw):
	return eb.spec_to_query(FilterSpec.parse(raw).root)


class TestRegistration(unittest.TestCase):
	def test_registered_builtin(self):
		self.assertIn("elasticsearch", _BUILTIN_BACKENDS)
		self.assertIn("opensearch", _BUILTIN_BACKENDS)

	def test_get_backend_resolves(self):
		self.assertIs(get_backend("elasticsearch"), eb.ElasticsearchBackend)
		self.assertIs(get_backend("opensearch"), ob.OpenSearchBackend)

	def test_select_option_and_vector_lists_in_doctype(self):
		base = os.path.join(os.path.dirname(__file__), "..", "..", "..", "huf", "doctype", "knowledge_source")
		with open(os.path.join(base, "knowledge_source.json")) as fh:
			doc = json.load(fh)
		field = next(f for f in doc["fields"] if f["fieldname"] == "knowledge_type")
		for name in ("elasticsearch", "opensearch"):
			self.assertIn(name, field["options"].split("\n"))
			dim = next(f for f in doc["fields"] if f["fieldname"] == "vector_dimension")
			self.assertIn(f"'{name}'", dim["depends_on"])

	def test_vector_types_and_indexer_include_new_types(self):
		from huf.huf.doctype.knowledge_source.knowledge_source import VECTOR_KNOWLEDGE_TYPES

		self.assertLessEqual({"elasticsearch", "opensearch"}, VECTOR_KNOWLEDGE_TYPES)
		path = os.path.join(os.path.dirname(__file__), "..", "ingestion", "backend_config.py")
		with open(path) as fh:
			src = fh.read()
		self.assertIn('"elasticsearch", "opensearch")', src)

	def test_schema_defaults_are_safe(self):
		for cls, p in ((eb.ElasticsearchBackend, "elasticsearch"), (ob.OpenSearchBackend, "opensearch")):
			keys = {f["key"]: f for f in cls.get_advanced_config_schema()}
			self.assertEqual(keys[f"{p}_auth"]["default"], "none")
			self.assertEqual(keys[f"{p}_search_mode"]["default"], "vector")  # hybrid is opt-in
			self.assertTrue(keys[f"{p}_verify_tls"]["default"])
			self.assertEqual(keys[f"{p}_password"]["default"], "")
		self.assertIn(
			"api_key",
			{f["key"].split("_", 1)[1] for f in eb.ElasticsearchBackend.get_advanced_config_schema()},
		)
		self.assertNotIn(
			"opensearch_api_key", {f["key"] for f in ob.OpenSearchBackend.get_advanced_config_schema()}
		)


class TestFilterTranslation(unittest.TestCase):
	def test_equality_top_level_and_metadata(self):
		q = _spec_query({"input_id": "a", "department": "hr"})
		self.assertEqual(
			q, {"bool": {"filter": [{"term": {"input_id": "a"}}, {"term": {"metadata.department": "hr"}}]}}
		)

	def test_operators(self):
		self.assertEqual(
			_spec_query({"field": "year", "op": "gte", "value": 2020}),
			{"range": {"metadata.year": {"gte": 2020}}},
		)
		self.assertEqual(
			_spec_query({"field": "chunk_index", "op": "between", "value": [1, 3]}),
			{"range": {"chunk_index": {"gte": 1, "lte": 3}}},
		)
		self.assertEqual(
			_spec_query({"field": "dept", "op": "in", "value": ["a", "b"]}),
			{"terms": {"metadata.dept": ["a", "b"]}},
		)
		self.assertEqual(
			_spec_query({"field": "dept", "op": "nin", "value": ["a"]}),
			{"bool": {"must_not": [{"terms": {"metadata.dept": ["a"]}}]}},
		)
		self.assertEqual(
			_spec_query({"field": "dept", "op": "ne", "value": "a"}),
			{"bool": {"must_not": [{"term": {"metadata.dept": "a"}}]}},
		)

	def test_or_and_not_groups(self):
		q = _spec_query(
			{"or": [{"field": "a", "op": "eq", "value": 1}, {"field": "b", "op": "eq", "value": 2}]}
		)
		self.assertEqual(q["bool"]["minimum_should_match"], 1)
		self.assertEqual(len(q["bool"]["should"]), 2)
		q = _spec_query({"not": {"field": "a", "op": "eq", "value": 1}})
		self.assertEqual(q, {"bool": {"must_not": [{"term": {"metadata.a": 1}}]}})

	def test_range_rejects_text_and_bool(self):
		with self.assertRaises(UnsupportedFilterError):
			_spec_query({"field": "d", "op": "gt", "value": "2024-01-01"})
		with self.assertRaises(UnsupportedFilterError):
			_spec_query({"field": "d", "op": "lt", "value": True})

	def test_unsupported_operator_rejected_by_capabilities(self):
		spec = FilterSpec.parse({"field": "t", "op": "contains", "value": "x"})
		with self.assertRaises(UnsupportedFilterError):
			check_supported(spec, eb.CAPABILITIES, "ES")

	def test_null_value_rejected(self):
		with self.assertRaises(UnsupportedFilterError):
			eb._leaf_query(eb.Leaf("a", "eq", None))


class TestRRF(unittest.TestCase):
	def test_fusion_prefers_items_in_both_lists(self):
		scores = eb.rrf_fuse([["a", "b", "c"], ["c", "d"]])
		ranked = sorted(scores, key=lambda k: -scores[k])
		self.assertEqual(ranked[0], "c")  # rank 3 + rank 1 beats single rank-1 hits
		self.assertEqual(set(ranked), {"a", "b", "c", "d"})
		self.assertAlmostEqual(scores["a"], 1 / 61)

	def test_empty(self):
		self.assertEqual(eb.rrf_fuse([]), {})
		self.assertEqual(eb.rrf_fuse([[], []]), {})


class _ConfigBase:
	cls = None
	prefix = ""
	good_url = ""

	def setUp(self):
		p = patch.object(frappe.local, "site", "a.localhost", create=True)
		p.start()
		self.addCleanup(p.stop)

	def _b(self, config):
		b = self.cls()
		b.knowledge_source = "My Source/1"
		b.config = {f"{self.prefix}_{k}" if k != "vector_dimension" else k: v for k, v in config.items()}
		return b

	def test_default_index_sanitized_lowercase(self):
		b = self._b({"url": "http://localhost:9200"})
		b._validate_config()
		self.assertEqual(b.index_name, "huf_a_localhost_my_source_1")

	def test_bad_index_override_rejected(self):
		for bad in ("Bad Name", "-lead", "a/b", "x" * 300):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				self._b({"url": "http://localhost:9200", "index": bad})._validate_config()

	def test_bad_url_and_auth_and_mode_rejected(self):
		for cfg in (
			{"url": "ftp://x"},
			{"url": "http://localhost:9200", "auth": "kerberos"},
			{"url": "http://localhost:9200", "search_mode": "magic"},
			{"url": "http://localhost:9200", "auth": "basic"},  # missing username
		):
			with self.assertRaises(frappe.ValidationError, msg=str(cfg)):
				self._b(cfg)._validate_config()

	def test_credentials_refused_over_http_remote(self):
		with self.assertRaises(frappe.ValidationError):
			self._b(
				{"url": "http://es.example.com:9200", "auth": "basic", "username": "u", "password": "p"}
			)._validate_config()

	def test_credentials_allowed_https_and_localhost(self):
		self._b(
			{"url": "https://es.example.com", "auth": "basic", "username": "u", "password": "p"}
		)._validate_config()
		self._b(
			{"url": "http://localhost:9200", "auth": "basic", "username": "u", "password": "p"}
		)._validate_config()

	def test_env_password_fallback(self):
		with patch.dict("os.environ", {f"{self.prefix.upper()}_PASSWORD": "envpw"}):
			b = self._b({"url": "https://x.example.com", "auth": "basic", "username": "u"})
			b._validate_config()
		self.assertEqual(b.password, "envpw")

	def test_dimension_must_be_positive(self):
		with self.assertRaises(frappe.ValidationError):
			self._b({"url": "http://localhost:9200", "vector_dimension": -1})._validate_config()

	def test_score_kind_and_hybrid_declaration_match_mode(self):
		for mode, kind, hybrid in (
			("vector", "cosine", False),
			("lexical", "bm25", False),
			("hybrid", "rrf", True),
		):
			b = self._b({"url": "http://localhost:9200", "search_mode": mode})
			b._validate_config()
			self.assertEqual(b.score_kind, kind)
			self.assertIs(b.supports_hybrid_search(), hybrid)

	def test_stats_and_errors_never_expose_secrets(self):
		b = self._b({"url": "https://x.example.com", "auth": "basic", "username": "u", "password": "s3cret"})
		b._validate_config()
		self.assertNotIn("s3cret", str(b.get_stats()))
		b.client = MagicMock()
		with patch.object(type(b), "_ping", side_effect=RuntimeError("401 bad s3cret")):
			ok, msg = b.test_connection()
		self.assertFalse(ok)
		self.assertNotIn("s3cret", msg)

	def test_uninitialized_raises(self):
		from huf.ai.knowledge.backends import BackendNotInitializedError

		b = self.cls()
		for call in (
			lambda: b.delete_chunks("x"),
			b.clear,
			lambda: b.get_chunks("x"),
			lambda: b.add_chunks([{"text": "t"}]),
		):
			with self.assertRaises(BackendNotInitializedError):
				call()
		self.assertEqual(b.search("", 3), [])
		self.assertFalse(b.health_check()[0])


class TestElasticsearchConfig(_ConfigBase, unittest.TestCase):
	cls = eb.ElasticsearchBackend
	prefix = "elasticsearch"

	def test_api_key_required_and_cloud_id_skips_url(self):
		with self.assertRaises(frappe.ValidationError):
			self._b({"url": "http://localhost:9200", "auth": "api_key"})._validate_config()
		b = self._b({"cloud_id": "dep:abc", "auth": "api_key", "api_key": "k"})
		b._validate_config()

	@unittest.skipUnless(eb.ES_DEPS_AVAILABLE, "elasticsearch client not installed")
	def test_client_kwargs(self):
		b = self._b({"url": "https://es.example.com", "auth": "api_key", "api_key": "k", "verify_tls": 0})
		b._validate_config()
		with patch.object(eb.elasticsearch, "Elasticsearch") as client:
			b._create_client()
		kwargs = client.call_args.kwargs
		self.assertIs(kwargs["verify_certs"], False)
		self.assertEqual(kwargs["api_key"], "k")
		self.assertEqual(kwargs["hosts"], ["https://es.example.com"])

	@unittest.skipUnless(eb.ES_DEPS_AVAILABLE, "elasticsearch client not installed")
	def test_mapping_uses_cosine_dense_vector(self):
		b = self._b({"url": "http://localhost:9200", "vector_dimension": 8})
		b._validate_config()
		vec = b._index_body()["mappings"]["properties"]["embedding"]
		self.assertEqual((vec["type"], vec["dims"], vec["similarity"]), ("dense_vector", 8, "cosine"))

	def test_missing_dependency_message(self):
		with patch.object(eb, "ES_DEPS_AVAILABLE", False), self.assertRaises(frappe.ValidationError):
			eb.ElasticsearchBackend().initialize("s", {})


class TestOpenSearchConfig(_ConfigBase, unittest.TestCase):
	cls = ob.OpenSearchBackend
	prefix = "opensearch"

	def test_api_key_auth_not_supported(self):
		with self.assertRaises(frappe.ValidationError):
			self._b({"url": "http://localhost:9201", "auth": "api_key", "api_key": "k"})._validate_config()

	def test_engine_validated(self):
		with self.assertRaises(frappe.ValidationError):
			self._b({"url": "http://localhost:9201", "engine": "nmslib"})._validate_config()

	@unittest.skipUnless(ob.OS_DEPS_AVAILABLE, "opensearch-py not installed")
	def test_mapping_uses_knn_vector(self):
		b = self._b({"url": "http://localhost:9201", "vector_dimension": 8, "engine": "faiss"})
		b._validate_config()
		body = b._index_body()
		self.assertTrue(body["settings"]["index"]["knn"])
		vec = body["mappings"]["properties"]["embedding"]
		self.assertEqual((vec["type"], vec["dimension"]), ("knn_vector", 8))
		self.assertEqual(vec["method"]["engine"], "faiss")
		self.assertEqual(vec["method"]["space_type"], "cosinesimil")

	@unittest.skipUnless(ob.OS_DEPS_AVAILABLE, "opensearch-py not installed")
	def test_knn_query_carries_scope_prefilter(self):
		b = self._b({"url": "http://localhost:9201"})
		b._validate_config()
		b.client = MagicMock()
		b.client.search.return_value = {"hits": {"hits": []}}
		flt = b._scope_query()
		b._knn_search([0.1], 3, flt)
		body = b.client.search.call_args.kwargs["body"]
		self.assertEqual(body["query"]["knn"]["embedding"]["filter"], flt)
		self.assertEqual(body["size"], 3)
		self.assertGreaterEqual(body["query"]["knn"]["embedding"]["k"], 50)  # candidate over-fetch


class TestScopeAlwaysApplied(unittest.TestCase):
	"""Every read/delete path must carry the site + source filters, whatever the user filter says."""

	def setUp(self):
		p = patch.object(frappe.local, "site", "s1", create=True)
		p.start()
		self.addCleanup(p.stop)
		p = patch.object(frappe, "logger", MagicMock())
		p.start()
		self.addCleanup(p.stop)
		b = eb.ElasticsearchBackend()
		b.knowledge_source = "SrcA"
		b.config = {"vector_dimension": 4}
		b._validate_config()
		b._initialized = True
		b.client = MagicMock()
		self.b = b
		self.queries = []
		b._raw_search = lambda body: (self.queries.append(body["query"]), {"hits": {"hits": []}})[1]
		b._knn_search = lambda v, k, flt: (self.queries.append(flt), [])[1]
		b._raw_count = lambda q: (self.queries.append(q), 0)[1]
		b._raw_delete_by_query = lambda q: (self.queries.append(q), 0)[1]
		b._embed_query = lambda q: [0.0] * 4

	def _scoped(self, q):
		flt = q["bool"]["filter"]
		self.assertIn({"term": {"site_name": "s1"}}, flt)
		self.assertIn({"term": {"knowledge_source": "SrcA"}}, flt)

	def test_all_paths_scoped(self):
		hostile = {
			"or": [{"field": "site_name", "op": "eq", "value": "s2"}, {"field": "x", "op": "eq", "value": 1}]
		}
		for mode in ("vector", "lexical", "hybrid"):
			self.b.search_mode = mode
			self.queries.clear()
			self.b.search("q", 3, filters=hostile)
			self.assertTrue(self.queries)
			for q in self.queries:
				self._scoped(q)
				# the hostile OR stays nested beneath the scope AND
				self.assertEqual(q["bool"]["filter"][-1]["bool"]["minimum_should_match"], 1)
		self.queries.clear()
		self.b.delete_chunks("i1")
		self.b.clear()
		self.b.get_stats()
		self.b.get_chunks("i1")
		self.assertEqual(len(self.queries), 4)
		for q in self.queries:
			self._scoped(q)
		self.assertIn({"term": {"input_id": "i1"}}, self.queries[0]["bool"]["filter"])

	def test_search_with_scope_argument(self):
		self.b.search_with_filter(
			"q", 3, spec={"field": "a", "op": "eq", "value": 1}, scope={"input_id": "only"}
		)
		self._scoped(self.queries[0])
		user = self.queries[0]["bool"]["filter"][-1]["bool"]["filter"]
		self.assertIn({"term": {"input_id": "only"}}, user)
		self.assertIn({"term": {"metadata.a": 1}}, user)

	def test_unsupported_filter_never_silently_dropped(self):
		with self.assertRaises(UnsupportedFilterError):
			self.b.search("q", 3, filters={"field": "t", "op": "contains", "value": "x"})
		self.assertEqual(self.queries, [])

	def test_delete_error_is_raised_not_swallowed(self):
		def boom(q):
			raise RuntimeError("down")

		self.b._raw_delete_by_query = boom
		with self.assertRaises(RuntimeError):
			self.b.delete_chunks("i1")

	def test_blank_query_and_zero_top_k(self):
		self.assertEqual(self.b.search("   ", 3), [])
		self.assertEqual(self.b.search("q", 0), [])
		self.assertEqual(self.queries, [])

	def test_doc_ids_are_tenant_scoped(self):
		a = self.b._doc_id("c1")
		self.assertEqual(a, self.b._doc_id("c1"))  # idempotent re-add
		frappe.local.site = "s2"
		self.assertNotEqual(a, self.b._doc_id("c1"))
		frappe.local.site = "s1"
		self.b.knowledge_source = "SrcB"
		self.assertNotEqual(a, self.b._doc_id("c1"))

	def test_hybrid_fuses_both_rankings(self):
		self.b.search_mode = "hybrid"

		def hit(i):
			return {
				"_id": i,
				"_score": 1.0,
				"_source": {"chunk_id": i, "text": i, "input_id": "x", "input_type": "Text"},
			}

		self.b._knn_search = lambda v, k, flt: [hit("a"), hit("b")]
		self.b._lexical_search = lambda q, k, flt: [hit("c"), hit("a")]
		res = self.b.search("q", 3)
		self.assertEqual(res[0].chunk_id, "a")
		self.assertEqual({r.chunk_id for r in res}, {"a", "b", "c"})
		scores = [r.score for r in res]
		self.assertEqual(scores, sorted(scores, reverse=True))
