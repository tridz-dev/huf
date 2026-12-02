"""Bench-less tests for cross-source score normalisation."""

import unittest

from huf.ai.knowledge.ranking.score_merge import merge_rank


def rows(source, scores):
	return [{"source": source, "score": s, "chunk_id": f"{source}{i}"} for i, s in enumerate(scores)]


class TestMergeRank(unittest.TestCase):
	def test_three_sources_mismatched_scales_all_contribute(self):
		bm25, cos, rrf = rows("bm25", [3.2, 2.9, 2.5]), rows("cos", [0.43, 0.4]), rows("rrf", [0.033, 0.03])
		top = merge_rank(bm25 + cos + rrf, ["bm25", "cos", "rrf"])[:3]
		self.assertEqual({r["source"] for r in top}, {"bm25", "cos", "rrf"})

	def test_raw_scores_untouched(self):
		out = merge_rank(rows("a", [3.0]) + rows("b", [0.03]), ["a", "b"])
		self.assertEqual(sorted(r["score"] for r in out), [0.03, 3.0])

	def test_single_source_sorted_by_raw_score(self):
		out = merge_rank(rows("a", [0.1, 0.9, 0.5]), ["a"])
		self.assertEqual([r["score"] for r in out], [0.9, 0.5, 0.1])

	def test_ties_follow_source_order(self):
		out = merge_rank(rows("b", [1.0]) + rows("a", [1.0]), ["a", "b"])
		self.assertEqual([r["source"] for r in out], ["a", "b"])

	def test_empty(self):
		self.assertEqual(merge_rank([], ["a"]), [])

	def test_empty_source_ignored(self):
		out = merge_rank(rows("a", [0.2, 0.9]), ["a", "b"])
		self.assertEqual([r["score"] for r in out], [0.9, 0.2])

	def test_backend_rank_beats_raw_score_within_a_source(self):
		# sqlite_hybrid fuses keyword hits ahead of a higher-similarity row; the score must not undo it.
		r = rows("a", [0.4, 0.6, 0.5])
		for i, row in enumerate(r):
			row["backend_rank"] = i
		self.assertEqual([x["chunk_id"] for x in merge_rank(r, ["a"])], ["a0", "a1", "a2"])
		b = rows("b", [0.9])
		b[0]["backend_rank"] = 0
		out = merge_rank(r + b, ["a", "b"])
		self.assertEqual([x["chunk_id"] for x in out if x["source"] == "a"], ["a0", "a1", "a2"])

	def test_within_source_order_preserved(self):
		out = merge_rank(rows("a", [3, 2, 1]) + rows("b", [0.3, 0.2]), ["a", "b"])
		self.assertEqual([r["chunk_id"] for r in out if r["source"] == "a"], ["a0", "a1", "a2"])


def chunk(source, score, title, text, i=0):
	return {"source": source, "score": score, "chunk_id": f"{source}{i}", "title": title, "text": text}


class TestMergeDedupAndTies(unittest.TestCase):
	def test_same_passage_from_two_sources_fills_one_slot(self):
		a = [chunk("a", 0.9, "Doc", "Same passage text.")]
		b = [chunk("b", 0.8, "Doc", "same  passage TEXT"), chunk("b", 0.5, "Other", "different", 1)]
		out = merge_rank(a + b, ["a", "b"])
		self.assertEqual(len(out), 2)
		self.assertEqual(out[0]["source"], "a")
		self.assertEqual(out[0]["also_in"], ["b"])

	def test_rank1_tie_goes_to_the_stronger_normalised_score(self):
		weak = [chunk("weak", 0.02, "W", "w text")]  # RRF scale: tiny
		strong = [chunk("strong", 0.91, "S", "s text")]  # cosine: very close
		out = merge_rank(weak + strong, ["weak", "strong"])
		self.assertEqual(out[0]["source"], "strong")

	def test_tie_break_respects_explicit_score_kinds(self):
		a = [chunk("a", 0.033, "A", "a text")]  # near-perfect RRF
		b = [chunk("b", 0.2, "B", "b text")]  # poor cosine
		out = merge_rank(a + b, ["b", "a"], score_kinds={"a": "rank_fusion", "b": "cosine"})
		self.assertEqual(out[0]["source"], "a")
