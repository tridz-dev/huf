"""Weaviate scope safety (D3b) and hybrid alpha (D5), against a fake client that models
Weaviate's tokenization: a WORD-tokenized property matches when every filter token is present,
so "WF Source" also matches "WF Source B"; a FIELD-tokenized property matches exactly."""

import re
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.backends import llamaindex_base as lb
from huf.ai.knowledge.backends import weaviate_backend as wb

SITE = "test_site"
A, B = "WF Source", "WF Source B"


def _tokens(value):
	return set(re.findall(r"[a-z0-9]+", str(value).lower()))


class _Cond:
	def __init__(self, test):
		self.test = test

	def __and__(self, other):
		return _Cond(lambda store, obj: self.test(store, obj) and other.test(store, obj))


class _Prop:
	def __init__(self, name):
		self.name = name

	def equal(self, value):
		return _Cond(lambda store, obj: store.matches(self.name, value, obj["props"]))


class _FakeFilter:
	@staticmethod
	def by_property(name):
		return _Prop(name)

	@staticmethod
	def by_id():
		return SimpleNamespace(contains_any=lambda ids: _Cond(lambda store, obj: obj["uuid"] in ids))


class _Collection:
	"""Fake Weaviate collection holding objects and the tokenization of its properties."""

	def __init__(self, tokenization):
		self.objects = []
		self.tokenization = tokenization
		self.deleted_with = []
		self.query = SimpleNamespace(fetch_objects=self._fetch)
		self.data = SimpleNamespace(delete_many=self._delete_many)
		self.aggregate = SimpleNamespace(over_all=self._count)
		props = [SimpleNamespace(name=n, tokenization=tokenization) for n in wb.SCOPE_PROPS]
		self.config = SimpleNamespace(
			get=lambda: SimpleNamespace(properties=props, vector_config={"default": object()}, vector_index_config=None)
		)

	def add(self, uuid, source, input_id, text="t", site=SITE):
		props = {"site_name": site, "knowledge_source": source, "input_id": input_id, "text": text}
		self.objects.append({"uuid": uuid, "props": props})

	def matches(self, name, value, props):
		if self.tokenization == "field":
			return props.get(name) == value
		return _tokens(value) <= _tokens(props.get(name, ""))

	def _fetch(self, filters=None, limit=100, after=None, return_properties=None):
		rows = sorted((o for o in self.objects if filters.test(self, o)), key=lambda o: o["uuid"])
		if after is not None:
			rows = [o for o in rows if o["uuid"] > after]
		return SimpleNamespace(
			objects=[SimpleNamespace(uuid=o["uuid"], properties=o["props"]) for o in rows[:limit]]
		)

	def _delete_many(self, where):
		doomed = [o for o in self.objects if where.test(self, o)]
		self.deleted_with.append([o["uuid"] for o in doomed])
		self.objects = [o for o in self.objects if o not in doomed]

	def _count(self, filters=None, total_count=True):
		return SimpleNamespace(total_count=sum(1 for o in self.objects if filters is None or filters.test(self, o)))


class _Store:
	"""Fake llama-index store applying its metadata filters with the collection's own matching."""

	def __init__(self, collection):
		self.collection = collection

	def query(self, query):
		pairs = [(f.key, f.value) for f in (query.filters.filters if query.filters else [])]
		hits = [
			o for o in self.collection.objects
			if all(self.collection.matches(k, v, o["props"]) for k, v in pairs)
		]
		nodes = []
		for o in hits:
			node = MagicMock()
			node.id_, node.text, node.metadata = o["uuid"], o["props"]["text"], {**o["props"], "chunk_id": o["uuid"]}
			nodes.append(node)
		return SimpleNamespace(nodes=nodes, similarities=[0.9] * len(nodes))

	def delete_nodes(self, filters=None):
		pairs = [(f.key, f.value) for f in filters.filters]
		self.collection.objects = [
			o for o in self.collection.objects
			if not all(self.collection.matches(k, v, o["props"]) for k, v in pairs)
		]


