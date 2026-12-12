"""Pure unit tests for score normalisation (no site needed)."""

import unittest

from huf.ai.knowledge import scoring
from huf.ai.knowledge.backends import _BUILTIN_BACKENDS, BUILTIN_SCORE_KINDS, ChunkResult, score_kind_for


class TestNormalizers(unittest.TestCase):
	def test_cosine_bounded_monotonic(self):
		xs = [-1.5, -1, -0.5, 0, 0.5, 1, 1.5]
		ys = scoring.normalize_scores("cosine", xs)
		self.assertEqual(ys, sorted(ys))
		self.assertTrue(all(0 <= y <= 1 for y in ys))
		self.assertEqual(ys[3], 0.5)

	def test_distance_bounded_and_helper(self):
		self.assertEqual(scoring.distance_to_score(0), 1.0)
		self.assertLess(scoring.distance_to_score(3), scoring.distance_to_score(1))
		self.assertEqual(scoring.normalize_scores("distance", [0.4, 2.0, -1.0]), [0.4, 1.0, 0.0])

	def test_rrf_scaled_by_theoretical_max(self):
		top = 2.0 / 61
		self.assertAlmostEqual(scoring.normalize_scores("rrf", [top])[0], 1.0)
		half = scoring.normalize_scores("rrf", [1 / 61])[0]
		self.assertAlmostEqual(half, 0.5)
		self.assertEqual(scoring.normalize_scores("rrf", [5.0]), [1.0])

	def test_bm25_min_max_per_query(self):
		self.assertEqual(scoring.normalize_scores("bm25", [10.0, 5.0, 0.0]), [1.0, 0.5, 0.0])
		self.assertEqual(scoring.normalize_scores("bm25", [3.0]), [1.0])
		self.assertEqual(scoring.normalize_scores("bm25", [0.0, 0.0]), [0.0, 0.0])
		self.assertEqual(scoring.normalize_scores("bm25", []), [])
		self.assertTrue(scoring.is_approximate("bm25"))
		self.assertFalse(scoring.is_approximate("cosine"))

	def test_unknown_and_garbage(self):
		self.assertEqual(scoring.normalize_scores("unknown", [1, 2]), [None, None])
		self.assertEqual(scoring.normalize_scores("nonsense", [1]), [None])
		self.assertEqual(scoring.normalize_scores("cosine", [float("nan"), None, 0.0]), [None, None, 0.5])

	def test_idempotent(self):
		rs = [ChunkResult("a", "t", score=0.8), ChunkResult("b", "t", score=0.2)]
		scoring.apply_normalization(rs, "cosine")
		first = [(r.score_kind, r.norm_score) for r in rs]
		scoring.apply_normalization(rs, "cosine")
		self.assertEqual(first, [(r.score_kind, r.norm_score) for r in rs])
		scoring.apply_normalization(rs, "bm25")  # an already-set kind is kept
		self.assertEqual(first, [(r.score_kind, r.norm_score) for r in rs])


class TestThreshold(unittest.TestCase):
	item = {"score": 0.02, "norm_score": 0.6}

	def test_off_values(self):
		for off in (None, 0, 0.0, "x"):
			self.assertTrue(scoring.passes_threshold(self.item, off, "raw"))

	def test_raw_vs_normalized(self):
		self.assertFalse(scoring.passes_threshold(self.item, 0.5, "raw"))
		self.assertTrue(scoring.passes_threshold(self.item, 0.5, "normalized"))
		self.assertFalse(scoring.passes_threshold(self.item, 0.7, "normalized"))

	def test_blank_mode_is_raw_and_unknown_kept_when_normalized(self):
		self.assertEqual(scoring.resolve_threshold_mode(None), "raw")
		self.assertEqual(scoring.resolve_threshold_mode(""), "raw")
		self.assertFalse(scoring.passes_threshold(self.item, 0.5, ""))
		self.assertTrue(scoring.passes_threshold({"score": 0.0, "norm_score": None}, 0.9, "normalized"))


