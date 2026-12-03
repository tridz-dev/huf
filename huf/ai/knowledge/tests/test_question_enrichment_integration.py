# ruff: noqa: RUF012
"""Bench tests (T02-PR20): retriever substitutes question hits with chunk text; no question text leaks."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import retriever
from huf.ai.knowledge.backends import ChunkResult

SRC = "T02PR20 QA Source"
PARENT = "The retention period is seven years for all invoices."
QUESTION = "How long are invoices kept?"


class _QBackend:
	results: list = []

	def initialize(self, source_name, config):
		self.source_name = source_name

	def search(self, query, top_k=5, filters=None):
		return list(type(self).results)[:top_k]


def _make_source(name):
	if frappe.db.exists("Knowledge Source", name):
		frappe.delete_doc("Knowledge Source", name, force=True)
	doc = frappe.get_doc(
		{
			"doctype": "Knowledge Source",
			"source_name": name,
			"scope": "Global",
			"storage_mode": "Frappe File",
			"knowledge_type": "sqlite_fts",
			"status": "Ready",
			"chunk_size": 512,
			"chunk_overlap": 50,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


class TestQuestionHitRetrieval(IntegrationTestCase):
	def setUp(self):
		self._p = patch.object(retriever, "get_backend", lambda t: _QBackend)
		self._p.start()
		_make_source(SRC)

	def tearDown(self):
		self._p.stop()
		frappe.db.rollback()

	def _search(self, results, **kw):
		_QBackend.results = results
		return retriever.knowledge_search("invoices", knowledge_source=SRC, top_k=5, **kw)

	def test_question_hit_returns_parent_text_only(self):
		q = ChunkResult(
			chunk_id="q1",
			text=QUESTION,
			title="Doc",
			score=0.9,
			metadata={"kind": "question", "parent_chunk_index": 0, "parent_text": PARENT},
		)
		out = self._search([q])
		self.assertEqual([r["text"] for r in out], [PARENT])
		self.assertNotIn(QUESTION, repr(out))

	def test_question_and_real_chunk_dedupe_to_one_row(self):
		real = ChunkResult(chunk_id="c0", text=PARENT, title="Doc", score=0.5, metadata={})
		q = ChunkResult(
			chunk_id="q1",
			text=QUESTION,
			title="Doc",
			score=0.9,
			metadata={"kind": "question", "parent_chunk_index": 0, "parent_text": PARENT},
		)
		out = self._search([real, q])
		self.assertEqual(len(out), 1)
		self.assertEqual(out[0]["text"], PARENT)
		self.assertEqual(out[0]["score"], 0.9)

	def test_question_without_parent_text_is_dropped(self):
		q = ChunkResult(chunk_id="q2", text=QUESTION, title="Doc", score=0.9, metadata={"kind": "question"})
		self.assertEqual(self._search([q]), [])

	def test_plain_chunks_unchanged_regression(self):
		plain = ChunkResult(chunk_id="c1", text="plain chunk", title="Doc", score=0.4, metadata={"a": 1})
		out = self._search([plain])
		self.assertEqual(out[0]["text"], "plain chunk")
		self.assertEqual(out[0]["metadata"], {"a": 1})
		self.assertEqual(out[0]["chunk_id"], "c1")

	def test_substitution_applies_before_result_cap(self):
		hits = [
			ChunkResult(
				chunk_id=f"q{i}",
				text=f"question {i}?",
				title="Doc",
				score=0.9 - i * 0.01,
				metadata={"kind": "question", "parent_text": PARENT},
			)
			for i in range(4)
		]
		out = self._search(hits)
		self.assertEqual(len(out), 1)
		self.assertNotIn("question 0?", repr(out))
		self.assertEqual([r["text"] for r in out], [PARENT])
