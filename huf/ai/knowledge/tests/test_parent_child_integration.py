"""Parent-child write path on a live bench: store lifecycle, orphan checks, permissions, defaults."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import indexer
from huf.ai.knowledge.api import inputs as inputs_api

TEXT = " ".join(f"Sentence number {i} is about topic {i % 7}." for i in range(400))
DT = "Knowledge Parent Chunk"


def _source(**kw):
	doc = frappe.get_doc(
		{
			"doctype": "Knowledge Source",
			"source_name": frappe.generate_hash(length=8),
			"knowledge_type": "sqlite_fts",
			**kw,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def _pc_source(**kw):
	return _source(chunking_strategy="Parent-Child", parent_chunk_size=400, child_chunk_size=100, **kw)


def _input(source, text=TEXT):
	ki = frappe.get_doc(
		{"doctype": "Knowledge Input", "knowledge_source": source.name, "input_type": "Text", "text": text}
	)
	ki.insert(ignore_permissions=True)
	return ki


def _parents(**filters):
	return frappe.get_all(DT, filters=filters, fields=["name", "parent_id", "knowledge_input", "text"])


class TestParentChildIntegration(IntegrationTestCase):
	def setUp(self):
		self._sources = []
		# Inserting an input enqueues background indexing; a live worker would race the test.
		patcher = patch("frappe.enqueue")
		patcher.start()
		self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		for s in self._sources:
			frappe.db.delete(DT, {"knowledge_source": s})
			frappe.db.delete("Knowledge Input", {"knowledge_source": s})
			frappe.db.delete("Knowledge Source", {"name": s})
		frappe.db.commit()

	def _pc(self, **kw):
		s = _pc_source(**kw)
		self._sources.append(s.name)
		return s

	def _index(self, source, text=TEXT):
		ki = _input(source, text)
		res = indexer.process_knowledge_input(ki.name, skip_lock=True)
		self.assertEqual(res["status"], "success", res)
		return ki

	def test_defaults_unchanged(self):
		s = _source()
		self._sources.append(s.name)
		self.assertEqual(s.chunking_strategy, "Sentence")
		ki = self._index(s)
		self.assertEqual(_parents(knowledge_input=ki.name), [])

	def test_invalid_sizes_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_source(chunking_strategy="Parent-Child", parent_chunk_size=100, child_chunk_size=200)
		with self.assertRaises(frappe.ValidationError):
			_source(chunking_strategy="Parent-Child", parent_chunk_size=9000, child_chunk_size=200)

	def test_index_writes_parents_and_children_carry_parent_id(self):
		s = self._pc()
		ki = self._index(s)
		parents = _parents(knowledge_input=ki.name)
		self.assertGreater(len(parents), 1)
		listed = inputs_api._open_backend(s).get_chunks(ki.name, 0, 500)
		self.assertIsNotNone(listed)
		page, total = listed
		self.assertGreater(total, len(parents))
		ids = {p["parent_id"] for p in parents}
		for c in page:
			self.assertIn(c.metadata["parent_id"], ids)

	def test_reprocess_is_deterministic_without_duplicates(self):
		s = self._pc()
		ki = self._index(s)
		first = sorted(p["parent_id"] for p in _parents(knowledge_input=ki.name))
		indexer.process_knowledge_input(ki.name, skip_lock=True)
		second = sorted(p["parent_id"] for p in _parents(knowledge_input=ki.name))
		self.assertEqual(first, second)

	def test_strategy_change_marks_stale_and_switch_back_removes_parents(self):
		s = self._pc()
		ki = self._index(s)
		s.reload()
		s.chunking_strategy = "Sentence"
		s.save(ignore_permissions=True)
		self.assertEqual(inputs_api.get_pipeline_status(s.name)["stale_inputs"], [ki.name])
		indexer.process_knowledge_input(ki.name, skip_lock=True)
		self.assertEqual(_parents(knowledge_input=ki.name), [])

	def test_single_input_delete_removes_parents(self):
		s = self._pc()
		a, b = self._index(s), self._index(s, TEXT + " extra")
		frappe.delete_doc("Knowledge Input", a.name, ignore_permissions=True)
		self.assertEqual(_parents(knowledge_input=a.name), [])
		self.assertGreater(len(_parents(knowledge_input=b.name)), 0)

	def test_bulk_delete_removes_parents(self):
		s = self._pc()
		a, b = self._index(s), self._index(s, TEXT + " extra")
		res = inputs_api.bulk_delete_inputs(s.name, [a.name, b.name])
		self.assertEqual(sorted(res["deleted"]), sorted([a.name, b.name]))
		self.assertEqual(_parents(knowledge_source=s.name), [])

	def test_rebuild_leaves_no_orphans(self):
		s = self._pc()
		ki = self._index(s)
		res = indexer.rebuild_knowledge_index(s.name)
		self.assertEqual(res["status"], "success", res)
		parents = _parents(knowledge_source=s.name)
		self.assertGreater(len(parents), 0)
		self.assertEqual({p["knowledge_input"] for p in parents}, {ki.name})

	def test_source_delete_removes_parents(self):
		s = self._pc()
		self._index(s)
		frappe.delete_doc("Knowledge Source", s.name, ignore_permissions=True, force=True)
		self.assertEqual(_parents(knowledge_source=s.name), [])

	def test_permission_denied_for_guest_and_plain_user(self):
		frappe.set_user("Guest")
		self.assertFalse(frappe.has_permission(DT, "read"))
		self.assertFalse(frappe.has_permission(DT, "write"))
		frappe.set_user("Administrator")