class _ScopeCase(unittest.TestCase):
	tokenization = "word"

	def setUp(self):
		self._site = getattr(frappe.local, "site", None)
		frappe.local.site = SITE
		self.addCleanup(lambda: setattr(frappe.local, "site", self._site))
		self.collection = _Collection(self.tokenization)
		self.collection.add("u1", A, "IN1", "doc of A")
		self.collection.add("u2", B, "IN1", "doc of B")
		self.collection.add("u3", A, "IN2", "second doc of A")
		client = MagicMock()
		client.collections.get.return_value = self.collection
		client.collections.exists.return_value = True
		for patcher in (
			patch.object(wb, "LLAMAINDEX_AVAILABLE", True),
			patch.object(wb, "WEAVIATE_DEPS_AVAILABLE", True),
			patch.object(wb, "weaviate", MagicMock(**{"connect_to_custom.return_value": client}), create=True),
			patch.object(wb, "WeaviateVectorStore", MagicMock(return_value=_Store(self.collection)), create=True),
			patch.object(wb, "WeaviateFilter", _FakeFilter, create=True),
			patch.object(lb, "StorageContext", MagicMock(), create=True),
			patch.object(frappe, "logger", MagicMock()),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}),
			patch("huf.ai.knowledge.embedding.get_embedding", return_value=[0.1, 0.2]),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def backend(self, source=A, config=None):
		backend = wb.WeaviateBackend()
		backend.initialize(source, {"weaviate_index_name": "Shared", **(config or {})})
		return backend

	def texts(self, results):
		return sorted(r.text for r in results)


