"""Parent-child chunking: hierarchy shape, offsets, ids, hash compat, store lifecycle."""

import types
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge import parent_store
from huf.ai.knowledge.chunkers.hierarchical import build_hierarchy, make_parent_id
from huf.ai.knowledge.pipeline.runner import compute_pipeline_hash, source_pipeline_hash

TEXT = " ".join(f"Sentence number {i} talks about topic {i % 7}." for i in range(300))


class TestHierarchy(unittest.TestCase):
	def test_shape_and_linkage(self):
		h = build_hierarchy(TEXT, parent_size=256, child_size=64, scope="IN-1")
		self.assertGreater(len(h.parents), 1)
		self.assertGreater(len(h.children), len(h.parents))
		ids = {p.parent_id for p in h.parents}
		self.assertEqual(len(ids), len(h.parents))
		for c in h.children:
			self.assertIn(c.parent_id, ids)
		self.assertEqual([c.chunk_index for c in h.children], list(range(len(h.children))))

	def test_offsets_within_parent(self):
		h = build_hierarchy(TEXT, parent_size=256, child_size=64, scope="IN-1")
		by_id = {p.parent_id: p for p in h.parents}
		for c in h.children:
			p = by_id[c.parent_id]
			self.assertGreaterEqual(c.char_start, p.char_start)
			self.assertLessEqual(c.char_end, p.char_end)

	def test_deterministic_ids(self):
		a = build_hierarchy(TEXT, 256, 64, scope="IN-1")
		b = build_hierarchy(TEXT, 256, 64, scope="IN-1")
		self.assertEqual([p.parent_id for p in a.parents], [p.parent_id for p in b.parents])
		c = build_hierarchy(TEXT, 256, 64, scope="IN-2")
		self.assertNotEqual(a.parents[0].parent_id, c.parents[0].parent_id)

	def test_empty_and_invalid(self):
		self.assertEqual(build_hierarchy("  ", 256, 64).parents, [])
		with self.assertRaises(ValueError):
			build_hierarchy("abc", 64, 64)

	def test_make_parent_id_stable(self):
		self.assertEqual(make_parent_id("s", 0, 0, 5, "x"), make_parent_id("s", 0, 0, 5, "x"))


class TestHashCompat(unittest.TestCase):
	def test_sentence_hash_unchanged(self):
		self.assertEqual(compute_pipeline_hash([], 512, 50), compute_pipeline_hash([], 512, 50, None))

	def test_strategy_changes_hash(self):
		sent = types.SimpleNamespace(
			pipeline_stages=[], chunk_size=512, chunk_overlap=50, chunking_strategy="Sentence"
		)
		pc = types.SimpleNamespace(
			pipeline_stages=[], chunk_size=512, chunk_overlap=50,
			chunking_strategy="Parent-Child", parent_chunk_size=2048, child_chunk_size=512,
		)  # fmt: skip
		pc2 = types.SimpleNamespace(**{**vars(pc), "child_chunk_size": 256})
		legacy = types.SimpleNamespace(pipeline_stages=[], chunk_size=512, chunk_overlap=50)
		self.assertEqual(source_pipeline_hash(sent), source_pipeline_hash(legacy))
		self.assertNotEqual(source_pipeline_hash(sent), source_pipeline_hash(pc))
		self.assertNotEqual(source_pipeline_hash(pc), source_pipeline_hash(pc2))


class TestParentRows(unittest.TestCase):
	def test_pages_and_guard(self):
		h = build_hierarchy(TEXT, 256, 64, scope="IN-1")
		offsets = [[0, 1], [len(TEXT) // 2, 2]]
		rows = parent_store.parent_rows(h.parents, offsets)
		self.assertEqual(rows[0]["page_start"], 1)
		self.assertEqual(rows[-1]["page_end"], 2)
		big = types.SimpleNamespace(
			parent_id="x", parent_index=0, char_start=0, char_end=1, text="a" * 300000
		)
		self.assertEqual(len(parent_store.parent_rows([big])[0]["text"]), 100_000)
		self.assertIsNone(parent_store.parent_rows([big])[0]["page_start"])


class TestWriteBatches(unittest.TestCase):
	def test_batched_insert_after_delete(self):
		rows = [
			{"parent_id": str(i), "parent_index": i, "char_start": 0, "char_end": 1, "text": "t"}
			for i in range(1100)
		]
		with patch.object(parent_store, "frappe") as fr:
			fr.session.user = "u"
			n = parent_store.write_parents("KS", "KI", rows)
		self.assertEqual(n, 1100)
		fr.db.delete.assert_called_once_with("Knowledge Parent Chunk", {"knowledge_input": "KI"})
		self.assertEqual(fr.db.bulk_insert.call_count, 3)


class TestHooksCleanup(unittest.TestCase):
	def test_input_deleted_removes_parents_even_if_backend_fails(self):
		import huf.ai.knowledge.hooks as hooks

		with (
			patch.object(parent_store, "frappe") as fr,
			patch.object(hooks.frappe, "get_doc", side_effect=RuntimeError),
			patch.object(hooks.frappe, "log_error"),
		):
			hooks.on_knowledge_input_deleted(
				types.SimpleNamespace(name="KI", knowledge_source="KS"), "on_trash"
			)
		fr.db.delete.assert_called_with("Knowledge Parent Chunk", {"knowledge_input": "KI"})

	def test_source_deleted_removes_parents(self):
		import huf.ai.knowledge.hooks as hooks

		with patch.object(parent_store, "frappe") as fr:
			hooks.on_knowledge_source_deleted(types.SimpleNamespace(name="KS"), "on_trash")
		fr.db.delete.assert_called_with("Knowledge Parent Chunk", {"knowledge_source": "KS"})
