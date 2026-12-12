# ruff: noqa: RUF012, BLE001
"""T02-PR3: typed-filter translators for the LlamaIndex backends, zvec, redis and faiss.

Pure tests (no network, no server): the AST is translated to the real LlamaIndex
``MetadataFilters`` objects (and, where installed, run through the adapters' own
converters), zvec is exercised against a real embedded collection, chroma against a
real local ``PersistentClient``, and redis/pgvector/pinecone/weaviate against mocks.

Run: bench --site <site> run-tests --module huf.ai.knowledge.tests.test_filter_translators
"""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.backends import KnowledgeBackend
from huf.ai.knowledge.backends import faiss_backend as fb
from huf.ai.knowledge.backends.llamaindex_base import LLAMAINDEX_AVAILABLE
from huf.ai.knowledge.filters import (
	FilterSpec,
	InvalidFilterError,
	UnsupportedFilterError,
)
from huf.ai.knowledge.testing.conformance import BackendConformance

SITE = "t02pr3.localhost"


def only_own_cases(cls):
	"""Drop the generic conformance cases inherited from the mixin (PR1 owns those)."""
	for name in dir(BackendConformance):
		if name.startswith("test_") and name not in cls.__dict__:
			setattr(cls, name, None)
	return cls


def leaf(field, op, value=None):
	return {"field": field, "op": op, "value": value}


def flatten(mf):
	"""Render MetadataFilters as nested tuples for readable assertions."""
	out = []
	for f in mf.filters:
		if hasattr(f, "filters"):
			out.append((str(getattr(f.condition, "value", f.condition)), flatten(f)))
		else:
			out.append((f.key, str(getattr(f.operator, "value", f.operator)), f.value))
	return out


def _backend(cls_path):
	module, name = cls_path.rsplit(".", 1)
	import importlib

	backend = getattr(importlib.import_module(module), name)()
	backend.knowledge_source = "KS-1"
	backend.config = {}
	return backend


def _with_site(test):
	def wrapper(self, *a, **k):
		with patch.object(frappe.local, "site", SITE, create=True):
			return test(self, *a, **k)

	wrapper.__name__ = test.__name__
	return wrapper


SCOPE = [("site_name", SITE), ("knowledge_source", "KS-1")]
SCOPE_TUPLES = [("site_name", "==", SITE), ("knowledge_source", "==", "KS-1")]


