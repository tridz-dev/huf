"""Tests for the Couchbase backend with fakes (no Couchbase server or client library needed).

Run with: bench --site <site> run-tests --module huf.ai.knowledge.tests.test_couchbase_backend
"""

import json
import os
import unittest
from unittest.mock import MagicMock, patch

import frappe
from llama_index.core.schema import TextNode
from llama_index.core.vector_stores.types import VectorStoreQueryResult

from huf.ai.knowledge.api.secret_mask import (
	PLACEHOLDER,
	is_server_key,
	mask_config,
	server_change_keeps_secret,
	split_config,
)
from huf.ai.knowledge.backends import _BUILTIN_BACKENDS, KnowledgeBackend, score_kind_for
from huf.ai.knowledge.backends.couchbase_backend import CouchbaseBackend, config, index
from huf.ai.knowledge.backends.couchbase_backend import backend as cb_backend
from huf.ai.knowledge.filters import UnsupportedFilterError
from huf.ai.knowledge.testing.conformance import fake_embedding

SITE = "a.localhost"
BASE = {
	"couchbase_connection_string": "couchbases://db.example.com",
	"couchbase_username": "huf",
	"couchbase_password": "s3cret-pw",
	"couchbase_bucket": "knowledge",
	"vector_dimension": 8,
}
DOCTYPE_JSON = os.path.join(
	os.path.dirname(__file__), "..", "..", "..", "huf", "doctype", "knowledge_source", "knowledge_source.json"
)


class FakeStore:
	"""Stands in for CouchbaseSearchVectorStore; records writes and replays canned search rows."""

	def __init__(self):
		self.added = []
		self.rows = []
		self.calls = []

	def add(self, documents, **_kw):
		self.added.extend(documents)

	def query(self, query, **kwargs):
		self.calls.append((query, kwargs))
		nodes = [TextNode(text=t, id_=i, metadata=m) for i, t, m in self.rows]
		return VectorStoreQueryResult(
			nodes=nodes, similarities=[1.0 - 0.1 * n for n in range(len(nodes))], ids=[r[0] for r in self.rows]
		)


def row(chunk_id, meta=None, site=SITE, source="src"):
	base = {"site_name": site, "knowledge_source": source, "input_id": "in1", "chunk_id": chunk_id}
	return (f"doc-{chunk_id}", f"text {chunk_id}", {**base, **(meta or {})})


def make_backend(config_over=None, store=None, source="src"):
	"""An initialised backend whose cluster, store and DDL are fakes."""
	store = store or FakeStore()
	cfg = {**BASE, **(config_over or {})}
	patches = [
		patch.object(cb_backend.client, "dependencies_available", return_value=True),
		patch.object(cb_backend.client, "connect", return_value=MagicMock(name="cluster")),
		patch.object(cb_backend.client, "new_search_store", return_value=store),
		patch.object(cb_backend.index, "ensure_collection"),
		patch.object(cb_backend.index, "ensure_primary_index"),
		patch.object(cb_backend.index, "create_index", return_value=True),
		patch("huf.ai.knowledge.backends.llamaindex_base.StorageContext"),
	]
	for p in patches:
		p.start()
	backend = CouchbaseBackend()
	try:
		backend.initialize(source, cfg)
	finally:
		for p in patches:
			p.stop()
	return backend, store


class CouchbaseTestCase(unittest.TestCase):
	def setUp(self):
		for p in (
			patch.object(frappe.local, "site", SITE, create=True),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "fake"}),
			patch(
				"huf.ai.knowledge.embedding.get_embeddings",
				side_effect=lambda texts, **k: [fake_embedding(t, 8) for t in texts],
			),
			patch(
				"huf.ai.knowledge.embedding.get_embedding",
				side_effect=lambda text, **k: fake_embedding(text, 8),
			),
		):
			p.start()
			self.addCleanup(p.stop)


class TestRegistration(unittest.TestCase):
	def test_registered_builtin(self):
		self.assertEqual(
			_BUILTIN_BACKENDS["couchbase"], "huf.ai.knowledge.backends.couchbase_backend.CouchbaseBackend"
		)
		self.assertTrue(issubclass(CouchbaseBackend, KnowledgeBackend))

	def test_score_kind_is_unknown(self):
		self.assertEqual(score_kind_for("couchbase", {}, CouchbaseBackend), "unknown")

	def test_doctype_knows_couchbase(self):
		with open(DOCTYPE_JSON) as fh:
			doc = json.load(fh)
		fields = {f["fieldname"]: f for f in doc["fields"]}
		self.assertIn("couchbase", fields["knowledge_type"]["options"].split("\n"))
		adv = fields["advanced_config"]
		self.assertIn("'couchbase'", adv["depends_on"])
		self.assertEqual(adv.get("permlevel"), 1)

	def test_extra_is_optional_not_required(self):
		root = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "pyproject.toml")
		with open(root) as fh:
			text = fh.read()
		head, _sep, extras = text.partition("[project.optional-dependencies]")
		self.assertNotIn("couchbase", head)
		self.assertIn("couchbase = [", extras)


