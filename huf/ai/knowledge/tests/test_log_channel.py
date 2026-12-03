# ruff: noqa: S101
"""Bench-less tests for the retrieval log channel and the zvec score_kind (L16)."""

import json
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge import retriever
from huf.ai.knowledge.insights import overview, playground
from huf.ai.knowledge.insights import retrieval_log as rl
from huf.ai.knowledge.ranking.score_scale import score_scale


class TestWriteLogChannel(unittest.TestCase):
	def _doc(self, **kw):
		with patch.object(rl.frappe, "get_doc") as gd:
			rl.write_log(query="q", source="KS", result_count=1, top_score=0.9, latency_ms=3, **kw)
		return gd.call_args[0][0]

	def test_default_channel_is_agent(self):
		self.assertEqual(self._doc()["channel"], "agent")

	def test_playground_channel_is_written(self):
		self.assertEqual(self._doc(channel="playground")["channel"], "playground")

	def test_unknown_channel_falls_back_to_agent(self):
		self.assertEqual(self._doc(channel="evil")["channel"], "agent")


class TestPlaygroundLogs(unittest.TestCase):
	def test_playground_search_logs_with_playground_channel(self):
		outcome = {
			"results": [],
			"excluded": [],
			"errors": [],
			"stats": {"per_source": [], "latency_ms": 1},
		}
		with (
			patch.object(playground.frappe, "has_permission", return_value=True),
			patch.object(playground, "run_search", return_value=outcome),
			patch.object(playground, "_log_outcome") as lo,
		):
			playground.playground_search("KS", "hello")
		self.assertEqual(lo.call_args.kwargs.get("channel"), "playground")

	def test_log_outcome_passes_channel_to_write_log(self):
		outcome = {
			"results": [{"source": "KS", "score": 0.8}],
			"excluded": [],
			"stats": {"per_source": [{"source": "KS", "skipped": None, "latency_ms": 2}]},
		}
		with patch.object(retriever, "write_log") as wl, patch.object(retriever.frappe, "flags", MagicMock(huf_current_agent_run_id=None)):
			retriever._log_outcome("q", outcome, 5, None, None, channel="playground")
			retriever._log_outcome("q", outcome, 5, None, None)
		self.assertEqual(wl.call_args_list[0].kwargs["channel"], "playground")
		self.assertEqual(wl.call_args_list[1].kwargs["channel"], "agent")


class TestOverviewFilter(unittest.TestCase):
	def _filters(self, **kw):
		with patch.object(overview.frappe, "get_list", return_value=[]) as gl:
			overview._log_rows("2026-01-01", **kw)
		return gl.call_args.kwargs["filters"]

	def test_default_excludes_playground_including_null(self):
		self.assertIn(["channel", "!=", "playground"], self._filters())

	def test_include_playground_drops_the_filter(self):
		self.assertNotIn(["channel", "!=", "playground"], self._filters(include_playground=True))

	def test_get_overview_threads_param(self):
		with (
			patch.object(overview.frappe, "has_permission", return_value=True),
			patch.object(overview, "_health", return_value={}),
			patch.object(overview, "_ingestion", return_value={}),
			patch.object(overview, "_citation_stats", return_value={}),
			patch.object(overview, "_source_types", return_value={}),
			patch.object(overview, "_log_rows", return_value=[]) as lr,
			patch.object(overview, "getdate", return_value=__import__("datetime").date(2026, 1, 8)),
			patch.object(overview, "get_datetime", side_effect=lambda d: d),
			patch.object(overview, "add_to_date", return_value="p"),
			patch.object(overview, "daily_series", return_value=[]),
		):
			overview.get_overview(7)
			self.assertFalse(lr.call_args.kwargs.get("include_playground"))
			overview.get_overview(7, include_playground="1")
			self.assertTrue(lr.call_args.kwargs.get("include_playground"))

	def test_doctype_has_channel_select(self):
		import os

		p = os.path.join(os.path.dirname(rl.__file__), "..", "..", "..", "huf", "doctype", "knowledge_retrieval_log", "knowledge_retrieval_log.json")
		f = {x["fieldname"]: x for x in json.load(open(p))["fields"]}
		self.assertEqual(f["channel"]["fieldtype"], "Select")
		self.assertEqual(f["channel"]["options"], "agent\nplayground")
		self.assertEqual(f["channel"]["default"], "agent")


class TestZvecScoreKind(unittest.TestCase):
	def test_metrics(self):
		self.assertEqual(score_scale("zvec")["kind"], "cosine")
		self.assertEqual(score_scale("zvec", "cosine")["kind"], "cosine")
		self.assertEqual(score_scale("zvec", "L2")["kind"], "distance_inverse")
		self.assertEqual(score_scale("zvec", "ip")["kind"], "inner_product")
		self.assertEqual(score_scale("faiss", "l2")["kind"], "distance_inverse")

	def test_run_search_reports_zvec_metric(self):
		backend = MagicMock()
		backend.search.return_value = []
		with (
			patch.object(retriever.frappe, "get_doc", return_value=MagicMock(status="Ready", knowledge_type="zvec", disabled=0)),
			patch.object(retriever.frappe, "has_permission", return_value=True),
			patch.object(retriever, "get_backend", return_value=lambda: backend),
			patch.object(retriever, "_build_backend_config", return_value={"zvec_metric_type": "l2"}),
		):
			out = retriever.run_search("q", ["KS"])
		self.assertEqual(out["stats"]["per_source"][0]["metric"], "l2")

	def test_playground_score_kind_uses_metric(self):
		outcome = {
			"results": [], "excluded": [], "errors": [],
			"stats": {"per_source": [{"source": "KS", "knowledge_type": "zvec", "metric": "l2", "skipped": None, "latency_ms": 1}], "latency_ms": 1},
		}
		with (
			patch.object(playground.frappe, "has_permission", return_value=True),
			patch.object(playground, "run_search", return_value=outcome),
			patch.object(playground, "_log_outcome"),
			patch.object(playground, "get_search_diagnostics", return_value=[]),
		):
			out = playground.playground_search("KS", "hello")
		self.assertEqual(out["stats"]["per_source"][0]["score_kind"], "distance_inverse")