@unittest.skipUnless(LLAMAINDEX_AVAILABLE, "llama-index-core not installed")
class TestLlamaIndexTranslator(unittest.TestCase):
	BACKENDS = {
		"pgvector": "huf.ai.knowledge.backends.pgvector_backend.PGVectorBackend",
		"pinecone": "huf.ai.knowledge.backends.pinecone_backend.PineconeBackend",
		"weaviate": "huf.ai.knowledge.backends.weaviate_backend.WeaviateBackend",
		"chroma": "huf.ai.knowledge.backends.chroma_backend.ChromaBackend",
	}
	SCOPED = ("pgvector", "pinecone", "weaviate")

	def backend(self, name):
		try:
			return _backend(self.BACKENDS[name])
		except ImportError as e:  # adapter package missing in this env
			self.skipTest(str(e))

	def scope_for(self, name):
		return SCOPE_TUPLES if name in self.SCOPED else []

	@_with_site
	def test_legacy_flat_dict_unchanged(self):
		for name in self.BACKENDS:
			b = self.backend(name)
			got = flatten(b._build_search_filters({"author": "x", "year": 2024}))
			self.assertEqual(got, self.scope_for(name) + [("author", "==", "x"), ("year", "==", 2024)], name)
			self.assertEqual(
				flatten(b._build_search_filters({"a": "b"})), self.scope_for(name) + [("a", "==", "b")]
			)

	@_with_site
	def test_no_filters_scope_only(self):
		for name in self.BACKENDS:
			b = self.backend(name)
			result = b._build_search_filters(None)
			if name in self.SCOPED:
				self.assertEqual(flatten(result), SCOPE_TUPLES)
			else:
				self.assertIsNone(result)

	@_with_site
	def test_operators_translate_per_backend(self):
		b = self.backend("pinecone")
		spec = {
			"and": [leaf("year", "gte", 2024), leaf("dept", "in", ["hr", "it"]), leaf("s", "ne", "draft")]
		}
		self.assertEqual(
			flatten(b._build_search_filters(spec)),
			SCOPE_TUPLES + [("year", ">=", 2024), ("dept", "in", ["hr", "it"]), ("s", "!=", "draft")],
		)
		got = flatten(b._build_search_filters(leaf("dept", "nin", ["a"])))
		self.assertEqual(got[-1], ("dept", "nin", ["a"]))
		for op, sym in (("gt", ">"), ("lt", "<"), ("lte", "<=")):
			self.assertEqual(flatten(b._build_search_filters(leaf("n", op, 3)))[-1], ("n", sym, 3))

	@_with_site
	def test_between_expands_to_range_pair(self):
		b = self.backend("pgvector")
		got = flatten(b._build_search_filters(leaf("year", "between", [2020, 2024])))
		self.assertEqual(got[-1], ("and", [("year", ">=", 2020), ("year", "<=", 2024)]))

	@_with_site
	def test_or_stays_nested_under_scope(self):
		"""A user OR can never escape the mandatory scope AND."""
		for name in self.SCOPED:
			b = self.backend(name)
			mf = b._build_search_filters({"or": [leaf("a", "eq", 1), leaf("b", "eq", 2)]})
			self.assertEqual(str(mf.condition.value), "and")
			self.assertEqual(flatten(mf)[:2], SCOPE_TUPLES, name)
			self.assertEqual(flatten(mf)[2], ("or", [("a", "==", 1), ("b", "==", 2)]))

	@_with_site
	def test_user_cannot_override_scope_key(self):
		b = self.backend("weaviate")
		mf = b._build_search_filters({"knowledge_source": "OTHER", "site_name": "evil"})
		got = flatten(mf)
		self.assertEqual(got[:2], SCOPE_TUPLES)  # real scope still first, both ANDed
		self.assertIn(("knowledge_source", "==", "OTHER"), got[2:])

	@_with_site
	def test_search_with_filter_combines_scope_and_user_spec(self):
		b = self.backend("pinecone")
		captured = {}

		def fake_execute(query, top_k, llama_filters):
			captured["filters"] = llama_filters
			return []

		b._execute_search = fake_execute
		b.search_with_filter("q", 3, spec=leaf("year", "gt", 2000), scope=leaf("tenant", "eq", "T1"))
		self.assertEqual(
			flatten(captured["filters"]),
			SCOPE_TUPLES + [("tenant", "==", "T1"), ("year", ">", 2000)],
		)

	@_with_site
	def test_unsupported_shapes_raise_never_ignored(self):
		for name in self.BACKENDS:
			b = self.backend(name)
			for spec in (
				{"not": leaf("a", "eq", 1)},
				leaf("a", "contains", "x"),
				leaf("a", "exists", True),
			):
				with self.assertRaises(UnsupportedFilterError, msg=f"{name} {spec}"):
					b.search_with_filter("q", 3, spec=spec)
				with self.assertRaises(UnsupportedFilterError, msg=f"{name} {spec}"):
					b._build_search_filters(spec)

	@_with_site
	def test_null_values_unsupported(self):
		b = self.backend("pinecone")
		with self.assertRaises(UnsupportedFilterError):
			b._build_search_filters(leaf("a", "eq", None))

	@_with_site
	def test_text_ranges_only_where_typed_dates(self):
		for name in ("chroma", "pinecone", "weaviate"):
			with self.assertRaises(UnsupportedFilterError, msg=name):
				self.backend(name)._build_search_filters(leaf("d", "gte", "2024-01-01"))
		got = flatten(self.backend("pgvector")._build_search_filters(leaf("d", "gte", "2024-01-01")))
		self.assertEqual(got[-1], ("d", ">=", "2024-01-01"))

	@_with_site
	def test_bool_range_rejected(self):
		with self.assertRaises(UnsupportedFilterError):
			self.backend("pgvector")._build_search_filters(leaf("n", "gt", True))

	@_with_site
	def test_chroma_depth_cap(self):
		b = self.backend("chroma")
		ok = {"or": [leaf("a", "eq", 1), leaf("b", "eq", 2)]}
		b._build_search_filters(ok)
		deep = {
			"or": [
				{"and": [{"or": [leaf("a", "eq", 1), leaf("b", "eq", 2)]}, leaf("c", "eq", 3)]},
				leaf("d", "eq", 4),
			]
		}
		with self.assertRaises(UnsupportedFilterError):
			b._build_search_filters(deep)

	@_with_site
	def test_invalid_spec_raises_invalid(self):
		b = self.backend("pinecone")
		with self.assertRaises(InvalidFilterError):
			b._build_search_filters({"and": []})
		with self.assertRaises(InvalidFilterError):
			b._build_search_filters({"field": "a b", "op": "eq", "value": 1})

	@_with_site
	def test_weaviate_in_nin_emulated(self):
		b = self.backend("weaviate")
		got = flatten(b._build_search_filters(leaf("dept", "in", ["hr", "it"])))
		self.assertEqual(got[-1], ("or", [("dept", "==", "hr"), ("dept", "==", "it")]))
		got = flatten(b._build_search_filters(leaf("dept", "nin", ["hr", "it"])))
		self.assertEqual(got[-1], ("and", [("dept", "!=", "hr"), ("dept", "!=", "it")]))

	@_with_site
	def test_pgvector_refuses_unbindable_values(self):
		b = self.backend("pgvector")
		for bad in ("o'brien", "a\\b", "x' OR '1'='1", "hello :name"):
			with self.assertRaises(InvalidFilterError, msg=bad):
				b._build_search_filters(leaf("a", "eq", bad))
			with self.assertRaises(InvalidFilterError, msg=bad):
				b._build_search_filters({"a": bad})  # legacy flat dict too
			with self.assertRaises(InvalidFilterError, msg=bad):
				b._build_search_filters(leaf("a", "in", ["ok", bad]))
		# harmless colons stay allowed
		b._build_search_filters(leaf("url", "eq", "http://x.test/a:b"))

	@_with_site
	def test_capability_masks(self):
		pg, ch, pi, we = (
			self.backend(n).filter_capabilities() for n in ("pgvector", "chroma", "pinecone", "weaviate")
		)
		for caps in (pg, ch, pi, we):
			self.assertTrue(caps.supports_or)
			self.assertFalse(caps.supports_not)
			self.assertNotIn("contains", caps.operators)
			self.assertNotIn("exists", caps.operators)
			self.assertEqual(caps.operators, pg.operators)
		self.assertTrue(pg.typed_date)
		self.assertFalse(ch.typed_date)
		self.assertLess(ch.max_depth, pg.max_depth)

	@_with_site
	def test_search_runs_vector_query_with_translated_filters(self):
		b = self.backend("pinecone")
		b._initialized = True
		b.vector_store = MagicMock()
		b.vector_store.query.return_value = SimpleNamespace(nodes=[], similarities=[], ids=[])
		with (
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}),
			patch("huf.ai.knowledge.embedding.get_embedding", return_value=[0.1, 0.2]),
		):
			b.search_with_filter("hello", 4, spec=leaf("year", "gte", 2024))
			q = b.vector_store.query.call_args[0][0]
			self.assertEqual(q.similarity_top_k, 4)
			self.assertEqual(flatten(q.filters)[-1], ("year", ">=", 2024))
			# legacy search() still works with a flat dict
			b.search("hello", 4, filters={"author": "x"})
			q = b.vector_store.query.call_args[0][0]
			self.assertEqual(flatten(q.filters)[-1], ("author", "==", "x"))

	@_with_site
	def test_weaviate_hybrid_path_gets_filters(self):
		b = self.backend("weaviate")
		b._initialized = True
		b.config = {"hybrid_search": True}
		b.vector_store = MagicMock()
		b.vector_store.query.return_value = SimpleNamespace(nodes=[], similarities=[], ids=[])
		with (
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}),
			patch("huf.ai.knowledge.embedding.get_embedding", return_value=[0.1]),
		):
			b.search_with_filter("hello", 2, spec=leaf("year", "lt", 2030))
		q = b.vector_store.query.call_args[0][0]
		self.assertEqual(str(q.mode.value if hasattr(q.mode, "value") else q.mode), "hybrid")
		self.assertEqual(flatten(q.filters)[:2], SCOPE_TUPLES)
		self.assertEqual(flatten(q.filters)[-1], ("year", "<", 2030))

	@_with_site
	def test_empty_query_short_circuits(self):
		b = self.backend("pinecone")
		b._initialized = True
		self.assertEqual(b.search_with_filter("  ", 3, spec=leaf("a", "eq", 1)), [])

	@_with_site
	def test_adapters_accept_translated_filters(self):
		"""The produced objects go through each adapter's own converter without error."""
		spec = {
			"and": [{"or": [leaf("a", "in", ["x", "y"]), leaf("n", "between", [1, 5])]}, leaf("z", "ne", "q")]
		}
		try:
			from llama_index.vector_stores.chroma.base import _to_chroma_filter
		except ImportError:
			_to_chroma_filter = None
		if _to_chroma_filter:
			out = _to_chroma_filter(self.backend("chroma")._build_search_filters(spec))
			self.assertIn("$and", out)
			self.assertIn("$or", out["$and"][0])
		try:
			from llama_index.vector_stores.pinecone.base import _to_pinecone_filter
		except ImportError:
			_to_pinecone_filter = None
		if _to_pinecone_filter:
			out = _to_pinecone_filter(self.backend("pinecone")._build_search_filters(spec))
			self.assertIn("$and", out)
			flat = repr(out)
			self.assertIn("$in", flat)
			self.assertIn("$gte", flat)
			self.assertIn("$ne", flat)
		try:
			from llama_index.vector_stores.weaviate.base import _to_weaviate_filter
		except ImportError:
			_to_weaviate_filter = None
		if _to_weaviate_filter:
			_to_weaviate_filter(self.backend("weaviate")._build_search_filters(spec))