class TestMissingPackage(CouchbaseTestCase):
	def test_install_hint(self):
		with patch.object(cb_backend.client, "dependencies_available", return_value=False):
			with self.assertRaises(frappe.ValidationError) as ctx:
				CouchbaseBackend().initialize("src", dict(BASE))
		self.assertIn("pip install 'huf[couchbase]'", str(ctx.exception))


class TestConfig(CouchbaseTestCase):
	def parse(self, **over):
		cfg = {**BASE, **over}
		return config.parse_settings(cfg, "My Source/1", SITE)

	def test_defaults(self):
		s = self.parse()
		self.assertEqual(s.scope, "_default")
		self.assertEqual(s.collection, "huf_a_localhost_My_Source_1")
		self.assertEqual(s.index_name, "huf_a_localhost_My_Source_1_idx")
		self.assertTrue(s.own_collection)
		self.assertTrue(s.auto_create)

	def test_override_marks_shared(self):
		s = self.parse(couchbase_collection="shared", couchbase_index_name="shared_idx")
		self.assertFalse(s.own_collection)
		self.assertEqual((s.collection, s.index_name), ("shared", "shared_idx"))

	def test_required_fields(self):
		for key in ("couchbase_username", "couchbase_bucket"):
			with self.assertRaises(frappe.ValidationError):
				self.parse(**{key: ""})

	def test_bad_values(self):
		for over in (
			{"couchbase_connection_string": "http://x"},
			{"couchbase_connection_string": "couchbases://u:p@host"},
			{"couchbase_bucket": "bad bucket;"},
			{"couchbase_collection": "_hidden"},
			{"couchbase_scope": "bad scope"},
			{"couchbase_index_name": "1bad"},
			{"couchbase_similarity": "manhattan"},
			{"vector_dimension": -1},
			{"couchbase_timeout_s": 0},
			{"couchbase_timeout_s": "abc"},
		):
			with self.subTest(over=over), self.assertRaises(frappe.ValidationError):
				self.parse(**over)

	def test_password_refused_without_tls_to_remote_host(self):
		with self.assertRaises(frappe.ValidationError):
			self.parse(couchbase_connection_string="couchbase://db.example.com")
		self.parse(couchbase_connection_string="couchbase://localhost")
		self.parse(couchbase_connection_string="couchbases://a.example.com,b.example.com")

	def test_env_password_fallback(self):
		with patch.dict(os.environ, {"COUCHBASE_PASSWORD": "envpw"}):
			self.assertEqual(self.parse(couchbase_password="").password, "envpw")

	def test_schema_has_no_secret_default(self):
		entries = {e["key"]: e for e in CouchbaseBackend.get_advanced_config_schema()}
		self.assertEqual(entries["couchbase_password"]["default"], "")
		self.assertTrue(entries["couchbase_password"]["secret"])


