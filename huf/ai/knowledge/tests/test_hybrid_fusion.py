"""Vector-first hybrid fusion and its sqlite backend wiring (lane L3b)."""

import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from huf.ai.knowledge.ranking import hybrid_fusion as hf


class TestKeywordGate(unittest.TestCase):
	def test_identifier_shapes_open_the_gate(self):
		for q in ("How long is the ZX-300 warranty?", "error E-1074", "SKU 48231", "form HR-22B", "what is the API?",
				'find "gift card" rules', "INV-5512"):
			self.assertTrue(hf.keyword_gate_open(q), q)

	def test_shouted_code_still_counts(self):
		self.assertTrue(hf.keyword_gate_open("ERROR E-1047 MEANING"))

	def test_everyday_language_keeps_the_gate_closed(self):
		for q in ("I regret buying something three weeks ago, how do I get reimbursed?",
				"How quickly does the courier bring my package?", "Is Shipping free over fifty dollars?",
				"Our company wants hundreds of chairs, any discounts?"):
			self.assertFalse(hf.keyword_gate_open(q), q)

	def test_empty_and_punctuation_close_the_gate(self):
		for q in (None, "", "   ", "?!.,;", "WHAT IS YOUR REFUND POLICY", "café Überraschung 日本語?"):
			self.assertFalse(hf.keyword_gate_open(q), q)

	def test_crash_cases(self):
		for q in (None, "", "   ", "?!.,;", '"" () * ^ : - \' +', "AND OR NOT NEAR", "café Überraschung 日本語?",
				"x " * 20000, "-" * 5000, "9" * 5000):
			self.assertIn(hf.keyword_gate_open(q), (True, False))


class TestFuseRows(unittest.TestCase):
	def test_gate_closed_is_exactly_vector_order(self):
		self.assertEqual(hf.fuse_rows([3, 1, 2], [2, 1], use_keyword=False), [3, 1, 2])

	def test_empty_inputs(self):
		self.assertEqual(hf.fuse_rows([], [], True), [])
		self.assertEqual(hf.fuse_rows([1, 2], [], True), [1, 2])
		self.assertEqual(hf.fuse_rows([], [5, 6], True), [5, 6])

	def test_keyword_hit_lifts_close_second_but_not_over_a_double_hit(self):
		self.assertEqual(hf.fuse_rows([1, 2, 3], [2], True)[0], 2)
		self.assertEqual(hf.fuse_rows([1, 2, 3], [1, 2], True)[0], 1)  # vector winner with a keyword hit stays first

	def test_keyword_only_rows_are_kept(self):
		self.assertIn(99, hf.fuse_rows([1, 2], [99], True))

	def test_does_not_mutate_inputs(self):
		v, k = [1, 2, 3], [3]
		hf.fuse_rows(v, k, True)
		self.assertEqual((v, k), ([1, 2, 3], [3]))

	def test_similarity_scale(self):
		self.assertEqual(hf.similarity_from_distance(0.0), 1.0)
		self.assertEqual(hf.similarity_from_distance(None), 1.0)
		self.assertAlmostEqual(hf.similarity_from_distance(1.0), 0.5)


def _emb(text):
	t = text.lower()
	if "zx-300" in t:
		return [0.0, 1.0, 0.1, 0.0]
	if "zx-200" in t:
		return [0.0, 1.0, 0.0, 0.0]
	if "chairs" in t or "furniture" in t:
		return [1.0, 0.0, 0.0, 0.0]
	return [0.0, 0.0, 0.0, 1.0]


