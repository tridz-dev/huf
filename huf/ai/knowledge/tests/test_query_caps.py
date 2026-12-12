"""Every search entry point shares the Knowledge query caps (L24)."""

import time
import unittest
from unittest.mock import patch

import frappe

from huf.ai.flow.nodes import knowledge as flow_node
from huf.ai.knowledge.api.safe_input import MAX_QUERY_CHARS, MAX_SOURCES, MAX_TOP_K
from huf.ai.knowledge.insights import playground
from huf.ai.knowledge import retriever

def setUpModule():
	"""frappe.throw and _() need a bound site; no database access is used."""
	global _BOUND
	_BOUND = not getattr(frappe.local, "site", None)
	if _BOUND:
		import os

		frappe.init(os.environ.get("HUF_TEST_SITE", "ragllm.localhost"), sites_path="/home/ubuntu/frappe/benches/ragllm/sites")


def tearDownModule():
	if _BOUND:
		frappe.destroy()


_BOUND = False
TOO_LONG = "Search text is too long (limit 2000 characters)."
OUTCOME = {"results": [], "excluded": [], "errors": [], "stats": {"per_source": []}}


def _run(**kw):
	args = {"knowledge_source": "S", "query": "hello", **kw}
	with patch.object(frappe, "has_permission", return_value=True), patch.object(
		playground, "run_search", return_value=OUTCOME
	) as rs, patch.object(
		playground, "get_search_diagnostics", return_value=[]
	):
		out = playground.playground_search(**args)
	return rs, out


class TestPlaygroundCaps(unittest.TestCase):
	def test_boundary_2000_ok_2001_rejected(self):
		rs, _out = _run(query="x" * MAX_QUERY_CHARS)
		self.assertEqual(len(rs.call_args.args[0]), MAX_QUERY_CHARS)
		with self.assertRaises(frappe.ValidationError) as cm:
			_run(query="x" * (MAX_QUERY_CHARS + 1))
		self.assertIn(TOO_LONG, str(cm.exception))

	def test_non_string_query_rejected(self):
		for bad in (123, ["a"], {"a": 1}):
			with self.assertRaises(frappe.ValidationError):
				_run(query=bad)

	def test_top_k_clamped_and_validated(self):
		self.assertEqual(_run(top_k=10**9)[0].call_args.kwargs["top_k"], MAX_TOP_K)
		self.assertEqual(_run(top_k=-5)[0].call_args.kwargs["top_k"], 1)
		with self.assertRaises(frappe.ValidationError):
			_run(top_k="abc")

	def test_filters_size_and_type(self):
		import json

		with self.assertRaises(frappe.ValidationError):
			_run(filters=json.dumps({f"k{i}": 1 for i in range(500)}))
		with self.assertRaises(frappe.ValidationError):
			_run(filters="not json")

	def test_source_count_capped(self):
		_run(sources=[f"s{i}" for i in range(MAX_SOURCES - 1)])
		with self.assertRaises(frappe.ValidationError):
			_run(sources=[f"s{i}" for i in range(MAX_SOURCES + 5)])

	def test_document_filter_capped(self):
		with self.assertRaises(frappe.ValidationError):
			_run(document_filter="d" * 5000)

	def test_huge_query_rejected_fast_before_any_work(self):
		t = time.monotonic()
		with self.assertRaises(frappe.ValidationError):
			_run(query="word " * 20_000)  # 100k chars
		self.assertLess(time.monotonic() - t, 1)


class TestReviewGaps(unittest.TestCase):
	def test_non_text_document_filter_is_a_validation_error(self):
		with self.assertRaises(frappe.ValidationError):
			_run(document_filter=["a"])

	def test_knowledge_search_caps_source_count(self):
		with patch.object(frappe, "has_permission", return_value=True), patch.object(
			retriever, "_knowledge_search", return_value=[]
		) as ks:
			retriever.knowledge_search("q", knowledge_sources=[f"s{i}" for i in range(MAX_SOURCES)])
			self.assertTrue(ks.called)
			with self.assertRaises(frappe.ValidationError):
				retriever.knowledge_search("q", knowledge_sources=[f"s{i}" for i in range(MAX_SOURCES + 1)])


class TestTestSearchEndpoint(unittest.TestCase):
	def test_rejects_long_query_before_searching(self):
		from huf.huf.doctype.knowledge_source import knowledge_source as ks

		with patch.object(frappe, "has_permission", return_value=True), patch(
			"huf.ai.knowledge.insights.playground.playground_search"
		) as ps:
			with self.assertRaises(frappe.ValidationError):
				ks.test_search("S", "x" * 100_000)
			ps.assert_not_called()


class TestCheapLegs(unittest.TestCase):
	def test_run_search_backstop_cuts_query(self):
		from unittest.mock import MagicMock

		backend = MagicMock()
		backend.search.return_value = []
		doc = MagicMock(status="Ready", disabled=0, knowledge_type="faiss")
		with patch.object(retriever.frappe, "get_doc", return_value=doc), patch.object(
			retriever.frappe, "has_permission", return_value=True
		), patch.object(retriever, "get_backend", return_value=lambda: backend), patch.object(
			retriever, "_build_backend_config", return_value={}
		):
			retriever.run_search("y" * 100_000, ["S"])
		self.assertEqual(len(backend.search.call_args.args[0]), MAX_QUERY_CHARS)


class _Ctx:
	def resolve(self, v):
		return v


class TestFlowNode(unittest.TestCase):
	def test_node_cuts_query(self):
		with patch.object(flow_node, "_ai_block", return_value=None), patch.object(
			flow_node, "_source_error", return_value=None
		), patch.object(flow_node, "knowledge_search", return_value=[]) as ks:
			out = flow_node.exec_knowledge_search(
				{}, {"query": "q" * 100_000, "knowledge_source": "S"}, _Ctx(), None
			)
		self.assertEqual(out["status"], "success")
		self.assertEqual(len(ks.call_args.kwargs["query"]), MAX_QUERY_CHARS)
