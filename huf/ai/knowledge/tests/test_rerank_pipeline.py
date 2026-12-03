"""Pure unit tests for the rerank layer (no site, no network)."""

import time
import unittest
from unittest.mock import patch

from huf.ai.knowledge.rerank import RerankConfig, apply_rerank, config_from_source, resolve_rerank_config
from huf.ai.knowledge.rerank.base import RerankBudget, Reranker, RerankResult, Scored
from huf.ai.knowledge.rerank.litellm_reranker import LiteLLMReranker


class FakeReranker(Reranker):
	def __init__(self, order=None, scores=None, delay=0.0, exc=None, skip=None):
		self.order, self.scores, self.delay, self.exc, self.skip = order, scores, delay, exc, skip
		self.seen = None

	def rerank(self, query, candidates, top_n, budget):
		self.seen = list(candidates)
		if self.delay:
			time.sleep(self.delay)
		if self.exc:
			raise self.exc
		if self.skip:
			return RerankResult(skipped_reason=self.skip, cost_estimate=1.0)
		order = self.order if self.order is not None else list(range(len(candidates)))
		scores = self.scores or [0.9 - 0.1 * i for i in range(len(order))]
		return RerankResult(scored=[Scored(i, s) for i, s in zip(order, scores, strict=False)][:top_n], latency_ms=5)


def items(n=6):
	return [{"text": f"t{i}", "score": 1.0 - i / 10, "score_kind": "cosine", "norm_score": 0.5, "chunk_id": f"c{i}"} for i in range(n)]


def cfg(**kw):
	return RerankConfig(**{"enabled": True, "model": "m", "candidates": 30, **kw})


class TestApplyRerank(unittest.TestCase):
	def test_order_follows_reranker_and_marks_kind(self):
		out = apply_rerank("q", items(), cfg(), FakeReranker(order=[3, 1, 0, 2]), top_k=3)
		self.assertTrue(out.applied)
		self.assertEqual([i["text"] for i in out.items], ["t3", "t1", "t0"])
		self.assertEqual({i["score_kind"] for i in out.items}, {"rerank"})
		self.assertEqual(out.items[0]["pre_rerank_score_kind"], "cosine")
		self.assertTrue(all(0 <= i["norm_score"] <= 1 for i in out.items))

	def test_top_k_honoured_and_rerank_top_k_caps_never_raises(self):
		r = FakeReranker(order=[5, 4, 3, 2, 1, 0])
		self.assertEqual(len(apply_rerank("q", items(), cfg(top_k=2), r, top_k=5).items), 2)
		self.assertEqual(len(apply_rerank("q", items(), cfg(top_k=9), r, top_k=4).items), 4)

	def test_candidate_cap_limits_texts_sent(self):
		r = FakeReranker()
		apply_rerank("q", items(6), cfg(candidates=3), r, top_k=2)
		self.assertEqual(r.seen, ["t0", "t1", "t2"])

	def test_min_score_drops(self):
		out = apply_rerank("q", items(), cfg(min_score=0.65), FakeReranker(order=[0, 1, 2], scores=[0.9, 0.7, 0.2]), top_k=5)
		self.assertEqual([i["text"] for i in out.items], ["t0", "t1"])
		self.assertEqual(out.dropped_below_min, 1)

	def test_all_below_min_returns_empty_but_applied(self):
		out = apply_rerank("q", items(), cfg(min_score=0.99), FakeReranker(), top_k=5)
		self.assertTrue(out.applied)
		self.assertEqual(out.items, [])

	def test_timeout_falls_back_to_original_order(self):
		out = apply_rerank("q", items(), cfg(timeout_ms=50), FakeReranker(order=[5, 4], delay=0.5), top_k=3)
		self.assertFalse(out.applied)
		self.assertEqual(out.skipped_reason, "timeout")
		self.assertEqual([i["text"] for i in out.items], ["t0", "t1", "t2"])

	def test_exception_falls_back(self):
		out = apply_rerank("q", items(), cfg(), FakeReranker(exc=RuntimeError("boom")), top_k=2)
		self.assertEqual(out.skipped_reason, "error")
		self.assertEqual([i["text"] for i in out.items], ["t0", "t1"])

	def test_budget_skip_from_reranker(self):
		out = apply_rerank("q", items(), cfg(), FakeReranker(skip="budget_exceeded"), top_k=2)
		self.assertEqual(out.skipped_reason, "budget_exceeded")
		self.assertEqual(out.cost_estimate, 1.0)
		self.assertEqual(len(out.items), 2)

	def test_disabled_and_empty(self):
		r = FakeReranker()
		self.assertEqual(apply_rerank("q", items(), cfg(enabled=False), r, 2).skipped_reason, "disabled")
		self.assertIsNone(r.seen)
		self.assertEqual(apply_rerank("q", [], cfg(), r, 2).skipped_reason, "no_candidates")

	def test_invalid_and_duplicate_indices_ignored(self):
		out = apply_rerank("q", items(5), cfg(), FakeReranker(order=[9, 1, 1, -1, 0], scores=[.9, .8, .7, .6, .5]), top_k=5)
		self.assertEqual([i["text"] for i in out.items], ["t1", "t0"])

	def test_empty_answer_falls_back(self):
		out = apply_rerank("q", items(), cfg(), FakeReranker(order=[]), top_k=2)
		self.assertEqual(out.skipped_reason, "empty_result")
		self.assertEqual(len(out.items), 2)

	def test_does_not_mutate_input(self):
		src = items()
		apply_rerank("q", src, cfg(), FakeReranker(order=[2, 1, 0]), top_k=3)
		self.assertEqual(src[0]["score_kind"], "cosine")


