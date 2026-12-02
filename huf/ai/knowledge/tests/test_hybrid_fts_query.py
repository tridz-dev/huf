"""Hybrid FTS query building and weighted fusion (lane L3-HYBRID)."""

import sqlite3
import unittest

from huf.ai.knowledge.backends import sqlite_hybrid as m
from huf.ai.knowledge.backends.fts_query import MAX_FTS_TERMS, build_fts_query


def _matches(expr):
	c = sqlite3.connect(":memory:")
	c.execute("create virtual table t using fts5(text)")
	c.execute("insert into t values ('earn rewards when you shop')")
	return c.execute("select count(*) from t where t match ?", (expr,)).fetchone()[0]


class TestBuildFtsQuery(unittest.TestCase):
	def test_paraphrase_drops_stopwords_and_punctuation(self):
		q = build_fts_query("Do I earn rewards when I shop, and what can I trade them for?")
		self.assertEqual(q, '"earn" OR "rewards" OR "shop" OR "trade"')

	def test_all_stopwords_falls_back(self):
		self.assertEqual(build_fts_query("what is this?"), '"what" OR "is" OR "this"')

	def test_single_stopword_is_quoted(self):
		self.assertEqual(build_fts_query("the"), '"the"')

	def test_empty_and_punctuation_only_return_none(self):
		for q in ("", "   ", None, "?!.,;", '"" () * ^ : - \' +'):
			self.assertIsNone(build_fts_query(q), q)

	def test_operators_and_syntax_never_reach_fts(self):
		for q in ("AND", "OR", "NOT", "NEAR", "rewards AND NOT shop", 'NEAR(a b) "x', "foo*", "^foo", "a:b",
				"-shop", "(rewards", "it's", 'say "hi"', "rewards OR"):
			expr = build_fts_query(q)
			self.assertIsNotNone(expr)
			_matches(expr)  # must not raise a syntax error

	def test_unicode(self):
		self.assertEqual(build_fts_query("café Überraschung 日本語?"), '"café" OR "Überraschung" OR "日本語"')

	def test_very_long_query_is_capped(self):
		expr = build_fts_query(" ".join(f"word{i}" for i in range(5000)))
		self.assertEqual(expr.count(" OR ") + 1, MAX_FTS_TERMS)
		_matches(expr)


class TestFusionWeights(unittest.TestCase):
	def test_vector_weight_above_keyword(self):
		self.assertEqual((m.VECTOR_RRF_WEIGHT, m.KEYWORD_RRF_WEIGHT), (2.0, 1.0))


class TestHybridSearchRuntime(unittest.TestCase):
	"""End-to-end against real sqlite-vec + FTS5 with offline fake embeddings."""

	def setUp(self):
		import tempfile
		from unittest.mock import patch

		from huf.ai.knowledge.backends.sqlite_hybrid import check_sqlite_vec_available

		if not check_sqlite_vec_available():
			self.skipTest("sqlite-vec not loadable")
		self.tmp = tempfile.mkdtemp()
		vecs = {"rewards": [1, 0, 0, 0], "shipping": [0, 1, 0, 0], "refund": [0, 0, 1, 0]}

		def emb(text):
			for k, v in vecs.items():
				if k in text.lower() or (k == "rewards" and "points" in text.lower()):
					return [float(x) for x in v]
			return [0.0, 0.0, 0.0, 1.0]

		cfg = {"model": "m", "api_key": "k", "api_base": None}
		self.patches = [
			patch("huf.ai.knowledge.backends.sqlite_hybrid.get_files_path", return_value=self.tmp),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value=cfg),
			patch("huf.ai.knowledge.embedding.get_embeddings", side_effect=lambda texts, **kw: [emb(t) for t in texts]),
			patch("huf.ai.knowledge.embedding.get_embedding", side_effect=lambda text, **kw: emb(text)),
		]
		for p in self.patches:
			p.start()
		self.b = m.SQLiteHybridBackend()
		self.b.initialize("src_l3", {"vector_dimension": 4, "embedding_model": "m"})
		self.b.add_chunks([
			{"chunk_id": cid, "input_id": cid, "input_type": "t", "source_title": cid, "chunk_index": 0, "text": txt}
			for cid, txt in (
				("rewards", "Loyalty rewards: earn points on every purchase."),
				("shipping", "Shipping takes three days; do the orders ship fast?"),
				("refund", "Refund policy: you can ask for a refund."),
			)
		])

	def tearDown(self):
		for p in self.patches:
			p.stop()

	def test_degenerate_queries_do_not_crash(self):
		for q in ("AND", "NOT", "NEAR", "?!", "what is the", 'rewards "', "(rewards", "points*"):
			for filters in (None, {"input_type": "t"}):
				self.assertIsInstance(self.b.search(q, top_k=3, filters=filters), list, q)
		self.assertGreater(len(self.b.search("?!", top_k=3)), 0)  # vector-only fallback

	def test_stopword_noise_does_not_beat_vector_leg(self):
		# 'do the' words match the shipping chunk by keyword; the semantic leg points to rewards.
		res = self.b.search("do the points I get count?", top_k=3)
		self.assertEqual(res[0].chunk_id, "rewards")
