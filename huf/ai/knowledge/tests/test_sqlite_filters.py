"""SQLite FTS backend + ABC default + tool behaviour for typed filters (bench-free)."""

import tempfile
import unittest
from unittest.mock import patch

from huf.ai.knowledge.backends import KnowledgeBackend
from huf.ai.knowledge.backends.sqlite_fts import SQLiteFTSBackend
from huf.ai.knowledge.filters import NO_FILTERS, InvalidFilterError, UnsupportedFilterError

CHUNKS = [
	("c1", "apple pie recipe", {"year": 2022, "dept": "hr", "status": "final"}),
	("c2", "apple tart recipe", {"year": 2024, "dept": "it", "status": "draft"}),
	("c3", "apple cake recipe", {"year": 2025, "dept": "it", "status": "final", "knowledge_source": "KS1"}),
	("c4", "apple crumble recipe", {"year": 2025, "dept": "ops", "knowledge_source": "KS2"}),
]


class TestSQLiteFTSFilters(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		with patch("huf.ai.knowledge.backends.sqlite_fts.get_files_path", return_value=self.tmp.name):
			self.b = SQLiteFTSBackend()
			self.b.initialize("KS-Test", {})
		self.b.add_chunks([
			{"chunk_id": cid, "text": t, "input_id": "IN1", "input_type": "File",
			 "source_title": "T", "chunk_index": i, "metadata": m}
			for i, (cid, t, m) in enumerate(CHUNKS)
		])

	def ids(self, **kw):
		return sorted(r.chunk_id for r in self.b.search("apple", top_k=10, **kw))

	def test_legacy_dict_unchanged(self):
		self.assertEqual(self.ids(), ["c1", "c2", "c3", "c4"])
		self.assertEqual(self.ids(filters={"dept": "it"}), ["c2", "c3"])
		self.assertEqual(self.ids(filters={"dept": "it", "status": "final"}), ["c3"])
		self.assertEqual(self.ids(filters={"input_id": "IN1", "year": 2025}), ["c3", "c4"])

	def test_typed_ranges_or_not(self):
		self.assertEqual(self.ids(filters={"field": "year", "op": "gte", "value": 2024}), ["c2", "c3", "c4"])
		spec = {"or": [{"field": "dept", "op": "eq", "value": "hr"}, {"field": "dept", "op": "eq", "value": "ops"}]}
		self.assertEqual(self.ids(filters=spec), ["c1", "c4"])
		self.assertEqual(self.ids(filters={"not": {"field": "status", "op": "eq", "value": "draft"}}), ["c1", "c3", "c4"])

	def test_invalid_key_still_raises_valueerror(self):
		with self.assertRaises(ValueError):
			self.b.search("apple", filters={"a'; DROP TABLE chunks;--": 1})
		with self.assertRaises(InvalidFilterError):
			self.b.search("apple", filters={"field": "x", "op": "bogus", "value": 1})

	def test_search_with_filter_scope_cannot_be_widened(self):
		user = {"or": [{"field": "knowledge_source", "op": "eq", "value": "KS2"},
			{"field": "dept", "op": "eq", "value": "hr"}]}
		got = sorted(r.chunk_id for r in self.b.search_with_filter("apple", 10, user, scope={"knowledge_source": "KS1"}))
		self.assertEqual(got, [])
		got = sorted(r.chunk_id for r in self.b.search_with_filter("apple", 10, None, scope={"knowledge_source": "KS1"}))
		self.assertEqual(got, ["c3"])
		got = sorted(r.chunk_id for r in self.b.search_with_filter(
			"apple", 10, {"field": "year", "op": "gt", "value": 2000}, scope={"knowledge_source": "KS2"}))
		self.assertEqual(got, ["c4"])

	def test_partial_search_restricts_input_ids_before_limit(self):
		self.b.add_chunks([{
			"chunk_id": "stale", "text": "apple apple apple", "input_id": "FAILED",
			"input_type": "Text", "source_title": "apple", "chunk_index": 0,
			"metadata": {"input_id": "IN1"},
		}])
		self.assertEqual(self.b.search("apple", top_k=1)[0].chunk_id, "stale")
		hits = self.b.search_indexed_inputs("apple", ["IN1"], top_k=1, filters={"dept": "hr"})
		self.assertEqual([hit.chunk_id for hit in hits], ["c1"])
		self.assertEqual(self.b.search_indexed_inputs("apple", []), [])


	def test_capabilities(self):
		caps = self.b.filter_capabilities()
		self.assertTrue(caps.supports_or and caps.supports_not and "between" in caps.operators)
		self.assertTrue(self.b.supports_filters())
		self.assertFalse(self.b.supports_hybrid_search())


class _Dummy(KnowledgeBackend):
	def __init__(self, caps=None):
		self.calls = []
		self._caps = caps

	def filter_capabilities(self):
		return self._caps if self._caps is not None else super().filter_capabilities()

	def initialize(self, knowledge_source, config): ...
	def add_chunks(self, chunks): return 0
	def delete_chunks(self, input_id): return 0
	def clear(self): ...
	def get_stats(self): return {}

	def search(self, query, top_k=5, filters=None):
		self.calls.append(filters)
		return []


class TestABCDefaults(unittest.TestCase):
	def test_default_flat_equality_with_scope(self):
		d = _Dummy()
		d.search_with_filter("q", 3, {"a": 1}, scope={"knowledge_source": "K"})
		self.assertEqual(d.calls, [{"knowledge_source": "K", "a": 1}])

	def test_default_rejects_non_equality(self):
		d = _Dummy()
		with self.assertRaises(UnsupportedFilterError):
			d.search_with_filter("q", 3, {"field": "a", "op": "gt", "value": 1})
		self.assertEqual(d.calls, [])

	def test_no_filter_backend_rejects_scope_too(self):
		d = _Dummy(NO_FILTERS)
		with self.assertRaises(UnsupportedFilterError):
			d.search_with_filter("q", 3, None, scope={"knowledge_source": "K"})
		self.assertFalse(d.supports_filters())
		d.search_with_filter("q", 3, None)
		self.assertEqual(d.calls, [None])


class TestToolFilterErrors(unittest.TestCase):
	def _run(self, filters, unsupported=None):
		from huf.ai.knowledge import tool
		with patch.object(tool, "_get_allowed_knowledge_sources", return_value=["KS1"]), \
			patch.object(tool, "_unsupported_filter_message", return_value=unsupported), \
			patch.object(tool, "_knowledge_search", return_value=[]) as ks, \
			patch.object(tool, "get_search_diagnostics", return_value=[]):
			out = tool.handle_knowledge_search("A", "q", filters=filters)
		return out, ks

	def test_invalid_spec_returns_error_not_empty_result(self):
		out, ks = self._run({"field": "a", "op": "nope", "value": 1})
		self.assertTrue(out.startswith("Error: invalid filters"))
		ks.assert_not_called()

	def test_invalid_json_string_returns_error(self):
		out, ks = self._run("{bad")
		self.assertIn("invalid filters", out)
		ks.assert_not_called()

	def test_unsupported_returns_error(self):
		out, ks = self._run({"a": 1}, unsupported="not supported for 'KS1'")
		self.assertTrue(out.startswith("Error:"))
		ks.assert_not_called()

	def test_valid_filters_pass_through_and_json_string_parsed(self):
		out, ks = self._run('{"a": 1}')
		self.assertIn("No relevant results", out)
		self.assertEqual(ks.call_args.kwargs["filters"], {"a": 1})
		_, ks = self._run(None)
		self.assertIsNone(ks.call_args.kwargs["filters"])