# ---------------------------------------------------------------------------
# zvec: compile + real embedded collection
# ---------------------------------------------------------------------------


class TestZvecExpression(unittest.TestCase):
	def expr(self, raw):
		from huf.ai.knowledge.backends.zvec_backend import zvec_expression_from_spec

		return zvec_expression_from_spec(FilterSpec.parse(raw))

	def test_empty_is_none(self):
		self.assertIsNone(self.expr(None))

	def test_operators(self):
		self.assertEqual(self.expr(leaf("input_id", "eq", "a")), "input_id = 'a'")
		self.assertEqual(self.expr(leaf("input_id", "ne", "a")), "input_id != 'a'")
		self.assertEqual(self.expr(leaf("input_id", "in", ["a", "b"])), "input_id IN ('a', 'b')")
		self.assertEqual(self.expr(leaf("input_id", "nin", ["a"])), "input_id NOT IN ('a')")
		self.assertEqual(self.expr(leaf("chunk_index", "gte", 2)), "chunk_index >= 2")
		self.assertEqual(
			self.expr(leaf("chunk_index", "between", [1, 3])), "(chunk_index >= 1 AND chunk_index <= 3)"
		)
		self.assertEqual(
			self.expr(
				{
					"or": [
						leaf("input_id", "eq", "a"),
						{"and": [leaf("chunk_index", "lt", 5), leaf("input_type", "eq", "File")]},
					]
				}
			),
			"(input_id = 'a' OR (chunk_index < 5 AND input_type = 'File'))",
		)

	def test_legacy_flat_dict_unchanged(self):
		from huf.ai.knowledge.backends.zvec_backend import ZvecBackend

		self.assertEqual(
			ZvecBackend()._build_filter_expression({"input_id": "a", "chunk_index": 1}),
			"input_id = 'a' AND chunk_index = 1",
		)

	def test_injection_is_quoted(self):
		self.assertEqual(
			self.expr(leaf("input_id", "eq", "a' OR input_id != 'z")), "input_id = 'a\\' OR input_id != \\'z'"
		)

	def test_unfilterable_field_unsupported(self):
		with self.assertRaises(UnsupportedFilterError):
			self.expr(leaf("department", "eq", "hr"))

	def test_unsupported_shapes(self):
		for spec in (
			{"not": leaf("input_id", "eq", "a")},
			leaf("input_id", "contains", "a"),
			leaf("input_id", "exists", True),
			leaf("input_id", "gt", "a"),  # range on a text field
			leaf("chunk_index", "gt", "2"),  # text value on a numeric field
			leaf("input_id", "eq", None),
		):
			with self.assertRaises(UnsupportedFilterError, msg=str(spec)):
				self.expr(spec)

	def test_capabilities(self):
		from huf.ai.knowledge.backends.zvec_backend import ZVEC_FILTER_CAPABILITIES

		self.assertTrue(ZVEC_FILTER_CAPABILITIES.supports_or)
		self.assertFalse(ZVEC_FILTER_CAPABILITIES.supports_not)
		self.assertNotIn("contains", ZVEC_FILTER_CAPABILITIES.operators)


