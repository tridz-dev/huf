# ruff: noqa: RUF012
"""Bench tests: rerank fields/validation, retriever integration with a stubbed LiteLLM call."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import retriever, tool
from huf.ai.knowledge.backends import ChunkResult

SRC_A = "T02PR5 A"
SRC_B = "T02PR5 B"


class _FakeBackend:
	results: dict = {}
	last_top_k: dict = {}

	def initialize(self, source_name, config):
		self.source_name = source_name

	def search(self, query, top_k=5, filters=None):
		type(self).last_top_k[self.source_name] = top_k
		return [
			ChunkResult(chunk_id=f"{self.source_name}-{i}", text=t, title="T", score=s)
			for i, (t, s) in enumerate(type(self).results.get(self.source_name, []))
		][:top_k]


class _Resp:
	def __init__(self, results):
		self.results = results


def _make_source(name, **extra):
	if frappe.db.exists("Knowledge Source", name):
		frappe.delete_doc("Knowledge Source", name, force=True)
	doc = frappe.get_doc(
		{
			"doctype": "Knowledge Source", "source_name": name, "scope": "Global",
			"storage_mode": "Frappe File", "knowledge_type": "sqlite_fts", "status": "Ready",
			"chunk_size": 512, "chunk_overlap": 50, **extra,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def _rerank_kw(**extra):
	return {"rerank_enabled": 1, "rerank_model": "cohere/rerank-x", "rerank_allow_external": 1, **extra}


class TestRerankDocType(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_defaults_off(self):
		doc = _make_source(SRC_A)
		self.assertFalse(doc.rerank_enabled)
		self.assertEqual(doc.rerank_candidates, 30)

	def test_enabled_requires_model(self):
		with self.assertRaises(frappe.ValidationError):
			_make_source(SRC_A, rerank_enabled=1, rerank_allow_external=1)

	def test_external_consent_required(self):
		with self.assertRaises(frappe.ValidationError):
			_make_source(SRC_A, rerank_enabled=1, rerank_model="m")

	def test_min_score_range(self):
		with self.assertRaises(frappe.ValidationError):
			_make_source(SRC_A, **_rerank_kw(rerank_min_score=1.5))

	def test_agent_knowledge_field(self):
		self.assertEqual(frappe.get_meta("Agent Knowledge").get_field("rerank_enabled").fieldtype, "Select")


class TestRetrieverRerank(IntegrationTestCase):
	def setUp(self):
		_FakeBackend.results = {
			SRC_A: [("a1", 0.9), ("a2", 0.8), ("a3", 0.7)],
			SRC_B: [("b1", 0.85), ("b2", 0.6)],
		}
		_FakeBackend.last_top_k = {}
		self._p = patch.object(retriever, "get_backend", lambda t: _FakeBackend)
		self._p.start()

	def tearDown(self):
		self._p.stop()
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _stub(self, rows):
		return patch("litellm.rerank", return_value=_Resp(rows))

	def test_off_by_default_no_call_and_unchanged_fetch(self):
		_make_source(SRC_A)
		with patch("litellm.rerank") as m:
			out = retriever.knowledge_search("q", knowledge_source=SRC_A, top_k=2)
		m.assert_not_called()
		self.assertEqual([r["text"] for r in out], ["a1", "a2"])
		self.assertEqual(_FakeBackend.last_top_k[SRC_A], 2)

	def test_rerank_orders_multi_source_once(self):
		_make_source(SRC_A, **_rerank_kw(rerank_candidates=10))
		_make_source(SRC_B)
		# merged order is a1(.9) b1(.85) a2 a3 b2 -> reranker prefers index 3 then 1
		with self._stub([{"index": 3, "relevance_score": 0.95}, {"index": 1, "relevance_score": 0.5}]) as m:
			out = retriever.knowledge_search("q", knowledge_sources=[SRC_A, SRC_B], top_k=2)
		self.assertEqual(m.call_count, 1)
		self.assertEqual([r["text"] for r in out], ["a3", "b1"])
		self.assertEqual(out[0]["score_kind"], "rerank")
		self.assertEqual(_FakeBackend.last_top_k[SRC_A], 10)

	def test_min_score_filters_and_counts_excluded(self):
		_make_source(SRC_A, **_rerank_kw(rerank_min_score=0.6))
		with self._stub([{"index": 0, "relevance_score": 0.9}, {"index": 1, "relevance_score": 0.2}]):
			out = retriever.knowledge_search_detailed("q", knowledge_source=SRC_A, top_k=5)
		self.assertEqual([r["text"] for r in out["results"]], ["a1"])
		self.assertEqual(out["excluded"], 1)
		self.assertTrue(out["rerank"]["applied"])

	def test_provider_failure_falls_back_to_original_order(self):
		_make_source(SRC_A, **_rerank_kw())
		with patch("litellm.rerank", side_effect=RuntimeError("provider down")):
			out = retriever.knowledge_search_detailed("q", knowledge_source=SRC_A, top_k=2)
		self.assertEqual([r["text"] for r in out["results"]], ["a1", "a2"])
		self.assertEqual(out["rerank"]["skipped_reason"], "error")

	def test_timeout_falls_back(self):
		import time

		_make_source(SRC_A, **_rerank_kw(rerank_timeout_ms=50))
		with patch("litellm.rerank", side_effect=lambda **kw: time.sleep(0.5)):
			out = retriever.knowledge_search_detailed("q", knowledge_source=SRC_A, top_k=2)
		self.assertEqual([r["text"] for r in out["results"]], ["a1", "a2"])
		self.assertEqual(out["rerank"]["skipped_reason"], "timeout")

	def test_external_not_allowed_at_runtime_blocks_call(self):
		doc = _make_source(SRC_A, **_rerank_kw())
		frappe.db.set_value("Knowledge Source", doc.name, "rerank_allow_external", 0)
		with patch("litellm.rerank") as m:
			out = retriever.knowledge_search_detailed("q", knowledge_source=SRC_A, top_k=2)
		m.assert_not_called()
		self.assertEqual(out["rerank"]["skipped_reason"], "external_not_allowed")
		self.assertEqual([r["text"] for r in out["results"]], ["a1", "a2"])

	def test_permission_denied_source_not_reranked_or_sent(self):
		_make_source(SRC_A, **_rerank_kw())
		frappe.set_user("Guest")
		with patch("litellm.rerank") as m:
			with self.assertRaises(frappe.PermissionError):
				retriever.knowledge_search("q", knowledge_source=SRC_A, top_k=2)
		m.assert_not_called()

	def test_agent_override_off_disables(self):
		_make_source(SRC_A, **_rerank_kw())
		with patch.object(retriever, "_agent_rerank_overrides", return_value={SRC_A: "Off"}), patch(
			"litellm.rerank"
		) as m:
			out = retriever.knowledge_search("q", knowledge_source=SRC_A, top_k=2, agent_name="X")
		m.assert_not_called()
		self.assertEqual([r["text"] for r in out], ["a1", "a2"])

	def test_agent_override_on_enables_source_config(self):
		doc = _make_source(SRC_A, rerank_model="cohere/rerank-x", rerank_allow_external=1)
		self.assertFalse(doc.rerank_enabled)
		with patch.object(retriever, "_agent_rerank_overrides", return_value={SRC_A: "On"}), self._stub(
			[{"index": 2, "relevance_score": 0.9}]
		) as m:
			out = retriever.knowledge_search("q", knowledge_source=SRC_A, top_k=2, agent_name="X")
		self.assertEqual(m.call_count, 1)
		self.assertEqual([r["text"] for r in out], ["a3"])

	def test_mixed_config_first_source_wins(self):
		_make_source(SRC_A, **_rerank_kw(rerank_model="model-a"))
		_make_source(SRC_B, **_rerank_kw(rerank_model="model-b"))
		with self._stub([{"index": 0, "relevance_score": 0.9}]) as m:
			retriever.knowledge_search("q", knowledge_sources=[SRC_B, SRC_A], top_k=2)
		self.assertEqual(m.call_args.kwargs["model"], "model-b")

	def test_tool_passes_agent_name(self):
		captured = {}

		def fake_search(**kw):
			captured.update(kw)
			return []

		with patch.object(tool, "_get_allowed_knowledge_sources", return_value=[SRC_A]), patch.object(
			tool, "_knowledge_search", side_effect=fake_search
		), patch.object(tool, "get_search_diagnostics", return_value=[]):
			tool.handle_knowledge_search("AgentX", "q")
		# The tool passes the agent for logging; it also selects its rerank/expand overrides.
		self.assertEqual(captured.get("agent"), "AgentX")
