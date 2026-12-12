"""Table-driven tests for the pure evaluation metric functions (no site needed)."""

from __future__ import annotations

import unittest

from huf.ai.decision.evaluation import metrics as m


def _result(dep, correct, outcome="answered", latency=10.0, cost=0.01, per_question=None, weight=1.0):
	return {
		"deployment": dep,
		"correct": correct,
		"outcome": outcome,
		"latency_ms": latency,
		"cost": cost,
		"weight": weight,
		"per_question": per_question or {},
	}


class ScoreCaseTests(unittest.TestCase):
	QUESTIONS = {"q1": "select", "q2": "judge", "q3": "score"}

	def test_select_hit_and_miss(self):
		hit = m.score_case({"q1": "a"}, {"q1": {"value": "a"}}, self.QUESTIONS)
		miss = m.score_case({"q1": "a"}, {"q1": {"value": "b"}}, self.QUESTIONS)
		self.assertTrue(hit["correct"])
		self.assertEqual(hit["score"], 1.0)
		self.assertFalse(miss["correct"])
		self.assertEqual(miss["score"], 0.0)

	def test_judge_coerces_expected_words(self):
		for word, prob, ok in [
			("yes", 0.9, True),
			("no", 0.2, True),
			("true", 0.1, False),
			(False, 0.7, False),
			(1, 0.6, True),
		]:
			scored = m.score_case({"q2": word}, {"q2": {"value": prob}}, self.QUESTIONS)
			self.assertEqual(scored["correct"], ok, (word, prob))

	def test_judge_confidence_derived_from_probability(self):
		scored = m.score_case({"q2": "yes"}, {"q2": {"value": 0.2}}, self.QUESTIONS)
		self.assertAlmostEqual(scored["per_question"]["q2"]["confidence"], 0.8)

	def test_score_numeric_abs_error(self):
		scored = m.score_case({"q3": 0.8}, {"q3": {"value": 0.5}}, self.QUESTIONS)
		self.assertAlmostEqual(scored["per_question"]["q3"]["abs_err"], 0.3)
		self.assertFalse(scored["correct"])
		self.assertAlmostEqual(scored["score"], 0.7)

	def test_score_candidate_id_uses_top_probability(self):
		actual = {"q3": {"value": "x", "probabilities": {"x": 0.2, "y": 0.8}}}
		scored = m.score_case({"q3": "y"}, actual, self.QUESTIONS)
		self.assertTrue(scored["correct"])

	def test_missing_expected_key_skipped(self):
		scored = m.score_case({"q1": "a"}, {"q1": {"value": "a"}, "q2": {"value": 0.9}}, self.QUESTIONS)
		self.assertEqual(list(scored["per_question"]), ["q1"])

	def test_abstain_or_error_is_wrong(self):
		scored = m.score_case({"q1": "a"}, None, self.QUESTIONS)
		self.assertFalse(scored["correct"])
		self.assertEqual(scored["score"], 0.0)

	def test_empty_expected_never_correct(self):
		self.assertFalse(m.score_case({}, {"q1": {"value": "a"}}, self.QUESTIONS)["correct"])

	def test_confidence_clamped(self):
		scored = m.score_case({"q1": "a"}, {"q1": {"value": "a", "confidence": 3}}, self.QUESTIONS)
		self.assertEqual(scored["per_question"]["q1"]["confidence"], 1.0)


class AccuracyTests(unittest.TestCase):
	def test_weighted(self):
		rows = [_result("d", True, weight=3), _result("d", False, weight=1)]
		self.assertAlmostEqual(m.accuracy(rows), 0.75)

	def test_empty_is_none(self):
		self.assertIsNone(m.accuracy([]))

	def test_errors_count_as_wrong(self):
		rows = [_result("d", True), _result("d", False, outcome="error")]
		self.assertAlmostEqual(m.accuracy(rows), 0.5)

	def test_negative_weight_falls_back_to_one(self):
		self.assertAlmostEqual(m.accuracy([_result("d", True, weight=-5), _result("d", False)]), 0.5)


class ConfusionTests(unittest.TestCase):
	PAIRS = [("a", "a"), ("a", "a"), ("a", "b"), ("b", "b"), ("b", "a"), ("c", "a"), ("c", "__none__")]

	def test_matrix_counts(self):
		matrix = m.confusion_matrix(self.PAIRS)
		self.assertEqual(matrix["a"], {"a": 2, "b": 1})
		self.assertEqual(matrix["c"], {"a": 1, "__none__": 1})

	def test_precision_recall_f1(self):
		stats = m.precision_recall_f1(m.confusion_matrix(self.PAIRS))
		self.assertAlmostEqual(stats["a"]["precision"], 2 / 4)
		self.assertAlmostEqual(stats["a"]["recall"], 2 / 3)
		self.assertAlmostEqual(stats["b"]["precision"], 1 / 2)
		self.assertAlmostEqual(stats["b"]["recall"], 1 / 2)
		self.assertIsNone(stats["c"]["precision"])
		self.assertEqual(stats["c"]["recall"], 0.0)
		self.assertEqual(stats["c"]["f1"], 0.0)
		self.assertNotIn("__none__", stats)

	def test_macro_f1(self):
		matrix = m.confusion_matrix(self.PAIRS)
		a_f1 = 2 * 0.5 * (2 / 3) / (0.5 + 2 / 3)
		self.assertAlmostEqual(m.macro_f1(matrix), (a_f1 + 0.5 + 0.0) / 3)

	def test_macro_f1_empty(self):
		self.assertIsNone(m.macro_f1({}))