def _zvec_ok():
	try:
		import zvec  # noqa: F401

		return None
	except Exception:
		return "zvec not installed"


@only_own_cases
class TestZvecLive(BackendConformance, unittest.TestCase):
	"""Declared == behaviour against a real embedded zvec collection."""

	backend_module = "huf.ai.knowledge.backends.zvec_backend"
	backend_class = "ZvecBackend"
	skip_reason = _zvec_ok()
	expected = {"equality_filter": False, "unknown_filter": "error"}

	def ids(self, backend, spec, scope=None):
		return sorted(
			{r.source for r in backend.search_with_filter("policy", top_k=50, spec=spec, scope=scope)}
		)

	def test_operators_match_behaviour(self):
		b = self.loaded_backend()
		self.assertEqual(self.ids(b, leaf("input_id", "eq", "leave-policy")), ["leave-policy"])
		self.assertEqual(
			self.ids(b, leaf("input_id", "in", ["leave-policy", "budget-cycle"])),
			["budget-cycle", "leave-policy"],
		)
		nin = self.ids(b, leaf("input_id", "nin", ["leave-policy"]))
		self.assertNotIn("leave-policy", nin)
		self.assertGreater(len(nin), 3)
		ne = self.ids(b, leaf("input_id", "ne", "leave-policy"))
		self.assertEqual(ne, nin)
		res = b.search_with_filter("policy", 50, spec=leaf("chunk_index", "between", [1, 2]))
		self.assertTrue(res)
		self.assertEqual({r.metadata["chunk_index"] for r in res}, {1, 2})
		res = b.search_with_filter("policy", 50, spec=leaf("chunk_index", "gt", 3))
		self.assertEqual({r.metadata["chunk_index"] for r in res}, {4})
		res = b.search_with_filter(
			"policy", 50, spec={"or": [leaf("chunk_index", "lt", 1), leaf("chunk_index", "gte", 4)]}
		)
		self.assertEqual({r.metadata["chunk_index"] for r in res}, {0, 4})

	def test_scope_and_spec_are_anded(self):
		b = self.loaded_backend()
		got = self.ids(
			b,
			{"or": [leaf("input_id", "eq", "leave-policy"), leaf("input_id", "eq", "budget-cycle")]},
			scope=leaf("input_id", "eq", "leave-policy"),
		)
		self.assertEqual(got, ["leave-policy"])

	def test_unsupported_raises(self):
		b = self.loaded_backend()
		with self.assertRaises(UnsupportedFilterError):
			b.search_with_filter("policy", 5, spec={"not": leaf("input_id", "eq", "x")})
		with self.assertRaises(UnsupportedFilterError):
			b.search_with_filter("policy", 5, spec=leaf("department", "eq", "hr"))

	def test_search_routes_typed_spec_dict(self):
		b = self.loaded_backend()
		res = b.search("policy", 50, filters=leaf("input_id", "eq", "leave-policy"))
		self.assertEqual({r.source for r in res}, {"leave-policy"})
		# legacy flat dict still works
		res = b.search("policy", 50, filters={"input_id": "leave-policy"})
		self.assertEqual({r.source for r in res}, {"leave-policy"})

	def test_legacy_unknown_field_still_errors(self):
		b = self.loaded_backend()
		with self.assertRaises(Exception):
			b.search("leave policy", top_k=50, filters={"no_such_field": "zzz"})


