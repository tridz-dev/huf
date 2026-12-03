# ruff: noqa: S101
"""Mutation-audit gap tests for lane L16-LOG-SOURCE (channel flag, zvec metric), Track-Item: AUDIT-MUT-2."""

import datetime
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge import retriever
from huf.ai.knowledge.insights import overview, playground
from huf.ai.knowledge.ranking.score_scale import score_scale


def _overview_calls(**kw):
	with (
		patch.object(overview.frappe, "has_permission", return_value=True),
		patch.object(overview, "_health", return_value={}),
		patch.object(overview, "_ingestion", return_value={}),
		patch.object(overview, "_citation_stats", return_value={}),
		patch.object(overview, "_source_types", return_value={}),
		patch.object(overview, "_log_rows", return_value=[]) as lr,
		patch.object(overview, "getdate", return_value=datetime.date(2026, 1, 8)),
		patch.object(overview, "get_datetime", side_effect=lambda d: d),
		patch.object(overview, "add_to_date", return_value="p"),
		patch.object(overview, "daily_series", return_value=[]),
	):
		overview.get_overview(7, **kw)
	return lr.call_args_list


class TestOverviewFlag(unittest.TestCase):
	def test_flag_reaches_both_the_current_and_the_prior_window(self):
		for flag, expected in ((None, False), (0, False), ("0", False), ("", False), (1, True), ("1", True)):
			kw = {} if flag is None else {"include_playground": flag}
			calls = _overview_calls(**kw)
			self.assertEqual(len(calls), 2, flag)
			for call in calls:
				self.assertIs(call.kwargs.get("include_playground"), expected, repr(flag))


class TestZvecMetricOnlyForZvec(unittest.TestCase):
	def _per_source(self, knowledge_type):
		backend = MagicMock()
		backend.search.return_value = []
		with (
			patch.object(
				retriever.frappe,
				"get_doc",
				return_value=MagicMock(status="Ready", knowledge_type=knowledge_type, disabled=0),
			),
			patch.object(retriever.frappe, "has_permission", return_value=True),
			patch.object(retriever, "get_backend", return_value=lambda: backend),
			patch.object(retriever, "_build_backend_config", return_value={"zvec_metric_type": "l2"}),
		):
			return retriever.run_search("q", ["KS"])["stats"]["per_source"][0]

	def test_non_zvec_source_reports_no_metric(self):
		self.assertIsNone(self._per_source("faiss")["metric"])

	def test_zvec_source_reports_its_metric(self):
		self.assertEqual(self._per_source("zvec")["metric"], "l2")


class TestScaleMetricRules(unittest.TestCase):
	def test_inner_product_is_unbounded_and_has_no_suggested_minimum(self):
		s = score_scale("zvec", "ip")
		self.assertEqual((s["kind"], s["max"], s["suggested_min"]), ("inner_product", None, None))

	def test_l2_and_cosine_keep_their_unit_range(self):
		self.assertEqual(
			(score_scale("zvec", "l2")["kind"], score_scale("zvec", "l2")["max"]), ("distance_inverse", 1.0)
		)
		self.assertEqual((score_scale("zvec")["kind"], score_scale("zvec")["max"]), ("cosine", 1.0))
		self.assertEqual(score_scale("zvec", "something-else")["kind"], "cosine")

	def test_metric_only_changes_zvec(self):
		self.assertEqual(score_scale("faiss", "ip")["kind"], "distance_inverse")
		self.assertEqual(score_scale("pgvector", "l2")["kind"], "cosine")
		self.assertEqual(score_scale("sqlite_fts", "ip")["kind"], "bm25")


class TestPlaygroundLogsAnonymously(unittest.TestCase):
	def test_playground_search_never_attributes_the_log_to_an_agent(self):
		outcome = {"results": [], "excluded": [], "errors": [], "stats": {"per_source": [], "latency_ms": 1}}
		with (
			patch.object(playground.frappe, "has_permission", return_value=True),
			patch.object(playground, "run_search", return_value=outcome),
			patch.object(playground, "_log_outcome") as lo,
		):
			playground.playground_search("KS", "hello", top_k=3, min_score=0.2)
		self.assertIsNone(lo.call_args.args[4])
		self.assertEqual(lo.call_args.args[0], "hello")
		self.assertEqual(lo.call_args.args[2], 3)