class MaeCalibrationTests(unittest.TestCase):
	def test_mae(self):
		self.assertAlmostEqual(m.mae([(1, 0.5), (0, 0.25)]), 0.375)
		self.assertIsNone(m.mae([]))

	def test_calibration_perfect(self):
		report = m.calibration([(1.0, True), (1.0, True), (0.0, False)])
		self.assertAlmostEqual(report["ece"], 0.0)
		self.assertAlmostEqual(report["brier"], 0.0)
		self.assertEqual(len(report["bins"]), 10)

	def test_calibration_overconfident(self):
		report = m.calibration([(0.9, True), (0.9, False)], bins=10)
		self.assertAlmostEqual(report["ece"], 0.4)
		self.assertAlmostEqual(report["brier"], (0.01 + 0.81) / 2)
		bucket = report["bins"][9]
		self.assertEqual(bucket["count"], 2)
		self.assertAlmostEqual(bucket["accuracy"], 0.5)

	def test_calibration_clamps_and_empty(self):
		report = m.calibration([(5, True), (-1, False)])
		self.assertEqual(report["bins"][9]["count"], 1)
		self.assertEqual(report["bins"][0]["count"], 1)
		self.assertIsNone(m.calibration([])["ece"])


class LatencyCostTests(unittest.TestCase):
	def test_percentiles(self):
		out = m.latency_percentiles(range(1, 101))
		self.assertEqual(out["p50"], 50)
		self.assertEqual(out["p95"], 95)
		self.assertEqual(out["p99"], 99)
		self.assertAlmostEqual(out["mean"], 50.5)

	def test_percentiles_ignore_none_and_empty(self):
		self.assertEqual(m.latency_percentiles([None, 4.0])["p50"], 4.0)
		self.assertIsNone(m.latency_percentiles([])["p95"])

	def test_cost_summary(self):
		out = m.cost_summary([0.1, 0.3, None], 2)
		self.assertAlmostEqual(out["total_cost"], 0.4)
		self.assertAlmostEqual(out["cost_per_correct"], 0.2)
		self.assertAlmostEqual(out["mean_cost"], 0.2)

	def test_cost_per_correct_none_without_correct(self):
		self.assertIsNone(m.cost_summary([0.5], 0)["cost_per_correct"])


class DeploymentMetricsTests(unittest.TestCase):
	CONTRACT_KEYS = {
		"accuracy",
		"macro_f1",
		"mae",
		"abstain_rate",
		"error_rate",
		"p50_latency_ms",
		"p95_latency_ms",
		"total_cost",
		"cost_per_correct",
	}

	def _rows(self):
		questions = {"q1": "select", "q2": "score"}
		cases = [
			({"q1": "a", "q2": 0.5}, {"q1": {"value": "a", "confidence": 0.9}, "q2": {"value": 0.55}}),
			({"q1": "b", "q2": 0.5}, {"q1": {"value": "a", "confidence": 0.8}, "q2": {"value": 0.9}}),
			({"q1": "b", "q2": 0.5}, None),
		]
		rows = []
		for index, (expected, actual) in enumerate(cases):
			scored = m.score_case(expected, actual, questions)
			rows.append(
				{
					**_result(
						"d1",
						scored["correct"],
						outcome="answered" if actual else "error",
						latency=10 * (index + 1),
					),
					"per_question": scored["per_question"],
				}
			)
		return questions, rows

	def test_contract_keys_present(self):
		questions, rows = self._rows()
		out = m.deployment_metrics(rows, questions)
		self.assertTrue(self.CONTRACT_KEYS <= set(out))
		self.assertEqual(out["n_cases"], 3)
		self.assertAlmostEqual(out["accuracy"], 1 / 3)
		self.assertAlmostEqual(out["error_rate"], 1 / 3)
		self.assertAlmostEqual(out["mae"], 0.225)
		self.assertIn("q1", out["per_question"])
		self.assertIn("mae", out["per_question"]["q2"])

	def test_empty_results_do_not_divide_by_zero(self):
		out = m.deployment_metrics([], {"q1": "select"})
		self.assertIsNone(out["accuracy"])
		self.assertIsNone(out["error_rate"])
		self.assertEqual(out["total_cost"], 0.0)

	def test_run_metrics_groups_by_deployment(self):
		questions, rows = self._rows()
		other = [{**row, "deployment": "d2"} for row in rows[:1]]
		out = m.run_metrics(rows + other, questions)
		self.assertEqual(out["deployments"], ["d1", "d2"])
		self.assertEqual(out["by_deployment"]["d2"]["n_cases"], 1)


if __name__ == "__main__":
	unittest.main()
