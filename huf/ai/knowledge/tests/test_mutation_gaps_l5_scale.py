"""Mutation-audit gap tests for lane L5-INSIGHTS (score_scale), Track-Item: AUDIT-MUT-2."""

import unittest

from huf.ai.knowledge.ranking.score_scale import DEFAULT_MISS_BELOW, miss_below, score_scale

COSINE_BACKENDS = ("pgvector", "pinecone", "zvec", "weaviate", "redis")


class TestScaleKinds(unittest.TestCase):
	def test_cosine_backends_are_cosine_with_unit_max(self):
		for t in COSINE_BACKENDS:
			s = score_scale(t)
			self.assertEqual((s["kind"], s["max"], s["step"]), ("cosine", 1.0, 0.05), t)
			self.assertIsNone(s["suggested_min"], t)

	def test_keyword_scale_is_bm25(self):
		s = score_scale("sqlite_fts")
		self.assertEqual((s["kind"], s["max"], s["step"]), ("bm25", None, 0.5))

	def test_unknown_scale_has_no_max_or_minimum(self):
		for t in ("nope", "", None):
			s = score_scale(t)
			self.assertEqual((s["kind"], s["max"], s["suggested_min"]), ("unknown", None, None), t)


class TestMissBelow(unittest.TestCase):
	def test_default_floor_value_and_use(self):
		self.assertEqual(DEFAULT_MISS_BELOW, 0.5)
		for t in COSINE_BACKENDS:
			self.assertEqual(miss_below(t), 0.5, t)

	def test_suggested_min_wins_over_default(self):
		self.assertEqual(miss_below("faiss"), 0.55)
		self.assertEqual(miss_below("sqlite_vec"), 0.53)
		self.assertEqual(miss_below("chroma"), 0.45)

	def test_open_ended_scales_have_no_floor(self):
		for t in ("sqlite_fts", "nope", None):
			self.assertIsNone(miss_below(t), t)

	def test_sqlite_hybrid_uses_vector_floor(self):
		# On this tree the hybrid backend scores on the vector scale, so it carries the same floor as sqlite_vec.
		self.assertEqual(miss_below("sqlite_hybrid"), miss_below("sqlite_vec"))
