"""Parent expansion on a live bench: parent-child search returns parent text, citations intact."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import indexer, retriever

TEXT = " ".join(f"Sentence number {i} is about topic {i % 7} and keyword zebrafish." for i in range(300))


def _source(**kw):
	doc = frappe.get_doc(
		{"doctype": "Knowledge Source", "source_name": frappe.generate_hash(length=8), "knowledge_type": "sqlite_fts", **kw}
	)
	doc.insert(ignore_permissions=True)
	return doc


class TestParentExpansionIntegration(IntegrationTestCase):
	def setUp(self):
		self._sources = []
		patcher = patch("frappe.enqueue")
		patcher.start()
		self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		for s in self._sources:
			frappe.db.delete("Knowledge Parent Chunk", {"knowledge_source": s})
			frappe.db.delete("Knowledge Input", {"knowledge_source": s})
			frappe.db.delete("Knowledge Source", {"name": s})
		frappe.db.commit()

	def _indexed(self, **kw):
		s = _source(**kw)
		self._sources.append(s.name)
		ki = frappe.get_doc({"doctype": "Knowledge Input", "knowledge_source": s.name, "input_type": "Text", "text": TEXT})
		ki.insert(ignore_permissions=True)
		res = indexer.process_knowledge_input(ki.name, skip_lock=True)
		self.assertEqual(res["status"], "success", res)
		return s

	def test_parent_child_search_returns_parent_text_with_citation_fields(self):
		s = self._indexed(chunking_strategy="Parent-Child", parent_chunk_size=400, child_chunk_size=100)
		results = retriever.knowledge_search("zebrafish", knowledge_source=s.name, top_k=3)
		self.assertTrue(results)
		for r in results:
			self.assertTrue(r["metadata"].get("parent_expanded"))
			self.assertIn(r["metadata"]["matched_child_text"], TEXT)
			self.assertGreater(len(r["text"]), len(r["metadata"]["matched_child_text"]))
			self.assertLessEqual(len(r["text"]), retriever.DEFAULT_MAX_PARENT_CHARS)
			self.assertTrue(r["chunk_id"])
		parent_ids = [r["metadata"]["parent_id"] for r in results]
		self.assertEqual(len(parent_ids), len(set(parent_ids)))

	def test_sentence_source_is_unchanged(self):
		s = self._indexed()
		results = retriever.knowledge_search("zebrafish", knowledge_source=s.name, top_k=3)
		self.assertTrue(results)
		self.assertFalse(any((r["metadata"] or {}).get("parent_expanded") for r in results))

	def test_agent_override_off_returns_child_text(self):
		s = self._indexed(chunking_strategy="Parent-Child", parent_chunk_size=400, child_chunk_size=100)
		with patch.object(retriever, "_agent_expand_overrides", return_value={s.name: "Off"}):
			results = retriever.knowledge_search("zebrafish", knowledge_source=s.name, top_k=3)
		self.assertTrue(results)
		self.assertFalse(any((r["metadata"] or {}).get("parent_expanded") for r in results))

	def test_no_permission_no_parent_text(self):
		s = self._indexed(chunking_strategy="Parent-Child", parent_chunk_size=400, child_chunk_size=100)
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				retriever.knowledge_search("zebrafish", knowledge_source=s.name, top_k=3)
		finally:
			frappe.set_user("Administrator")
