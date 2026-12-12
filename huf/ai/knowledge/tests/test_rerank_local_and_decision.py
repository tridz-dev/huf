"""Unit tests for the local BGE and Decision Runtime rerankers (no network, no model download)."""

import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge.rerank import bge_local, decision_reranker
from huf.ai.knowledge.rerank.base import RerankBudget, RerankConfig, RerankResult
from huf.ai.knowledge.rerank.bge_local import BGELocalReranker, RerankerDependencyMissing
from huf.ai.knowledge.rerank.decision_reranker import DecisionReranker, _scores_from_response
from huf.ai.knowledge.rerank.registry import _BUILTIN_RERANKERS

BUDGET = RerankBudget()


def _config(**kw):
	return RerankConfig(**{"enabled": True, "model": "BAAI/bge-reranker-base", **kw})


class FakeCrossEncoder:
	def __init__(self, scores):
		self.scores = scores
		self.pairs = None

	def predict(self, pairs):
		self.pairs = pairs
		return self.scores


class TestBGELocalReranker(unittest.TestCase):
	def setUp(self):
		bge_local._MODELS.clear()

	def test_orders_by_sigmoid_score_best_first(self):
		model = FakeCrossEncoder([0.0, 3.0, -2.0])
		reranker = BGELocalReranker()
		reranker.configure(_config(provider_options={"device": "cpu"}))
		with patch.object(bge_local, "load_cross_encoder", return_value=model) as load:
			result = reranker.rerank("q", ["a", "b", "c"], 2, BUDGET)
		load.assert_called_once_with("BAAI/bge-reranker-base", "cpu")
		self.assertEqual(model.pairs, [["q", "a"], ["q", "b"], ["q", "c"]])
		self.assertEqual([s.index for s in result.scored], [1, 0])
		self.assertTrue(all(0 < s.score < 1 for s in result.scored))
		self.assertIsNone(result.skipped_reason)

	def test_ties_are_broken_by_original_index(self):
		reranker = BGELocalReranker()
		reranker.configure(_config())
		with patch.object(bge_local, "load_cross_encoder", return_value=FakeCrossEncoder([1.0, 1.0, 1.0])):
			result = reranker.rerank("q", ["a", "b", "c"], 3, BUDGET)
		self.assertEqual([s.index for s in result.scored], [0, 1, 2])

	def test_missing_dependency_declines_instead_of_raising(self):
		reranker = BGELocalReranker()
		reranker.configure(_config())
		with patch.object(bge_local, "load_cross_encoder", side_effect=RerankerDependencyMissing("no")):
			result = reranker.rerank("q", ["a"], 1, BUDGET)
		self.assertEqual(result.skipped_reason, "dependency_missing")
		self.assertEqual(result.scored, [])

	def test_no_model_and_no_candidates_short_circuit(self):
		reranker = BGELocalReranker()
		reranker.configure(_config(model=None))
		self.assertEqual(reranker.rerank("q", ["a"], 1, BUDGET).skipped_reason, "no_model")
		reranker.configure(_config())
		self.assertEqual(reranker.rerank("q", [], 1, BUDGET).scored, [])

	def test_device_defaults_to_cpu_and_follows_site_config(self):
		reranker = BGELocalReranker()
		with patch.object(bge_local.frappe, "conf", {"huf_rerank_device": "cuda:0"}):
			reranker.configure(_config())
		self.assertEqual(reranker.device, "cuda:0")
		with patch.object(bge_local.frappe, "conf", {}):
			reranker.configure(_config())
		self.assertEqual(reranker.device, "cpu")

	def test_singleton_per_model_and_device(self):
		created = []

		def fake_cross_encoder(name, device, cache_folder):
			created.append((name, device))
			return FakeCrossEncoder([0.0])

		fake_module = types.SimpleNamespace(CrossEncoder=fake_cross_encoder)
		with (
			patch.dict(sys.modules, {"sentence_transformers": fake_module}),
			patch.object(bge_local, "model_cache_dir", return_value="model-cache"),
		):
			first = bge_local.load_cross_encoder("m", "cpu")
			second = bge_local.load_cross_encoder("m", "cpu")
			bge_local.load_cross_encoder("m", "cuda:0")
		self.assertIs(first, second)
		self.assertEqual(created, [("m", "cpu"), ("m", "cuda:0")])

	def test_import_error_raises_dependency_missing(self):
		with patch.dict(sys.modules, {"sentence_transformers": None}):
			with self.assertRaises(RerankerDependencyMissing):
				bge_local.load_cross_encoder("m", "cpu")


