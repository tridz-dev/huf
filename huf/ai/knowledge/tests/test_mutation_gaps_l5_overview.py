"""Mutation-audit gap tests for lane L5-INSIGHTS (overview wiring, query grouping, playground), Track-Item: AUDIT-MUT-2."""

import unittest
from unittest.mock import patch

from huf.ai.knowledge.insights import overview, playground
from huf.ai.knowledge.insights.retrieval_log import group_key, query_hash


class TestQueryGrouping(unittest.TestCase):
	def test_hash_ignores_case_punctuation_and_spacing(self):
		self.assertEqual(query_hash("Refund timing?"), query_hash("refund   TIMING"))
		self.assertEqual(query_hash("refund-timing"), query_hash("refund timing."))
		self.assertNotEqual(query_hash("refund timing"), query_hash("refund policy"))

	def test_group_key_shape(self):
		self.assertEqual(group_key("  Refund,  timing?! "), "refund timing")
		self.assertEqual(group_key(None), "")


class TestOverviewWiresSourceTypes(unittest.TestCase):
	def test_get_overview_judges_misses_by_each_sources_backend_floor(self):
		row = {
			"query_text": "refund timing",
			"query_hash": "h",
			"knowledge_source": "F",
			"result_count": 3,
			"top_score": 0.30,
			"creation": "2026-12-02 10:00:00",
			"agent": None,
			"run_id": None,
		}
		with (
			patch.object(overview.frappe, "has_permission", return_value=True),
			patch.object(overview, "_health", return_value={}),
			patch.object(overview, "_ingestion", return_value={}),
			patch.object(overview, "_log_rows", return_value=[row]),
			patch.object(overview, "_source_types", return_value={"F": "faiss"}),
			patch.object(overview, "usage_by_agent", return_value={}),
			patch.object(overview, "_citation_stats", return_value={}),
		):
			out = overview.get_overview(7)
		self.assertEqual([m["query"] for m in out["missed"]["rows"]], ["refund timing"])
		self.assertEqual(out["missed"]["rows"][0]["kind"], "low_score")

	def test_source_types_maps_name_to_knowledge_type(self):
		rows = [{"name": "A", "knowledge_type": "faiss"}, {"name": "B", "knowledge_type": "chroma"}]
		with patch.object(overview.frappe, "get_list", return_value=rows):
			self.assertEqual(overview._source_types(), {"A": "faiss", "B": "chroma"})


class TestPlaygroundScaleMap(unittest.TestCase):
	def test_response_carries_score_scales_by_source(self):
		stats = {
			"per_source": [
				{"source": "F", "knowledge_type": "faiss", "skipped": None},
				{"source": "K", "knowledge_type": "sqlite_fts", "skipped": None},
			]
		}
		with (
			patch.object(playground.frappe, "has_permission", return_value=True),
			patch.object(
				playground, "run_search", return_value={"results": [], "excluded": [], "stats": stats}
			),
			patch.object(playground, "get_search_diagnostics", return_value=[]),
			patch.object(playground, "_log_outcome", create=True),  # present once L16 lands
		):
			out = playground.playground_search("F", "q")
		self.assertEqual(out["score_scales"]["F"]["kind"], "distance_inverse")
		self.assertEqual(out["score_scales"]["F"]["suggested_min"], 0.55)
		self.assertEqual(out["score_scales"]["K"]["kind"], "bm25")
