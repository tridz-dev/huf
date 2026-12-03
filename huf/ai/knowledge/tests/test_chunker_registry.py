"""Chunker registry, LlamaIndex hierarchical chunking and the shared LlamaIndex filter translator.

Runs without a bench site: ``frappe.get_hooks``/``get_installed_apps`` are patched and the
NLTK data dir is only touched through ``ensure_writable_nltk_data`` (a no-op outside a site).

Run: pytest huf/ai/knowledge/tests/test_chunker_registry.py
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.knowledge.chunkers import registry as reg
from huf.ai.knowledge.chunkers.base import Chunker, ChunkerOutput, ChunkRecord
from huf.ai.knowledge.filters import FilterSpec, UnsupportedFilterError, compile_llamaindex

try:
	import llama_index.core  # noqa: F401

	HAVE_LLAMA = True
except ImportError:
	HAVE_LLAMA = False

TEXT = " ".join(f"Sentence number {i} is here. It has a few more words." for i in range(80))


class FixedChunker(Chunker):
	def chunk(self, text, **options):
		return ChunkerOutput(chunks=[ChunkRecord(text, 0, 0, len(text))])


def _hooks(mapping):
	def fake(name, app_name=None):
		return mapping.get(app_name, {}) if name == reg.HOOK_NAME else {}

	return fake


class TestChunkerRegistry(unittest.TestCase):
	def _registry(self, mapping):
		with (
			patch.object(frappe, "get_installed_apps", return_value=list(mapping)),
			patch.object(frappe, "get_hooks", side_effect=_hooks(mapping)),
		):
			return reg.get_chunker_registry()

	def test_builtins_present(self):
		r = self._registry({})
		self.assertEqual(set(r), {"sentence", "hierarchical"})

	def test_hook_adds_and_cannot_override_builtin(self):
		r = self._registry({"a": {"custom": "x.Y", "sentence": "evil.Chunker"}})
		self.assertEqual(r["custom"], "x.Y")
		self.assertTrue(r["sentence"].endswith("SentenceChunker"))

	def test_duplicate_first_wins(self):
		r = self._registry({"a": {"custom": "a.C"}, "b": {"custom": "b.C"}})
		self.assertEqual(r["custom"], "a.C")

	def test_get_chunker_rejects_non_subclass_and_unknown(self):
		with patch.object(reg, "get_chunker_registry", return_value={"bad": "x.y"}):
			with patch.object(frappe, "get_attr", return_value=object):
				with self.assertRaises(frappe.ValidationError):
					reg.get_chunker("bad")
			with self.assertRaises(frappe.ValidationError):
				reg.get_chunker("nope")

	def test_get_chunker_custom(self):
		with (
			patch.object(reg, "get_chunker_registry", return_value={"fixed": "m.FixedChunker"}),
			patch.object(frappe, "get_attr", return_value=FixedChunker),
		):
			out = reg.get_chunker("fixed").chunk("abc")
		self.assertEqual(out.chunks[0].text, "abc")

	def test_key_for_source(self):
		with patch.object(reg, "get_chunker_registry", return_value={"sentence": "", "custom": ""}):
			self.assertEqual(reg.chunker_key_for_source(SimpleNamespace(chunking_strategy="Parent-Child")), "hierarchical")
			self.assertEqual(reg.chunker_key_for_source(SimpleNamespace(chunking_strategy="Sentence")), "sentence")
			self.assertEqual(reg.chunker_key_for_source(SimpleNamespace(chunking_strategy="custom")), "custom")
			self.assertEqual(reg.chunker_key_for_source(SimpleNamespace(chunking_strategy="zzz")), "sentence")
			self.assertEqual(reg.chunker_key_for_source(SimpleNamespace()), "sentence")


@unittest.skipUnless(HAVE_LLAMA, "llama-index-core not installed")
class TestBuiltinChunkers(unittest.TestCase):
	def _chunker(self, key):
		with patch.object(reg, "get_chunker_registry", return_value=dict(reg._BUILTIN_CHUNKERS)):
			return reg.get_chunker(key)

	def test_hierarchical_shape_and_offsets(self):
		out = self._chunker("hierarchical").chunk(TEXT, parent_size=200, child_size=50, scope="IN-1")
		self.assertTrue(out.parents and out.chunks)
		pids = {p.parent_id for p in out.parents}
		for c in out.chunks:
			self.assertIn(c.metadata["parent_id"], pids)
			self.assertIn("parent_index", c.metadata)
			self.assertEqual(TEXT[c.char_start:c.char_end].strip(), c.text.strip())
		self.assertEqual([c.chunk_index for c in out.chunks], list(range(len(out.chunks))))
		for p in out.parents:
			self.assertEqual(TEXT[p.char_start:p.char_end].strip(), p.text.strip())

	def test_hierarchical_deterministic_ids(self):
		ch = self._chunker("hierarchical")
		a = ch.chunk(TEXT, parent_size=200, child_size=50, scope="IN-1")
		b = ch.chunk(TEXT, parent_size=200, child_size=50, scope="IN-1")
		self.assertEqual([p.parent_id for p in a.parents], [p.parent_id for p in b.parents])

	def test_sentence_flat(self):
		out = self._chunker("sentence").chunk(TEXT, chunk_size=64, chunk_overlap=0)
		self.assertTrue(out.chunks)
		self.assertEqual(out.parents, [])
		self.assertEqual(out.chunks[0].metadata, {})


@unittest.skipUnless(HAVE_LLAMA, "llama-index-core not installed")
class TestCompileLlamaIndex(unittest.TestCase):
	def _tuples(self, mf):
		out = []
		for f in mf.filters:
			if hasattr(f, "filters"):
				out.append((f.condition.value, self._tuples(f)))
			else:
				out.append((f.key, f.operator.value, f.value))
		return out

	def test_empty(self):
		self.assertIsNone(compile_llamaindex(None))
		self.assertEqual(self._tuples(compile_llamaindex(None, scope_pairs=[("ks", "A")])), [("ks", "==", "A")])

	def test_flat_and_scope(self):
		spec = FilterSpec.parse({"and": [
			{"field": "year", "op": "gte", "value": 2024},
			{"field": "dept", "op": "in", "value": ["hr", "it"]},
		]})
		got = self._tuples(compile_llamaindex(spec, scope_pairs=[("ks", "A")]))
		self.assertEqual(got, [("ks", "==", "A"), ("year", ">=", 2024), ("dept", "in", ["hr", "it"])])

	def test_or_nested_under_scope(self):
		spec = FilterSpec.parse({"or": [{"field": "a", "op": "eq", "value": 1}, {"field": "b", "op": "eq", "value": 2}]})
		got = self._tuples(compile_llamaindex(spec, scope_pairs=[("ks", "A")]))
		self.assertEqual(got[0], ("ks", "==", "A"))
		self.assertEqual(got[1][0], "or")

	def test_emulate_in_and_between(self):
		spec = FilterSpec.parse({"and": [
			{"field": "d", "op": "in", "value": ["x", "y"]},
			{"field": "n", "op": "between", "value": [1, 5]},
		]})
		got = self._tuples(compile_llamaindex(spec, emulate_in=True))
		self.assertEqual(got[0][0], "or")
		self.assertEqual(got[1], ("and", [("n", ">=", 1), ("n", "<=", 5)]))

	def test_unsupported_fail_clearly(self):
		for raw in (
			{"not": {"field": "a", "op": "eq", "value": 1}},
			{"field": "a", "op": "exists", "value": True},
			{"field": "a", "op": "contains", "value": "x"},
			{"field": "a", "op": "gt", "value": "2024-01-01"},
			{"field": "a", "op": "eq", "value": None},
		):
			with self.assertRaises(UnsupportedFilterError, msg=raw):
				compile_llamaindex(FilterSpec.parse(raw), backend="t")
		self.assertIsNotNone(compile_llamaindex(FilterSpec.parse({"field": "a", "op": "gt", "value": "2024-01-01"}), typed_date=True))


class TestOpenSearchInstallHint(unittest.TestCase):
	def test_missing_client_raises_hint(self):
		from huf.ai.knowledge.backends import elasticsearch_backend as eb
		from huf.ai.knowledge.backends import opensearch_backend as ob

		with patch.object(ob, "OS_DEPS_AVAILABLE", False):
			with self.assertRaises(frappe.ValidationError) as cm:
				ob.OpenSearchBackend()._check_dependencies()
		self.assertIn("search-engines", str(cm.exception))
		with patch.object(eb, "ES_DEPS_AVAILABLE", False):
			with self.assertRaises(frappe.ValidationError) as cm:
				eb.ElasticsearchBackend()._check_dependencies()
		self.assertIn("search-engines", str(cm.exception))