# ---------------------------------------------------------------------------
# chroma: real local PersistentClient
# ---------------------------------------------------------------------------


def _chroma_ok():
	try:
		import chromadb  # noqa: F401
		import llama_index.vector_stores.chroma  # noqa: F401

		return None
	except Exception:
		return "chroma / llama-index chroma store not installed"


@only_own_cases
class TestChromaLive(BackendConformance, unittest.TestCase):
	backend_module = "huf.ai.knowledge.backends.chroma_backend"
	backend_class = "ChromaBackend"
	skip_reason = _chroma_ok()
	expected = {"equality_filter": True, "unknown_filter": "empty"}

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		import importlib

		mod = importlib.import_module(cls.backend_module)
		cls._shim = not hasattr(mod, "get_files_path")
		if cls._shim:  # the harness patches this name; chroma does not import it
			mod.get_files_path = lambda *a, **k: None

	@classmethod
	def tearDownClass(cls):
		import importlib

		if getattr(cls, "_shim", False):
			delattr(importlib.import_module(cls.backend_module), "get_files_path")

	def make_backend(self, source="Conformance Source A"):
		import os

		self.backend_config = {"persist_directory": os.path.join(self._tmp, "chroma")}
		return super().make_backend(source)

	def depts(self, backend, spec, scope=None):
		res = backend.search_with_filter("policy", top_k=50, spec=spec, scope=scope)
		return res, sorted({(r.metadata or {}).get("department") for r in res})

	def test_operators_match_behaviour(self):
		b = self.loaded_backend()
		_, d = self.depts(b, leaf("department", "eq", "hr"))
		self.assertEqual(d, ["hr"])
		_, d = self.depts(b, leaf("department", "in", ["hr", "it"]))
		self.assertEqual(d, ["hr", "it"])
		_, d = self.depts(b, leaf("department", "nin", ["hr", "it"]))
		self.assertEqual(d, ["finance", "legal"])
		_, d = self.depts(b, leaf("department", "ne", "hr"))
		self.assertNotIn("hr", d)
		res, _ = self.depts(b, leaf("year", "gte", 2024))
		self.assertTrue(res)
		self.assertTrue(all(r.metadata["year"] >= 2024 for r in res))
		res, _ = self.depts(b, leaf("year", "between", [2023, 2024]))
		self.assertEqual({r.metadata["year"] for r in res}, {2023, 2024})
		res, d = self.depts(
			b,
			{
				"or": [
					{"and": [leaf("department", "eq", "hr"), leaf("year", "eq", 2024)]},
					leaf("department", "eq", "legal"),
				]
			},
		)
		self.assertTrue(
			all(
				(r.metadata["department"], r.metadata["year"])
				in {("hr", 2024), ("legal", 2023), ("legal", 2025)}
				for r in res
			)
		)
		self.assertEqual(d, ["hr", "legal"])

	def test_scope_cannot_be_widened_by_or(self):
		b = self.loaded_backend()
		res, d = self.depts(
			b,
			{"or": [leaf("department", "eq", "hr"), leaf("department", "eq", "it")]},
			scope=leaf("department", "eq", "hr"),
		)
		self.assertEqual(d, ["hr"])

	def test_unsupported_raises(self):
		b = self.loaded_backend()
		with self.assertRaises(UnsupportedFilterError):
			b.search_with_filter("policy", 5, spec={"not": leaf("department", "eq", "hr")})
		with self.assertRaises(UnsupportedFilterError):
			b.search_with_filter("policy", 5, spec=leaf("department", "contains", "h"))
		with self.assertRaises(UnsupportedFilterError):
			b.search_with_filter("policy", 5, spec=leaf("department", "gt", "a"))