class TestWordTokenizedCollection(_ScopeCase):
	"""Existing collections created before this fix: filters are loose, handling must be exact."""

	def test_search_in_a_never_returns_b(self):
		results = self.backend(A).search("doc", top_k=5)
		self.assertEqual(self.texts(results), ["doc of A", "second doc of A"])

	def test_search_in_b_only_returns_b(self):
		self.assertEqual(self.texts(self.backend(B).search("doc", top_k=5)), ["doc of B"])

	def test_search_respects_top_k_after_dropping_foreign(self):
		self.assertEqual(len(self.backend(A).search("doc", top_k=1)), 1)

	def test_delete_chunks_of_a_keeps_b(self):
		deleted = self.backend(A).delete_chunks("IN1")
		self.assertEqual(deleted, 1)
		self.assertEqual(sorted(o["uuid"] for o in self.collection.objects), ["u2", "u3"])

	def test_clear_a_keeps_b(self):
		self.backend(A).clear()
		self.assertEqual([o["uuid"] for o in self.collection.objects], ["u2"])

	def test_stats_count_is_exact(self):
		self.assertEqual(self.backend(A).get_stats()["chunk_count"], 2)

	def test_get_chunks_excludes_b(self):
		page, total = self.backend(A).get_chunks("IN1")
		self.assertEqual(total, 1)
		self.assertEqual([c.text for c in page], ["doc of A"])

	def test_delete_batches_and_paginates(self):
		for i in range(wb.FETCH_PAGE + 5):
			self.collection.add(f"x{i:05d}", A, "BIG")
		self.assertEqual(self.backend(A).delete_chunks("BIG"), wb.FETCH_PAGE + 5)
		self.assertEqual(len(self.collection.deleted_with), -(-(wb.FETCH_PAGE + 5) // wb.DELETE_BATCH))

	def test_old_loose_filter_would_leak(self):
		"""Documents the bug: the loose filter alone matches B (this is what the fix guards against)."""
		loose = _Store(self.collection).query(
			SimpleNamespace(filters=SimpleNamespace(filters=[SimpleNamespace(key="knowledge_source", value=A)]))
		)
		self.assertEqual(len(loose.nodes), 3)


class TestFieldTokenizedCollection(_ScopeCase):
	tokenization = "field"

	def test_exact_collection_is_detected_and_scoped(self):
		backend = self.backend(A)
		self.assertTrue(backend._is_exact_scope())
		self.assertEqual(self.texts(backend.search("doc", top_k=5)), ["doc of A", "second doc of A"])

	def test_word_collection_is_not_exact(self):
		self.collection.tokenization = "word"
		for p in self.collection.config.get().properties:
			p.tokenization = "word"
		self.assertFalse(self.backend(A)._is_exact_scope())


class TestNewCollectionCreation(unittest.TestCase):
	def _backend(self, exists):
		client = MagicMock()
		client.collections.exists.return_value = exists
		backend = wb.WeaviateBackend()
		backend.client, backend.index_name = client, "Huf_new"
		return backend, client

	def test_new_collection_uses_field_tokenization_for_scope(self):
		backend, client = self._backend(False)
		with patch.object(frappe, "logger", MagicMock()):
			backend._ensure_exact_collection()
		schema = client.collections.create_from_dict.call_args.args[0]
		tokens = {p["name"]: p.get("tokenization") for p in schema["properties"]}
		for name in wb.SCOPE_PROPS:
			self.assertEqual(tokens[name], "field")
		self.assertEqual(schema["class"], "Huf_new")

	def test_new_collection_has_explicit_vector_index(self):
		backend, client = self._backend(False)
		with patch.object(frappe, "logger", MagicMock()):
			backend._ensure_exact_collection()
		schema = client.collections.create_from_dict.call_args.args[0]
		self.assertEqual(schema["vectorizer"], "none")
		self.assertEqual(schema["vectorIndexType"], "hnsw")

	def _add(self, backend, before, after):
		with patch.object(wb.LlamaIndexBackend, "add_chunks", return_value=2), patch.object(
			backend, "_count_or_none", side_effect=[before, after]
		), patch.object(frappe, "throw", side_effect=frappe.ValidationError):
			return backend.add_chunks([{"input_id": "I1", "text": "a"}, {"input_id": "I1", "text": "b"}])

	def test_zero_stored_chunks_is_an_error(self):
		backend, _client = self._backend(True)
		with self.assertRaises(frappe.ValidationError):
			self._add(backend, 0, 0)

	def test_rejected_later_batch_is_an_error(self):
		backend, _client = self._backend(True)
		with self.assertRaises(frappe.ValidationError):
			self._add(backend, 5, 5)

	def test_stored_batch_passes(self):
		backend, _client = self._backend(True)
		self.assertEqual(self._add(backend, 5, 7), 2)

	def test_failed_count_does_not_fail_insert(self):
		backend, _client = self._backend(True)
		self.assertEqual(self._add(backend, None, None), 2)
		backend, _client = self._backend(True)
		self.assertEqual(self._add(backend, 0, None), 2)

	def test_count_or_none_distinguishes_failure_from_zero(self):
		backend, client = self._backend(True)
		backend._exact_scope = True
		with patch.object(frappe, "logger", MagicMock()), patch.object(wb, "WeaviateFilter", MagicMock()):
			client.collections.get.return_value.aggregate.over_all.side_effect = RuntimeError("boom")
			self.assertIsNone(backend._count_or_none("I1"))
			client.collections.get.return_value.aggregate.over_all.side_effect = None
			client.collections.get.return_value.aggregate.over_all.return_value.total_count = 0
			self.assertEqual(backend._count_or_none("I1"), 0)
		backend.client = None
		self.assertIsNone(backend._count_or_none("I1"))

	def test_existing_collection_without_vector_index_raises(self):
		backend, client = self._backend(True)
		cfg = client.collections.get.return_value.config.get.return_value
		cfg.vector_config, cfg.vector_index_config = None, None
		with patch.object(frappe, "throw", side_effect=frappe.ValidationError):
			with self.assertRaises(frappe.ValidationError):
				backend._ensure_exact_collection()

	def test_create_failure_is_not_silent(self):
		backend, client = self._backend(False)
		client.collections.create_from_dict.side_effect = RuntimeError("no")
		with patch.object(frappe, "logger", MagicMock()), patch.object(
			frappe, "throw", side_effect=frappe.ValidationError
		):
			with self.assertRaises(frappe.ValidationError):
				backend._ensure_exact_collection()

	def test_existing_collection_is_left_alone(self):
		backend, client = self._backend(True)
		backend._ensure_exact_collection()
		client.collections.create_from_dict.assert_not_called()


class TestHybridAlpha(unittest.TestCase):
	def _alpha(self, value):
		backend = wb.WeaviateBackend()
		backend.config = {} if value == "missing" else {"weaviate_hybrid_alpha": value}
		return backend._hybrid_alpha()

	def test_values(self):
		for raw, expected in ((0, 0.0), (0.3, 0.3), (1, 1.0), ("0", 0.0), ("", 0.75), (None, 0.75), ("missing", 0.75), (" ", 0.75)):
			self.assertEqual(self._alpha(raw), expected, raw)