class TestBackendSearch(unittest.TestCase):
	def setUp(self):
		from huf.ai.knowledge.backends.sqlite_hybrid import SQLiteHybridBackend, check_sqlite_vec_available

		if not check_sqlite_vec_available():
			self.skipTest("sqlite-vec not loadable")
		self.tmp = tempfile.mkdtemp()
		cfg = {"model": "m", "api_key": "k", "api_base": None}
		self.patches = [
			patch("huf.ai.knowledge.backends.sqlite_hybrid.get_files_path", return_value=self.tmp),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value=cfg),
			patch("huf.ai.knowledge.embedding.get_embeddings", side_effect=lambda texts, **kw: [_emb(t) for t in texts]),
			patch("huf.ai.knowledge.embedding.get_embedding", side_effect=lambda text, **kw: _emb(text)),
		]
		for p in self.patches:
			p.start()
		self.b = SQLiteHybridBackend()
		self.b.initialize("l3b scratch", {"vector_dimension": 4, "embedding_model": "m"})

	def tearDown(self):
		for p in getattr(self, "patches", []):
			p.stop()

	def _add(self, rows):
		self.b.add_chunks([
			{"chunk_id": f"c{i}", "input_id": f"in{i}", "input_type": "Text", "source_title": title,
			 "chunk_index": 0, "text": text, "metadata": {"category": cat}}
			for i, (title, text, cat) in enumerate(rows)
		])

	def test_paraphrase_keeps_vector_order_despite_keyword_noise(self):
		# "furniture" is the vector winner; a lone everyday word elsewhere must not outrank it
		self._add([("far", "orders over fifty dollars ship free", "a"), ("near", "furniture bulk pricing", "a")])
		res = self.b.search("any discount when buying hundreds of chairs over fifty", top_k=2)
		self.assertEqual(res[0].title, "near")

	def test_identifier_query_prefers_exact_twin(self):
		self._add([("zx200", "ZX-200 warranty twelve months", "a"), ("zx300", "ZX-300 warranty twelve months", "a")])
		res = self.b.search("ZX-300 warranty", top_k=2)
		self.assertEqual(res[0].title, "zx300")

	def test_score_is_vector_similarity_not_rank_fusion(self):
		self._add([("zx300", "ZX-300 warranty", "a")])
		res = self.b.search("ZX-300 warranty", top_k=1)
		self.assertGreater(res[0].score, 0.5)  # rank fusion scores are 0.01-0.05

	def test_keyword_candidates_are_best_bm25_not_arbitrary(self):
		# 150 chunks all containing "E-1047"; only the last has the term repeated (best BM25).
		rows = [(f"d{i}", "E-1047 note filler", "a") for i in range(149)] + [("best", "E-1047 E-1047 E-1047", "a")]
		self._add(rows)
		fts_ids = []
		with self.b._get_connection(readonly=True) as conn:
			fts_ids = [r["rowid"] for r in conn.execute(
				"SELECT f.rowid AS rowid, bm25(chunks_fts, 1.0, 0.75) AS bm25_score FROM chunks_fts f "
				"WHERE f.chunks_fts MATCH ? ORDER BY bm25_score ASC LIMIT 100", ('"E" OR "1047"',))]
		self.assertEqual(len(fts_ids), 100)
		self.assertEqual(fts_ids[0], 150)  # the best match survives the cap
		self.assertEqual(self.b.search("E-1047", top_k=3)[0].title, "best")

	def test_filters_restrict_both_legs(self):
		self._add([("a1", "ZX-300 warranty", "a"), ("b1", "ZX-300 warranty", "b")])
		res = self.b.search("ZX-300 warranty", top_k=5, filters={"category": "b"})
		self.assertEqual([r.title for r in res], ["b1"])
		res = self.b.search("warranty", top_k=5, filters={"input_id": "in0"})
		self.assertEqual([r.title for r in res], ["a1"])

	def test_crash_cases(self):
		self._add([("x", "ZX-300 café 日本語 warranty", "a")])
		for q in ("", "   ", None, "?!.,;", '"" () * ^ : - \' +', "AND OR NOT NEAR", "ZX-300 AND NOT",
				'"unterminated ZX-300', "café 日本語 ZX-300", "ZX-300 " * 5000, "a" * 100000, "NEAR(a b) ZX-1"):
			res = self.b.search(q, top_k=3)
			self.assertIsInstance(res, list, q)

	def test_empty_index(self):
		self.assertEqual(self.b.search("ZX-300", top_k=3), [])

	def test_top_k_respected(self):
		self._add([(f"t{i}", f"furniture item {i}", "a") for i in range(8)])
		self.assertEqual(len(self.b.search("chairs", top_k=3)), 3)


if __name__ == "__main__":
	unittest.main()