# ---------------------------------------------------------------------------
# redis (mocked redisvl)
# ---------------------------------------------------------------------------


def _redis_ok():
	try:
		from huf.ai.knowledge.backends import redis_backend

		return redis_backend.REDIS_DEPS_AVAILABLE
	except Exception:
		return False


@unittest.skipUnless(_redis_ok(), "redisvl not installed")
class TestRedisTranslator(unittest.TestCase):
	def backend(self):
		from huf.ai.knowledge.backends.redis_backend import RedisBackend

		b = RedisBackend()
		b.knowledge_source = "KS-1"
		return b

	def render(self, spec, scope=None):
		from huf.ai.knowledge.filters import combine_scope

		with patch.object(frappe.local, "site", SITE, create=True):
			return str(self.backend()._spec_expression(combine_scope(scope, spec)))

	def test_scope_tags_always_present(self):
		text = self.render(None)
		self.assertIn("site_name", text)
		self.assertIn("knowledge_source", text)

	def test_operators(self):
		self.assertIn("@input_id:{doc1}", self.render(leaf("input_id", "eq", "doc1")))
		in_text = self.render(leaf("input_id", "in", ["a", "b"]))
		self.assertIn("a", in_text)
		self.assertIn("|", in_text)
		self.assertIn("-@input_id", self.render(leaf("input_id", "ne", "a")))
		self.assertIn("-@input_id", self.render(leaf("input_id", "nin", ["a", "b"])))

	def test_or_is_parenthesised_under_scope(self):
		text = self.render({"or": [leaf("input_id", "eq", "a"), leaf("input_type", "eq", "File")]})
		self.assertIn("site_name", text)
		self.assertIn("|", text)
		self.assertTrue(text.index("site_name") < text.index("|"))
		self.assertIn("(", text)

	def test_unsupported(self):
		b = self.backend()
		for spec in (
			{"not": leaf("input_id", "eq", "a")},
			leaf("input_id", "gt", "a"),
			leaf("input_id", "contains", "a"),
			leaf("department", "eq", "hr"),  # not a tag field
			leaf("input_id", "eq", 5),
		):
			with (
				patch.object(frappe.local, "site", SITE, create=True),
				self.assertRaises(UnsupportedFilterError, msg=str(spec)),
			):
				b.search_with_filter("q", 3, spec=spec)

	def test_search_with_filter_passes_expression(self):
		b = self.backend()
		b._initialized = True
		b.index = MagicMock()
		b.index.query.return_value = []
		with (
			patch.object(frappe.local, "site", SITE, create=True),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}),
			patch("huf.ai.knowledge.embedding.get_embedding", return_value=[0.1, 0.2]),
		):
			b.search_with_filter("hi", 3, spec=leaf("input_id", "eq", "doc1"))
			q = b.index.query.call_args[0][0]
			self.assertIn("doc1", q.query_string())
			# a typed spec passed to legacy search() is routed through the translator
			b.search("hi", 3, filters=leaf("input_id", "eq", "doc2"))
			self.assertIn("doc2", b.index.query.call_args[0][0].query_string())
			# legacy flat dict unchanged
			b.search("hi", 3, filters={"input_id": "doc3"})
			self.assertIn("doc3", b.index.query.call_args[0][0].query_string())

	def test_capabilities(self):
		caps = self.backend().filter_capabilities()
		self.assertEqual(caps.operators, frozenset({"eq", "ne", "in", "nin"}))
		self.assertTrue(caps.supports_or)
		self.assertFalse(caps.supports_not)


