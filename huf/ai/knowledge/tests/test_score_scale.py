"""Bench-less tests for score scale descriptions (B3/B6)."""

import unittest

from huf.ai.knowledge.insights.retrieval_log import BACKEND_MODES
from huf.ai.knowledge.ranking.score_scale import score_scale


class TestScoreScale(unittest.TestCase):
	def test_hybrid_is_rank_fusion_with_fine_step(self):
		s = score_scale("sqlite_hybrid")
		self.assertEqual((s["kind"], s["step"]), ("rank_fusion", 0.005))
		self.assertLess(s["max"], 0.1)

	def test_l2_backends_document_inverse_distance_and_suggest_min(self):
		self.assertEqual(score_scale("faiss")["kind"], "distance_inverse")
		self.assertEqual(score_scale("faiss")["suggested_min"], 0.55)
		self.assertEqual(score_scale("sqlite_vec")["suggested_min"], 0.53)
		self.assertEqual(score_scale("chroma")["suggested_min"], 0.45)
		self.assertIn("1 / (1 + L2", score_scale("faiss")["label"])

	def test_keyword_is_open_ended(self):
		self.assertIsNone(score_scale("sqlite_fts")["max"])

	def test_unknown_type_has_safe_default(self):
		self.assertEqual(score_scale("nope")["kind"], "unknown")
		self.assertIsNone(score_scale(None)["suggested_min"])

	def test_every_backend_with_modes_has_a_scale(self):
		for t in BACKEND_MODES:
			self.assertNotEqual(score_scale(t)["kind"], "unknown", t)


if __name__ == "__main__":
	unittest.main()
