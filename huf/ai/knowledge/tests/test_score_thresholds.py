# ruff: noqa: RUF012
"""Bench tests: Knowledge Source threshold fields, retriever thresholds/merge, tool no-result message."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import retriever, tool
from huf.ai.knowledge.backends import ChunkResult

SRC_FTS = "T02PR4 FTS"
SRC_VEC = "T02PR4 VEC"


class _FakeBackend:
	results: dict = {}
	calls: list = []

	def initialize(self, source_name, config):
		self.source_name = source_name

	def search(self, query, top_k=5, filters=None):
		type(self).calls.append(self.source_name)
		return [
			ChunkResult(chunk_id=f"{self.source_name}-{i}", text=t, title="T", score=s)
			for i, (t, s) in enumerate(type(self).results.get(self.source_name, []))
		]


def _make_source(name, ktype, **extra):
	if frappe.db.exists("Knowledge Source", name):
		frappe.delete_doc("Knowledge Source", name, force=True)
	doc = frappe.get_doc(
		{
			"doctype": "Knowledge Source",
			"source_name": name,
			"scope": "Global",
			"storage_mode": "Frappe File",
			"knowledge_type": ktype,
			"status": "Ready",
			"chunk_size": 512,
			"chunk_overlap": 50,
			**extra,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


class TestKnowledgeSourceFields(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_new_source_defaults_to_normalized(self):
		doc = _make_source(SRC_FTS, "sqlite_fts")
		self.assertEqual(doc.score_threshold_mode, "normalized")
		self.assertFalse(doc.default_min_score)

	def test_existing_blank_row_is_not_rewritten_on_save(self):
		doc = _make_source(SRC_FTS, "sqlite_fts")
		frappe.db.set_value("Knowledge Source", doc.name, "score_threshold_mode", "")
		doc = frappe.get_doc("Knowledge Source", doc.name)
		doc.description = "touch"
		doc.save(ignore_permissions=True)
		self.assertFalse(doc.score_threshold_mode)  # blank == raw, legacy behaviour preserved

	def test_explicit_raw_kept(self):
		doc = _make_source(SRC_FTS, "sqlite_fts", score_threshold_mode="raw")
		self.assertEqual(doc.score_threshold_mode, "raw")


class TestRetrieverThresholds(IntegrationTestCase):
	def setUp(self):
		_FakeBackend.calls = []
		_FakeBackend.results = {
			SRC_FTS: [("fts strong", 12.0), ("fts weak", 2.0)],
			SRC_VEC: [("vec good", 0.9), ("vec meh", 0.1)],
		}
		self.fts = _make_source(SRC_FTS, "sqlite_fts", score_threshold_mode="raw")
		self.vec = _make_source(SRC_VEC, "sqlite_vec", score_threshold_mode="raw", embedding_model="ollama/x", vector_dimension=8)
		self._p = patch.object(retriever, "get_backend", lambda t: _FakeBackend)
		self._p.start()

	def tearDown(self):
		self._p.stop()
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _search(self, **kw):
		return retriever.knowledge_search("q", knowledge_sources=[SRC_FTS, SRC_VEC], top_k=10, **kw)

	def test_default_raw_behaviour_unchanged(self):
		out = retriever.knowledge_search("q", knowledge_source=SRC_FTS, top_k=5)
		self.assertEqual([r["text"] for r in out], ["fts strong", "fts weak"])
		self.assertEqual([r["score"] for r in out], [12.0, 2.0])
		self.assertEqual(out[0]["score_kind"], "bm25")
		self.assertIsNotNone(out[0]["norm_score"])

	def test_mixed_backends_ordered_by_norm_score(self):
		out = self._search()
		self.assertEqual([r["text"] for r in out], ["fts strong", "vec good", "vec meh", "fts weak"])
		self.assertEqual({r["score_kind"] for r in out}, {"bm25", "distance"})

	def test_normalized_threshold_drops_weak(self):
		out = self._search(min_score=0.5, threshold_mode="normalized")
		self.assertEqual([r["text"] for r in out], ["fts strong", "vec good"])

	def test_source_default_min_score_applied(self):
		frappe.db.set_value("Knowledge Source", SRC_FTS, {"default_min_score": 5.0})
		out = retriever.knowledge_search("q", knowledge_source=SRC_FTS)
		self.assertEqual([r["text"] for r in out], ["fts strong"])
		# explicit override wins over the source default
		out = retriever.knowledge_search("q", knowledge_source=SRC_FTS, min_score=1.0)
		self.assertEqual(len(out), 2)

	def test_detailed_reports_excluded_and_best(self):
		d = retriever.knowledge_search_detailed("q", knowledge_source=SRC_VEC, min_score=0.95, threshold_mode="raw")
		self.assertEqual(d["results"], [])
		self.assertEqual(d["excluded"], 2)
		self.assertEqual(d["best_excluded"]["score"], 0.9)

	def test_permission_denied_user_gets_nothing_and_backend_untouched(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			self._search(min_score=0.1)
		self.assertEqual(_FakeBackend.calls, [])


class TestToolNoResult(IntegrationTestCase):
	def setUp(self):
		_FakeBackend.calls = []
		_FakeBackend.results = {SRC_VEC: [("irrelevant secret chunk", 0.1)]}
		self.vec = _make_source(SRC_VEC, "sqlite_vec", score_threshold_mode="normalized",
			default_min_score=0.9, embedding_model="ollama/x", vector_dimension=8)
		self._p = patch.object(retriever, "get_backend", lambda t: _FakeBackend)
		self._p.start()
		self._a = patch.object(tool, "_get_allowed_knowledge_sources", lambda a: [SRC_VEC])
		self._a.start()

	def tearDown(self):
		self._p.stop()
		self._a.stop()
		frappe.db.rollback()

	def test_explicit_message_and_weak_chunks_withheld(self):
		out = tool.handle_knowledge_search("any", "q", SRC_VEC)
		self.assertIn("No sufficiently relevant results", out)
		self.assertIn("1 result(s)", out)
		self.assertIn("Best score:", out)
		self.assertNotIn("irrelevant secret chunk", out)

	def test_without_threshold_results_returned_as_before(self):
		frappe.db.set_value("Knowledge Source", SRC_VEC, "default_min_score", 0)
		out = tool.handle_knowledge_search("any", "q", SRC_VEC)
		self.assertIn("irrelevant secret chunk", out)
		self.assertNotIn("No sufficiently relevant", out)

	def test_genuine_empty_still_uses_old_message(self):
		_FakeBackend.results = {}
		out = tool.handle_knowledge_search("any", "q", SRC_VEC)
		self.assertIn("No relevant results found", out)


class TestNoResultFormatting(IntegrationTestCase):
	def test_bm25_flagged_approximate(self):
		msg = tool.format_below_threshold_message(
			3, {"mode": "normalized", "norm_score": 0.2, "score": 1.0, "score_kind": "bm25"}
		)
		self.assertIn("approximate", msg)
		self.assertIn("0.200", msg)

	def test_no_best(self):
		self.assertIn("2 result(s)", tool.format_below_threshold_message(2, None))