def _row(source, score, kind, norm):
	return {"source": source, "score": score, "score_kind": kind, "norm_score": norm, "text": source}


class TestOrdering(unittest.TestCase):
	def test_single_kind_uses_raw_order(self):
		out = scoring.order_results({"a": [_row("a", 0.9, "cosine", 0.95)], "b": [_row("b", 0.95, "cosine", 0.97)]}, 5)
		self.assertEqual([r["source"] for r in out], ["b", "a"])

	def test_mixed_kinds_order_by_norm_not_raw(self):
		per = {
			"fts": [_row("fts", 12.0, "bm25", 1.0), _row("fts", 3.0, "bm25", 0.0)],
			"vec": [_row("vec", 0.9, "cosine", 0.95)],
		}
		out = scoring.order_results(per, 5)
		# Raw order would put BM25 12.0 first and 3.0 above the 0.9 cosine hit.
		self.assertEqual([(r["source"], r["norm_score"]) for r in out], [("fts", 1.0), ("vec", 0.95), ("fts", 0.0)])

	def test_missing_norm_falls_back_to_round_robin(self):
		per = {
			"a": [_row("a", 50.0, "unknown", None), _row("a", 40.0, "unknown", None)],
			"b": [_row("b", 0.5, "cosine", 0.75), _row("b", 0.4, "cosine", 0.7)],
		}
		out = scoring.order_results(per, 3)
		self.assertEqual([r["source"] for r in out], ["a", "b", "a"])

	def test_top_k_and_empty(self):
		self.assertEqual(scoring.order_results({}, 3), [])
		self.assertEqual(scoring.order_results({"a": []}, 3), [])
		per = {"a": [_row("a", 0.1 * i, "cosine", 0.5) for i in range(5)]}
		self.assertEqual(len(scoring.order_results(per, 2)), 2)


class TestBackendKinds(unittest.TestCase):
	def test_every_builtin_backend_declares_a_kind(self):
		# These backends' kind depends on their config (search mode / declared score_kind) and they
		# stamp score_kind on every ChunkResult themselves, so they have no static entry.
		per_result = {"elasticsearch", "opensearch", "couchbase", "external_http", "external_mcp"}
		self.assertEqual(set(BUILTIN_SCORE_KINDS), set(_BUILTIN_BACKENDS) - per_result)
		for name in BUILTIN_SCORE_KINDS:
			self.assertIn(score_kind_for(name), scoring.SCORE_KINDS)
			self.assertNotEqual(score_kind_for(name), "unknown", name) if name not in ("pgvector",) else None

	def test_metric_dependent_kinds(self):
		self.assertEqual(score_kind_for("pgvector", {"distance_metric": "l2"}), "unknown")
		self.assertEqual(score_kind_for("zvec", {"zvec_metric_type": "l2"}), "distance")
		self.assertEqual(score_kind_for("zvec", {"zvec_metric_type": "ip"}), "unknown")
		self.assertEqual(score_kind_for("sqlite_hybrid"), "rrf")
		self.assertEqual(score_kind_for("sqlite_fts"), "bm25")

	def test_hooked_backend_class_attr(self):
		class Hooked:
			score_kind = "rerank"

		self.assertEqual(score_kind_for("redis", None, Hooked), "rerank")
		self.assertEqual(score_kind_for("custom", None, object), "unknown")


class TestRedisScoreKind(unittest.TestCase):
	def test_redis_scores_are_normalised_so_min_score_applies(self):
		from huf.ai.knowledge.backends.redis_backend import RedisBackend

		kind = score_kind_for("redis", {}, RedisBackend)
		self.assertEqual(kind, "cosine")
		res = ChunkResult(chunk_id="c", text="t", score=0.6698)
		scoring.apply_normalization([res], kind)
		item = {"score": res.score, "norm_score": res.norm_score}
		self.assertFalse(scoring.passes_threshold(item, 0.9999, "normalized"))
		self.assertTrue(scoring.passes_threshold(item, 0.5, "normalized"))
