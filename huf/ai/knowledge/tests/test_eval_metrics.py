# ruff: noqa: RUF012
"""Pure tests for retrieval eval metrics, dataset parsing and the regression gate (no network)."""

import math
import unittest

from huf.ai.knowledge.eval import gate, metrics
from huf.ai.knowledge.eval.dataset import DatasetError, parse_jsonl

F = frozenset
# ranked results: rank1 irrelevant, rank2 satisfies exp 0, rank3 irrelevant, rank4 exp 1
HITS = [F(), F({0}), F(), F({1})]


class TestMetrics(unittest.TestCase):
	def test_precision(self):
		self.assertAlmostEqual(metrics.precision_at_k(HITS, 2), 0.5)
		self.assertAlmostEqual(metrics.precision_at_k(HITS, 4), 0.5)
		self.assertAlmostEqual(metrics.precision_at_k(HITS, 10), 0.2)
		self.assertEqual(metrics.precision_at_k(HITS, 0), 0.0)

	def test_recall(self):
		self.assertAlmostEqual(metrics.recall_at_k(HITS, 2, 2), 0.5)
		self.assertAlmostEqual(metrics.recall_at_k(HITS, 2, 4), 1.0)
		self.assertEqual(metrics.recall_at_k([], 2, 5), 0.0)
		self.assertEqual(metrics.recall_at_k(HITS, 0, 5), 0.0)

	def test_recall_counts_expectation_once(self):
		self.assertAlmostEqual(metrics.recall_at_k([F({0}), F({0})], 2, 5), 0.5)

	def test_hit_rate_and_mrr(self):
		self.assertEqual(metrics.hit_rate_at_k(HITS, 1), 0.0)
		self.assertEqual(metrics.hit_rate_at_k(HITS, 2), 1.0)
		self.assertAlmostEqual(metrics.reciprocal_rank(HITS), 0.5)
		self.assertEqual(metrics.reciprocal_rank([F(), F()]), 0.0)

	def test_ndcg(self):
		dcg = 1 / math.log2(3) + 1 / math.log2(5)
		idcg = 1 / math.log2(2) + 1 / math.log2(3)
		self.assertAlmostEqual(metrics.ndcg_at_k(HITS, 2, 4), dcg / idcg)
		self.assertAlmostEqual(metrics.ndcg_at_k([F({0}), F({1})], 2, 5), 1.0)
		self.assertEqual(metrics.ndcg_at_k([], 2, 5), 0.0)

	def test_abstain(self):
		self.assertEqual(metrics.abstain_correct(0), 1.0)
		self.assertEqual(metrics.abstain_correct(1), 0.0)

	def test_percentile(self):
		self.assertEqual(metrics.percentile([10, 20, 30, 40], 50), 20)
		self.assertEqual(metrics.percentile([10, 20, 30, 40], 95), 40)
		self.assertEqual(metrics.percentile([], 95), 0.0)


class TestDataset(unittest.TestCase):
	def test_parse(self):
		cases = parse_jsonl(
			'# c\n{"query":"a","expected_inputs":["x"]}\n\n{"query":"b","expect_denied":true}\n'
		)
		self.assertEqual(len(cases), 2)
		self.assertEqual(cases[0].total_expected, 1)
		self.assertTrue(cases[1].is_negative)

	def test_invalid(self):
		for bad in (
			'{"query":""}',
			"not json",
			'{"query":"a","expected_inputs":"x"}',
			'{"query":"a","expected_passages":["re:("]}',
			'{"query":"a","filters":[]}',
			"",
		):
			with self.assertRaises(DatasetError, msg=bad):
				parse_jsonl(bad)


class TestGate(unittest.TestCase):
	BASE = {"k": 5, "metrics": {"recall@5": 0.8, "mrr": 0.6}}

	def test_pass_within_tolerance_and_improvement(self):
		self.assertTrue(
			gate.compare_reports({"k": 5, "metrics": {"recall@5": 0.79, "mrr": 0.9}}, self.BASE, 0.02).passed
		)

	def test_fail_on_drop(self):
		res = gate.compare_reports({"k": 5, "metrics": {"recall@5": 0.7, "mrr": 0.6}}, self.BASE, 0.02)
		self.assertFalse(res.passed)
		self.assertIn("recall@5", res.failures[0])

	def test_missing_metric_fails(self):
		self.assertFalse(gate.compare_reports({"k": 5, "metrics": {"mrr": 0.6}}, self.BASE).passed)

	def test_k_mismatch_fails(self):
		self.assertFalse(gate.compare_reports({"k": 3, "metrics": self.BASE["metrics"]}, self.BASE).passed)

	def test_per_metric_tolerance(self):
		rep = {"k": 5, "metrics": {"recall@5": 0.7, "mrr": 0.6}}
		self.assertTrue(gate.compare_reports(rep, self.BASE, {"recall@5": 0.15}).passed)

	def test_cli(self):
		import json
		import os
		import tempfile

		with tempfile.TemporaryDirectory() as d:
			for n, m in (("r", 0.5), ("b", 0.8)):
				with open(os.path.join(d, n), "w") as fh:
					json.dump({"k": 5, "metrics": {"recall@5": m}}, fh)
			self.assertEqual(gate.main([os.path.join(d, "r"), os.path.join(d, "b")]), 1)
			self.assertEqual(gate.main([os.path.join(d, "b"), os.path.join(d, "r")]), 0)
			self.assertEqual(gate.main([]), 2)
