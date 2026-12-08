"""Hand-computed tests for abstention (undecided answers) in the eval metrics. No site needed."""

from __future__ import annotations

import unittest

from huf.ai.decision.evaluation import metrics as m

QUESTIONS = {"urgent": "judge"}

# (expected, judge probability, reported confidence)
CASES = [
	("yes", 0.7, 0.9),  # decided yes, right
	("no", 0.3, 0.8),  # decided no, right
	("yes", 0.5, 1.0),  # undecided
	("no", 0.5, 1.0),  # undecided
	("yes", 0.3, 0.8),  # decided no, wrong
	("no", 0.7, 0.7),  # decided yes, wrong
]


def _results():
	out = []
	for idx, (expected, probability, confidence) in enumerate(CASES):
		scored = m.score_case(
			{"urgent": expected}, {"urgent": {"value": probability, "confidence": confidence}}, QUESTIONS
		)
		out.append(
			{
				"case_idx": idx,
				"deployment": "d",
				"weight": 1.0,
				"outcome": "answered",
				"correct": scored["correct"],
				"per_question": scored["per_question"],
				"latency_ms": 10.0,
				"cost": 0.0,
			}
		)
	return out


class JudgeAbstentionTests(unittest.TestCase):
	def test_half_probability_is_an_abstention_not_true(self):
		scored = m.score_question("judge", "yes", {"value": 0.5, "confidence": 1.0})
		self.assertTrue(scored["abstained"])
		self.assertFalse(scored["correct"])
		self.assertIsNone(scored["actual"])
		self.assertIsNone(scored["confidence"])

	def test_decisive_probabilities_are_not_abstentions(self):
		for probability, label in ((0.7, True), (0.3, False), (0.51, True), (0.49, False)):
			scored = m.score_question("judge", "yes", {"value": probability})
			self.assertFalse(scored["abstained"], probability)
			self.assertIs(scored["actual"], label)

	def test_explicit_undecided_kind_abstains(self):
		scored = m.score_question("select", "a", {"kind": "undecided", "value": None})
		self.assertTrue(scored["abstained"])
		self.assertFalse(scored["correct"])

	def test_expected_label_no_with_half_is_not_correct(self):
		self.assertFalse(m.score_question("judge", "no", {"value": 0.5})["correct"])


class AbstentionMetricsTests(unittest.TestCase):
	def setUp(self):
		self.metrics = m.deployment_metrics(_results(), QUESTIONS)
		self.q = self.metrics["per_question"]["urgent"]

	def test_confusion_has_its_own_abstain_column(self):
		self.assertEqual(
			self.q["confusion"],
			{
				"true": {"true": 1, "false": 1, m.ABSTAIN_LABEL: 1},
				"false": {"false": 1, "true": 1, m.ABSTAIN_LABEL: 1},
			},
		)

	def test_counts_and_rates_next_to_accuracy(self):
		self.assertEqual(self.q["n"], 6)
		self.assertEqual(self.q["n_correct"], 2)
		self.assertEqual(self.q["n_undecided"], 2)
		self.assertEqual(self.q["n_decided"], 4)
		self.assertAlmostEqual(self.q["accuracy"], 2 / 6)
		self.assertAlmostEqual(self.q["answered_accuracy"], 2 / 4)
		self.assertAlmostEqual(self.q["answered_rate"], 4 / 6)
		self.assertAlmostEqual(self.q["undecided_rate"], 2 / 6)

	def test_per_label_scores_ignore_abstentions_as_predictions(self):
		true = self.q["per_label"]["true"]
		# predicted true twice (case 1 right, case 6 wrong); support 3 (one abstained).
		self.assertAlmostEqual(true["precision"], 1 / 2)
		self.assertAlmostEqual(true["recall"], 1 / 3)
		self.assertEqual(true["support"], 3)
		self.assertNotIn(m.ABSTAIN_LABEL, self.q["per_label"])

	def test_calibration_excludes_abstentions(self):
		cal = self.metrics["calibration"]
		self.assertEqual(cal["n_points"], 4)
		self.assertEqual(cal["n_undecided_excluded"], 2)
		self.assertAlmostEqual(cal["brier"], 1.18 / 4)
		self.assertAlmostEqual(cal["ece"], 0.35)
		self.assertEqual(sum(b["count"] for b in cal["bins"]), 4)
		self.assertEqual(cal["bins"][10 - 1]["count"], 1)

	def test_case_never_correct_when_undecided(self):
		self.assertEqual(self.metrics["n_correct"], 2)


if __name__ == "__main__":
	unittest.main()
