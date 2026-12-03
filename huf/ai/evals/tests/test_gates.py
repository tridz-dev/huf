"""Unit tests (no bench) for the pure gate criteria in huf.ai.evals.gates."""

import unittest

from huf.ai.evals import gates
from huf.huf.doctype.agent_config_snapshot.agent_config_snapshot import _clean, hash_config


class TestParsing(unittest.TestCase):
	def test_datasets_split_dedupe(self):
		self.assertEqual(gates.parse_datasets("a, b\n a\n\n c"), ["a", "b", "c"])
		self.assertEqual(gates.parse_datasets(None), [])

	def test_required_metrics_lenient_and_valid(self):
		self.assertEqual(gates.parse_required_metrics('{"pass_rate": 90}'), {"pass_rate": 90})
		self.assertEqual(gates.parse_required_metrics("nope"), {})
		self.assertEqual(gates.parse_required_metrics('{"x": "high"}'), {})
		self.assertEqual(gates.parse_required_metrics('{"x": true}'), {})
		self.assertEqual(gates.parse_required_metrics(""), {})


class TestCriteria(unittest.TestCase):
	def test_all_pass(self):
		gate = {"min_pass_rate": 80, "max_regression": 5, "max_cost_per_run": 1, "required_metrics": {}}
		self.assertEqual(gates.evaluate_criteria(gate, {"pass_rate": 90, "total_cost": 0.5}, 92), [])

	def test_min_pass_rate(self):
		out = gates.evaluate_criteria({"min_pass_rate": 80}, {"pass_rate": 79.9})
		self.assertEqual([f["check"] for f in out], ["min_pass_rate"])

	def test_regression_only_with_baseline_and_threshold(self):
		gate = {"max_regression": 5}
		self.assertEqual(gates.evaluate_criteria(gate, {"pass_rate": 50}, None), [])
		self.assertEqual(gates.evaluate_criteria({"max_regression": None}, {"pass_rate": 50}, 100), [])
		out = gates.evaluate_criteria(gate, {"pass_rate": 80}, 90)
		self.assertEqual(out[0]["check"], "max_regression")
		self.assertEqual(out[0]["actual"], 10)
		self.assertEqual(gates.evaluate_criteria(gate, {"pass_rate": 85}, 90), [])

	def test_cost_zero_means_unchecked(self):
		self.assertEqual(
			gates.evaluate_criteria({"max_cost_per_run": 0}, {"pass_rate": 0, "total_cost": 99}), []
		)
		out = gates.evaluate_criteria({"max_cost_per_run": 1}, {"total_cost": 2})
		self.assertEqual(out[0]["check"], "max_cost_per_run")

	def test_required_metrics_missing_or_low(self):
		gate = {"required_metrics": {"tool_selection_accuracy": 90, "latency_p50_ms": 0}}
		out = gates.evaluate_criteria(gate, {"tool_selection_accuracy": None, "latency_p50_ms": 5})
		self.assertEqual([f["check"] for f in out], ["metric:tool_selection_accuracy"])

	def test_format_report_escapes(self):
		report = {
			"gates": [
				{
					"gate": "<g>",
					"datasets": [{"dataset": "d", "failures": [{"check": "c", "expected": 1, "actual": 0}]}],
				}
			]
		}
		self.assertIn("&lt;g&gt;", gates.format_report(report))


class TestSnapshotHash(unittest.TestCase):
	def test_bookkeeping_excluded_and_order_independent(self):
		a = _clean(
			{"name": "x", "modified": "t1", "model": "m", "tools": [{"name": "r1", "tool": "t", "idx": 1}]}
		)
		b = _clean(
			{"tools": [{"tool": "t", "name": "r9", "idx": 1}], "modified": "t2", "model": "m", "name": "x"}
		)
		self.assertEqual(hash_config(a), hash_config(b))
		self.assertNotEqual(hash_config(a), hash_config(dict(a, model="n")))

	def test_publication_fields_do_not_change_hash(self):
		base = {"model": "m"}
		self.assertEqual(
			hash_config(_clean(base)),
			hash_config(_clean(dict(base, publication_mode="gated", published_snapshot="ACS-1"))),
		)