# ---------------------------------------------------------------------------
# faiss fails loudly
# ---------------------------------------------------------------------------


@unittest.skipUnless(LLAMAINDEX_AVAILABLE, "llama-index-core not installed")
class TestFaissFailsLoudly(unittest.TestCase):
	def backend(self):
		b = fb.FaissBackend()
		b.knowledge_source = "KS-1"
		b._initialized = True
		b.vector_store = MagicMock()
		b.vector_store.query.return_value = SimpleNamespace(ids=[], similarities=[])
		b._chunk_store = {}
		return b

	def run_with_mode(self, mode, fn):
		conf = {} if mode is None else {fb.FILTER_MODE_KEY: mode}
		with (
			patch.object(frappe, "conf", conf),
			patch.object(frappe, "logger", MagicMock()),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}),
			patch("huf.ai.knowledge.embedding.get_embedding", return_value=[0.1]),
		):
			return fn()

	def test_capabilities_none(self):
		b = self.backend()
		self.assertFalse(b.filter_capabilities().supports_filters)
		self.assertFalse(b.supports_filters())

	def test_default_mode_raises_actionable_error(self):
		b = self.backend()
		for mode in (None, "error", "garbage"):
			with self.assertRaises(UnsupportedFilterError) as ctx:
				self.run_with_mode(mode, lambda: b.search("q", filters={"a": "b"}))
			self.assertIn("warn_ignore", str(ctx.exception))
			self.assertIn("KS-1", str(ctx.exception))
		b.vector_store.query.assert_not_called()

	def test_typed_spec_raises(self):
		b = self.backend()
		with self.assertRaises(UnsupportedFilterError):
			self.run_with_mode(None, lambda: b.search_with_filter("q", 3, spec=leaf("a", "eq", 1)))

	def test_no_filters_still_searches(self):
		b = self.backend()
		self.assertEqual(self.run_with_mode(None, lambda: b.search("q")), [])
		self.assertEqual(self.run_with_mode(None, lambda: b.search("q", filters={})), [])
		self.assertEqual(self.run_with_mode(None, lambda: b.search_with_filter("q", 3)), [])
		self.assertEqual(b.vector_store.query.call_count, 3)

	def test_warn_ignore_restores_legacy_for_user_filters(self):
		b = self.backend()
		self.assertEqual(self.run_with_mode("warn_ignore", lambda: b.search("q", filters={"a": "b"})), [])
		self.assertEqual(
			self.run_with_mode("WARN_IGNORE", lambda: b.search_with_filter("q", 3, spec=leaf("a", "eq", 1))),
			[],
		)
		self.assertIsNone(b.vector_store.query.call_args[0][0].filters)

	def test_warn_ignore_never_ignores_scope(self):
		b = self.backend()
		for mode in (None, "warn_ignore"):
			with self.assertRaises(UnsupportedFilterError, msg=str(mode)):
				self.run_with_mode(
					mode,
					lambda: b.search_with_filter(
						"q", 3, spec=None, scope=leaf("knowledge_source", "eq", "KS-1")
					),
				)
			with self.assertRaises(UnsupportedFilterError, msg=str(mode)):
				self.run_with_mode(
					mode,
					lambda: b.search_with_filter(
						"q", 3, spec=leaf("a", "eq", 1), scope={"knowledge_source": "KS-1"}
					),
				)
		b.vector_store.query.assert_not_called()

	def test_empty_query_with_filters_short_circuits_first(self):
		b = self.backend()
		self.assertEqual(self.run_with_mode(None, lambda: b.search("  ", filters={"a": "b"})), [])

	def test_is_knowledge_backend(self):
		self.assertTrue(issubclass(fb.FaissBackend, KnowledgeBackend))