class TestDecisionReranker(unittest.TestCase):
	def _reranker(self, **options):
		reranker = DecisionReranker()
		reranker.configure(_config(provider_options={"policy_name": "P", "backend": "fake", **options}))
		return reranker

	def test_shadow_is_default_and_keeps_first_stage_order(self):
		reranker = self._reranker()
		self.assertEqual(reranker.mode, "Shadow")
		with (
			patch.object(decision_reranker, "decision_runtime_available", return_value=True),
			patch.object(DecisionReranker, "_decide", return_value=None),
		):
			result = reranker.rerank("q", ["a", "b"], 2, BUDGET)
		self.assertEqual(result.skipped_reason, "no_decision")
		with (
			patch.object(decision_reranker, "decision_runtime_available", return_value=True),
			patch.object(DecisionReranker, "_decide", return_value=[decision_reranker.Scored(1, 0.9)]),
		):
			shadow = self._reranker().rerank("q", ["a", "b"], 2, BUDGET)
		self.assertEqual(shadow.skipped_reason, "shadow")
		self.assertEqual(shadow.scored, [])

	def test_enforce_uses_decision_ranking(self):
		reranker = self._reranker(mode="Enforce")
		with (
			patch.object(decision_reranker, "decision_runtime_available", return_value=True),
			patch.object(
				DecisionReranker,
				"_decide",
				return_value=[decision_reranker.Scored(1, 0.9), decision_reranker.Scored(0, 0.1)],
			),
		):
			result = reranker.rerank("q", ["a", "b"], 1, BUDGET)
		self.assertEqual([s.index for s in result.scored], [1])
		self.assertIsNone(result.skipped_reason)

	def test_failures_never_raise(self):
		reranker = self._reranker(mode="Enforce")
		with (
			patch.object(decision_reranker, "decision_runtime_available", return_value=True),
			patch.object(DecisionReranker, "_decide", side_effect=RuntimeError("backend down")),
		):
			result = reranker.rerank("q", ["a"], 1, BUDGET)
		self.assertEqual(result.skipped_reason, "decision_error")
		self.assertEqual(result.scored, [])

	def test_runtime_absent_or_unconfigured_declines(self):
		with patch.object(decision_reranker, "decision_runtime_available", return_value=False):
			self.assertEqual(
				self._reranker().rerank("q", ["a"], 1, BUDGET).skipped_reason, "decision_runtime_unavailable"
			)
		with patch.object(decision_reranker, "decision_runtime_available", return_value=True):
			reranker = DecisionReranker()
			reranker.configure(_config(provider_options={}))
			self.assertEqual(reranker.rerank("q", ["a"], 1, BUDGET).skipped_reason, "not_configured")

	def test_policy_name_falls_back_to_model_field(self):
		reranker = DecisionReranker()
		reranker.configure(_config(model="PolicyX", provider_options={"backend": "fake"}))
		self.assertEqual(reranker.policy_name, "PolicyX")

	def test_scores_from_response_uses_probabilities_and_chosen_value(self):
		answer = types.SimpleNamespace(value="1", probabilities={"0": 0.2, "1": 0.7, "unknown": 0.5})
		response = types.SimpleNamespace(answers={"q1": answer})
		scored = _scores_from_response(response, ["0", "1", "2"])
		self.assertEqual([(s.index, s.score) for s in scored], [(1, 0.7), (0, 0.2)])

	def test_scores_from_response_without_usable_answer_is_none(self):
		self.assertIsNone(_scores_from_response(types.SimpleNamespace(answers={}), ["0"]))
		answer = types.SimpleNamespace(value="zzz", probabilities=None)
		self.assertIsNone(_scores_from_response(types.SimpleNamespace(answers={"q": answer}), ["0"]))


class TestRegistration(unittest.TestCase):
	def test_both_rerankers_are_builtin_and_litellm_is_unchanged(self):
		self.assertEqual(
			_BUILTIN_RERANKERS["bge_local"], "huf.ai.knowledge.rerank.bge_local.BGELocalReranker"
		)
		self.assertEqual(
			_BUILTIN_RERANKERS["decision"], "huf.ai.knowledge.rerank.decision_reranker.DecisionReranker"
		)
		self.assertIn("litellm", _BUILTIN_RERANKERS)

	def test_result_type_default_is_empty(self):
		self.assertEqual(RerankResult().scored, [])


if __name__ == "__main__":
	unittest.main()