class TestSecrets(CouchbaseTestCase):
	def test_password_masked_and_split_into_secret_store(self):
		text = json.dumps({"couchbase_password": "s3cret-pw", "couchbase_bucket": "b"})
		self.assertNotIn("s3cret-pw", mask_config(text))
		masked, secrets = split_config(text)
		self.assertNotIn("s3cret-pw", masked)
		self.assertEqual(secrets["couchbase_password"], "s3cret-pw")

	def test_connection_string_counts_as_server_key(self):
		self.assertTrue(is_server_key("couchbase_connection_string"))

	def test_moving_the_server_requires_the_password_again(self):
		old = json.dumps({"couchbase_connection_string": "couchbases://a.example.com", "couchbase_password": "pw"})
		moved = json.dumps(
			{"couchbase_connection_string": "couchbases://evil.example.com", "couchbase_password": PLACEHOLDER}
		)
		same = json.dumps(
			{"couchbase_connection_string": "couchbases://a.example.com", "couchbase_password": PLACEHOLDER}
		)
		self.assertTrue(server_change_keeps_secret(moved, old))
		self.assertFalse(server_change_keeps_secret(same, old))

	def test_settings_repr_stats_and_errors_hide_password(self):
		backend, _store = make_backend()
		self.assertNotIn("s3cret-pw", repr(backend.settings))
		with patch.object(cb_backend.ops, "count", return_value=1):
			stats = json.dumps(backend.get_stats(), default=str)
		self.assertNotIn("s3cret-pw", stats)
		self.assertNotIn("db.example.com", stats)
		backend.cluster.bucket.return_value.ping.side_effect = RuntimeError("auth failed for s3cret-pw")
		ok, message = backend.test_connection()
		self.assertFalse(ok)
		self.assertNotIn("s3cret-pw", message)

	def test_connect_failure_hides_password(self):
		with (
			patch.object(cb_backend.client, "dependencies_available", return_value=True),
			patch.object(cb_backend.client, "connect", side_effect=RuntimeError("bad password s3cret-pw")),
			patch("huf.ai.knowledge.backends.llamaindex_base.StorageContext"),
		):
			with self.assertRaises(RuntimeError) as ctx:
				CouchbaseBackend().initialize("src", dict(BASE))
		self.assertNotIn("s3cret-pw", str(ctx.exception))

	def test_probe_requires_create_permission(self):
		from huf.ai.knowledge.api import connection

		with patch.object(connection.frappe, "has_permission", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				connection.test_connection(json.dumps({"knowledge_type": "couchbase"}))


class TestIndexDefinition(CouchbaseTestCase):
	def test_definition(self):
		s = config.parse_settings({**BASE, "couchbase_collection": "coll", "couchbase_scope": "sc"}, "src", SITE)
		d = index.index_definition(s)
		props = d["params"]["mapping"]["types"]["sc.coll"]["properties"]
		vector = props["embedding"]["fields"][0]
		self.assertEqual((vector["type"], vector["dims"], vector["similarity"]), ("vector", 8, "cosine"))
		self.assertEqual(props["metadata"]["default_analyzer"], "keyword")
		self.assertEqual(d["sourceName"], "knowledge")

	def test_create_and_delete_index_call_the_cluster(self):
		backend, _store = make_backend()
		with patch.object(cb_backend.index, "create_index", return_value=False) as create:
			self.assertFalse(backend.create_index())
		create.assert_called_once()
		with patch.object(cb_backend.index, "delete_index", return_value=True) as drop:
			self.assertTrue(backend.delete_index())
		drop.assert_called_once()

	def test_initialise_skips_ddl_when_auto_create_off(self):
		with (
			patch.object(cb_backend.client, "dependencies_available", return_value=True),
			patch.object(cb_backend.client, "connect", return_value=MagicMock()),
			patch.object(cb_backend.client, "new_search_store", return_value=FakeStore()),
			patch.object(cb_backend.index, "create_index") as create,
			patch.object(cb_backend.index, "ensure_collection") as ensure,
			patch("huf.ai.knowledge.backends.llamaindex_base.StorageContext"),
		):
			CouchbaseBackend().initialize("src", {**BASE, "couchbase_auto_create": False})
		create.assert_not_called()
		ensure.assert_not_called()


class KeyspaceNotFoundException(Exception):
	"""Same class name as the SDK's, which is what ensure_primary_index matches on."""


class TestPrimaryIndexRetry(CouchbaseTestCase):
	def _settings(self):
		return config.parse_settings(
			{"couchbase_username": "u", "couchbase_password": "p", "couchbase_bucket": "b"}, "src", "site"
		)

	def test_retries_until_the_keyspace_is_visible(self):
		cluster = MagicMock()
		cluster.query.return_value.execute.side_effect = [KeyspaceNotFoundException(), KeyspaceNotFoundException(), None]
		with patch.object(index.time, "sleep") as sleep:
			index.ensure_primary_index(cluster, self._settings())
		self.assertEqual(cluster.query.call_count, 3)
		self.assertEqual(sleep.call_count, 2)

	def test_other_errors_are_not_retried(self):
		cluster = MagicMock()
		cluster.query.return_value.execute.side_effect = RuntimeError("boom")
		with patch.object(index.time, "sleep") as sleep, self.assertRaises(RuntimeError):
			index.ensure_primary_index(cluster, self._settings())
		self.assertEqual(cluster.query.call_count, 1)
		sleep.assert_not_called()

	def test_gives_up_after_the_wait_budget(self):
		cluster = MagicMock()
		cluster.query.return_value.execute.side_effect = KeyspaceNotFoundException()
		clock = iter([0, 1, index.KEYSPACE_WAIT_S + 1, index.KEYSPACE_WAIT_S + 2])
		with patch.object(index.time, "sleep"), patch.object(index.time, "monotonic", side_effect=lambda: next(clock)):
			with self.assertRaises(KeyspaceNotFoundException):
				index.ensure_primary_index(cluster, self._settings())


class TestWaitUntilSearchable(CouchbaseTestCase):
	def _cluster(self, side_effect):
		cluster = MagicMock()
		manager = cluster.bucket.return_value.scope.return_value.search_indexes.return_value
		manager.get_indexed_documents_count.side_effect = side_effect
		return cluster, manager

	def _settings(self):
		return config.parse_settings(
			{"couchbase_username": "u", "couchbase_password": "p", "couchbase_bucket": "b"}, "src", "site"
		)

	def test_returns_once_the_service_answers(self):
		cluster, manager = self._cluster([RuntimeError("no planPIndexes"), RuntimeError("no planPIndexes"), 0])
		with patch.object(index.time, "sleep") as sleep:
			self.assertTrue(index.wait_until_searchable(cluster, self._settings()))
		self.assertEqual(manager.get_indexed_documents_count.call_count, 3)
		self.assertEqual(sleep.call_count, 2)

	def test_gives_up_quietly_after_the_wait_budget(self):
		cluster, _manager = self._cluster(RuntimeError("no planPIndexes"))
		clock = iter([0, 1, index.INDEX_READY_WAIT_S + 1])
		with patch.object(index.time, "sleep"), patch.object(index.time, "monotonic", side_effect=lambda: next(clock)):
			self.assertFalse(index.wait_until_searchable(cluster, self._settings()))


class TestWrites(CouchbaseTestCase):
	def chunk(self, cid="c1", input_id="in1"):
		return {
			"chunk_id": cid,
			"input_id": input_id,
			"input_type": "Text",
			"text": f"text {cid}",
			"source_title": "T",
			"chunk_index": 0,
		}

	def test_add_chunks_tags_tenant_and_keys_are_per_tenant(self):
		backend, store = make_backend()
		self.assertEqual(backend.add_chunks([self.chunk()]), 1)
		doc = store.added[0]
		self.assertEqual(doc.metadata["site_name"], SITE)
		self.assertEqual(doc.metadata["knowledge_source"], "src")
		self.assertEqual(doc.metadata["chunk_id"], "c1")
		other, other_store = make_backend(source="other")
		other.add_chunks([self.chunk()])
		self.assertNotEqual(doc.id_, other_store.added[0].id_)

	def test_scoped_delete_count_and_clear(self):
		backend, _store = make_backend()
		with patch.object(cb_backend.ops, "delete", return_value=2) as delete:
			self.assertEqual(backend.delete_chunks("in1"), 2)
			delete.assert_called_with(backend.cluster, backend.settings, SITE, "src", "in1")
			backend.clear()
			delete.assert_called_with(backend.cluster, backend.settings, SITE, "src")

	def test_destroy_drops_own_collection_only(self):
		backend, _store = make_backend()
		with (
			patch.object(cb_backend.ops, "delete"),
			patch.object(cb_backend.index, "delete_index") as drop_index,
			patch.object(cb_backend.index, "drop_collection") as drop_coll,
		):
			backend.destroy()
		drop_index.assert_called_once()
		drop_coll.assert_called_once()
		shared, _s = make_backend({"couchbase_collection": "shared"})
		with (
			patch.object(cb_backend.ops, "delete") as scoped,
			patch.object(cb_backend.index, "delete_index") as drop_index,
			patch.object(cb_backend.index, "drop_collection") as drop_coll,
		):
			shared.destroy()
		scoped.assert_called_once()
		drop_index.assert_not_called()
		drop_coll.assert_not_called()

	def test_uninitialised_backend_refuses(self):
		from huf.ai.knowledge.backends import BackendNotInitializedError

		with self.assertRaises(BackendNotInitializedError):
			CouchbaseBackend().delete_chunks("in1")


class TestSearch(CouchbaseTestCase):
	def test_search_sends_scope_query_and_drops_foreign_rows(self):
		store = FakeStore()
		store.rows = [row("a"), row("evil", site="b.localhost"), row("other", source="other"), row("b")]
		backend, _ = make_backend(store=store)
		results = backend.search("hello", top_k=5)
		self.assertEqual([r.chunk_id for r in results], ["a", "b"])
		_query, kwargs = store.calls[0]
		terms = kwargs["cb_search_options"]["query"]["conjuncts"]
		self.assertEqual(
			{t["field"]: t["term"] for t in terms},
			{"metadata.site_name": SITE, "metadata.knowledge_source": "src"},
		)
		self.assertNotIn("site_name", results[0].metadata or {})
		self.assertEqual(results[0].score_kind, "unknown")

	def test_search_with_filter_translates_and_verifies(self):
		store = FakeStore()
		store.rows = [row("a", {"year": 2025}), row("old", {"year": 2001}), row("b", {"year": 2030})]
		backend, _ = make_backend(store=store)
		spec = {"field": "year", "op": "gte", "value": 2020}
		results = backend.search_with_filter("q", top_k=5, spec=spec)
		self.assertEqual([r.chunk_id for r in results], ["a", "b"])
		sent = store.calls[0][1]["cb_search_options"]["query"]["conjuncts"][-1]
		self.assertEqual(sent, {"min": 2020, "inclusive_min": True, "field": "metadata.year"})

	def test_permission_scope_cannot_be_widened_by_user_or(self):
		store = FakeStore()
		store.rows = [row("ok", {"dept": "hr", "lvl": 1}), row("bad", {"dept": "it", "lvl": 1})]
		backend, _ = make_backend(store=store)
		results = backend.search_with_filter(
			"q",
			spec={"or": [{"field": "dept", "op": "eq", "value": "hr"}, {"field": "dept", "op": "eq", "value": "it"}]},
			scope={"field": "dept", "op": "eq", "value": "hr"},
		)
		self.assertEqual([r.chunk_id for r in results], ["ok"])

	def test_legacy_flat_filter(self):
		store = FakeStore()
		store.rows = [row("a", {"lang": "en"}), row("b", {"lang": "fr"})]
		backend, _ = make_backend(store=store)
		self.assertEqual([r.chunk_id for r in backend.search("q", filters={"lang": "en"})], ["a"])

	def test_unsupported_filter_fails_clearly_and_never_queries(self):
		store = FakeStore()
		backend, _ = make_backend(store=store)
		for bad in ({"field": "a", "op": "exists", "value": True}, {"field": "a", "op": "contains", "value": "x"}):
			with self.assertRaises(UnsupportedFilterError):
				backend.search_with_filter("q", spec=bad)
		with self.assertRaises(UnsupportedFilterError):
			backend.search("q", filters={"field": "a", "op": "contains", "value": "x"})
		self.assertEqual(store.calls, [])

	def test_top_k_trims_and_blank_query_is_empty(self):
		store = FakeStore()
		store.rows = [row(str(i)) for i in range(6)]
		backend, _ = make_backend(store=store)
		self.assertEqual(len(backend.search("q", top_k=2)), 2)
		self.assertEqual(backend.search("  "), [])
		self.assertEqual(backend.search_with_filter(" "), [])

	def test_capabilities_advertised(self):
		backend, _ = make_backend()
		caps = backend.filter_capabilities()
		self.assertTrue(caps.supports_filters and caps.supports_or and caps.supports_not)
		self.assertNotIn("exists", caps.operators)


class TestListing(CouchbaseTestCase):
	def test_get_chunks_pages_in_document_order(self):
		backend, _ = make_backend()
		rows = [
			{"id": f"k{i}", "text": f"t{i}", "metadata": {"chunk_id": f"c{i}", "chunk_index": i, "source_title": "T"}}
			for i in (2, 0, 1)
		]
		with patch.object(cb_backend.ops, "list_rows", return_value=rows):
			page, total = backend.get_chunks("in1", start=1, limit=1)
		self.assertEqual(total, 3)
		self.assertEqual([c.chunk_id for c in page], ["c1"])


class TestStatsAndHealth(CouchbaseTestCase):
	def test_stats_count_via_scoped_query(self):
		backend, _ = make_backend()
		with patch.object(cb_backend.ops, "count", return_value=7) as count:
			stats = backend.get_stats()
		count.assert_called_with(backend.cluster, backend.settings, SITE, "src")
		self.assertEqual(stats["chunk_count"], 7)

	def test_health_check(self):
		backend, _ = make_backend()
		self.assertEqual(backend.health_check(), (True, "Connected"))
		self.assertEqual(CouchbaseBackend().health_check(), (False, "Backend not initialized"))
