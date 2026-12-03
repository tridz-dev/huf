"""Knowledge Overview citation hit-rate (Track-Item: STUB-E2E)."""

import json
import unittest

from huf.ai.knowledge.insights.overview import compute_citation_stats


def _run(response, *cites):
	return {
		"response": response,
		"knowledge_citations": json.dumps(
			[{"n": i, "source": s, "title": t, "ref": None, "score": 0.5, "snippet": ""} for i, (s, t) in enumerate(cites, 1)]
		),
	}


class TestCitationStats(unittest.TestCase):
	def test_counts_only_markers_that_name_a_retrieved_passage(self):
		stats = compute_citation_stats([_run("Yes [1] and [7].", ("A", "a.md"), ("A", "b.md"))])
		self.assertEqual((stats["retrieved"], stats["cited"], stats["hit_rate"]), (2, 1, 0.5))

	def test_never_cited_lists_documents_retrieved_but_never_used(self):
		runs = [_run("[1]", ("A", "a.md"), ("B", "b.md")), _run("[1]", ("A", "a.md"), ("B", "b.md"))]
		stats = compute_citation_stats(runs)
		self.assertEqual(stats["never_cited"], [{"source": "B", "title": "b.md", "retrieved": 2}])
		self.assertEqual({r["source"]: r["hit_rate"] for r in stats["by_source"]}, {"A": 1.0, "B": 0.0})

	def test_markdown_links_and_bad_rows_are_ignored(self):
		stats = compute_citation_stats(
			[_run("see [1](https://x)", ("A", "a.md")), {"response": "x", "knowledge_citations": "not json"}]
		)
		self.assertEqual((stats["runs"], stats["cited"]), (1, 0))

	def test_no_runs_is_available_but_empty_not_zero_percent(self):
		stats = compute_citation_stats([])
		self.assertTrue(stats["available"])
		self.assertIsNone(stats["hit_rate"])