class TestConfigResolution(unittest.TestCase):
	def c(self, name, enabled=True, model="m", **kw):
		return (name, RerankConfig(enabled=enabled, model=model, source=name, **kw))

	def test_default_off(self):
		self.assertFalse(config_from_source({"name": "S"}).enabled)
		self.assertFalse(resolve_rerank_config([self.c("A", enabled=False)]).enabled)

	def test_first_enabled_wins_and_conflict_warns(self):
		with self.assertLogs("huf.knowledge.rerank", "WARNING"):
			got = resolve_rerank_config([self.c("A", enabled=False), self.c("B", model="x"), self.c("C", model="y")])
		self.assertEqual(got.source, "B")

	def test_agent_off_overrides_and_on_enables(self):
		pairs = [self.c("A"), self.c("B", enabled=False)]
		self.assertEqual(resolve_rerank_config(pairs, {"A": "Off"}).enabled, False)
		got = resolve_rerank_config(pairs, {"A": "Off", "B": "On"})
		self.assertEqual((got.source, got.overridden_by_agent), ("B", True))

	def test_on_without_model_stays_off(self):
		self.assertFalse(resolve_rerank_config([self.c("A", enabled=False, model=None)], {"A": "On"}).enabled)

	def test_config_from_source_bounds(self):
		c = config_from_source({"rerank_enabled": 1, "rerank_model": "m", "rerank_candidates": 9999})
		self.assertTrue(c.enabled)
		self.assertEqual(c.candidates, 200)


class _Resp:
	def __init__(self, results):
		self.results = results


class TestLiteLLMReranker(unittest.TestCase):
	def make(self):
		r = LiteLLMReranker()
		r.model, r.credentials = "cohere/rerank-x", {"api_key": "k", "api_base": None}
		return r

	def test_maps_response_and_passes_args(self):
		with patch("litellm.rerank", return_value=_Resp([{"index": 1, "relevance_score": 0.4}, {"index": 0, "relevance_score": 0.8}])) as m:
			res = self.make().rerank("q", ["a", "b"], 2, RerankBudget(timeout_ms=2000))
		self.assertEqual([(s.index, s.score) for s in res.scored], [(0, 0.8), (1, 0.4)])
		kw = m.call_args.kwargs
		self.assertEqual((kw["model"], kw["api_key"], kw["timeout"], kw["top_n"]), ("cohere/rerank-x", "k", 2.0, 2))

	def test_budget_cap_skips_without_call(self):
		with patch("litellm.rerank") as m, patch("huf.ai.knowledge.rerank.litellm_reranker.estimate_cost", return_value=0.5):
			res = self.make().rerank("q", ["a"], 1, RerankBudget(max_cost=0.1))
		self.assertEqual(res.skipped_reason, "budget_exceeded")
		m.assert_not_called()

	def test_unknown_price_does_not_block(self):
		with patch("litellm.rerank", return_value=_Resp([])), patch("huf.ai.knowledge.rerank.litellm_reranker.estimate_cost", return_value=None):
			self.assertIsNone(self.make().rerank("q", ["a"], 1, RerankBudget(max_cost=0.1)).skipped_reason)

	def test_no_model_and_garbage_rows(self):
		self.assertEqual(LiteLLMReranker().rerank("q", ["a"], 1, RerankBudget()).skipped_reason, "no_model")
		with patch("litellm.rerank", return_value=_Resp([{"index": 7, "relevance_score": 1}, {"index": 0, "relevance_score": None}])):
			self.assertEqual(self.make().rerank("q", ["a"], 1, RerankBudget()).scored, [])
