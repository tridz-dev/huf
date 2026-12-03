"""Bench-less tests for cross-source de-duplication (B2)."""

import unittest

from huf.ai.knowledge.ranking.dedup import dedup_across_sources
from huf.ai.knowledge.ranking.score_merge import merge_rank


def row(source, title, text, score=1.0):
	return {"source": source, "title": title, "text": text, "score": score}


class TestDedup(unittest.TestCase):
	def test_same_passage_in_two_sources_keeps_best_ranked_and_notes_other(self):
		a = row("A", "Refunds", "Refunds take 5 days.")
		b = row("B", "Refunds", "refunds   take 5 days!")
		out = dedup_across_sources([a, b])
		self.assertEqual(out, [a])
		self.assertEqual(a["also_in"], ["B"])

	def test_three_sources(self):
		rows = [row(s, "T", "same text") for s in "ABC"]
		out = dedup_across_sources(rows)
		self.assertEqual(len(out), 1)
		self.assertEqual(out[0]["also_in"], ["B", "C"])

	def test_different_title_or_text_not_merged(self):
		rows = [row("A", "T1", "x"), row("B", "T2", "x"), row("B", "T1", "y")]
		self.assertEqual(len(dedup_across_sources(rows)), 3)

	def test_same_source_repeats_are_kept(self):
		rows = [row("A", "T", "x"), row("A", "T", "x")]
		self.assertEqual(len(dedup_across_sources(rows)), 2)

	def test_frees_top_slots_after_merge(self):
		rows = [row("A", "Doc", "shared", 0.9), row("B", "Doc", "shared", 0.8), row("B", "Other", "o", 0.7)]
		top = dedup_across_sources(merge_rank(rows, ["A", "B"]))[:2]
		self.assertEqual({r["title"] for r in top}, {"Doc", "Other"})

	def test_empty(self):
		self.assertEqual(dedup_across_sources([]), [])


if __name__ == "__main__":
	unittest.main()
