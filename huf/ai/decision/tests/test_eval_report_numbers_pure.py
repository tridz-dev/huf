"""Hand-computed checks of the eval report numbers: counts, denominators, confusion matrices.

The expected values in ``HandComputedRunTests`` were worked out on paper from the six cases in
``_cases``; see the definitions at the top of ``huf.ai.decision.evaluation.metrics``.
"""

from __future__ import annotations

import random
import unittest

from huf.ai.decision.evaluation import datasets
from huf.ai.decision.evaluation import metrics as m

QUESTIONS = {"queue": "select", "urgent": "judge"}
NONE = m.NONE_LABEL
UNDECIDED = m.ABSTAIN_LABEL


def _result(idx, expected, actual, outcome, weight=1.0):
	scored = m.score_case(expected, actual if outcome == "answered" else None, QUESTIONS)
	return {
		"case_idx": idx,
		"deployment": "d",
		"weight": weight,
		"outcome": outcome,
		"correct": scored["correct"],
		"per_question": scored["per_question"],
		"latency_ms": 10.0,
		"cost": 0.01,
	}


def _ans(value, confidence=None):
	return {"value": value, "probabilities": None, "confidence": confidence}


def _cases():
	return [
		# c0: both right.
		_result(0, {"queue": "a", "urgent": "yes"}, {"queue": _ans("a", 0.8), "urgent": _ans(0.9)}, "answered"),
		# c1: queue wrong, urgent right.
		_result(1, {"queue": "a", "urgent": "no"}, {"queue": _ans("b", 0.6), "urgent": _ans(0.2)}, "answered"),
		# c2: queue right, urgent wrong.
		_result(2, {"queue": "b", "urgent": "yes"}, {"queue": _ans("b", 0.9), "urgent": _ans(0.3)}, "answered"),
		# c3: errored, weight 2.
		_result(3, {"queue": "b", "urgent": "no"}, None, "error", weight=2.0),
		# c4: abstained.
		_result(4, {"queue": "a", "urgent": "yes"}, None, "abstained"),
		# c5: only the queue is labelled.
		_result(5, {"queue": "b"}, {"queue": _ans("b", 0.7), "urgent": _ans(0.9)}, "answered"),
	]


class HandComputedRunTests(unittest.TestCase):
	def setUp(self):
		self.metrics = m.deployment_metrics(_cases(), QUESTIONS)

	def test_case_counts(self):
		got = self.metrics
		self.assertEqual(
			(got["n_cases"], got["n_answered"], got["n_abstained"], got["n_errored"], got["n_correct"]),
			(6, 4, 1, 1, 2),
		)
		self.assertEqual(got["n_cases"], got["n_answered"] + got["n_abstained"] + got["n_errored"])

	def test_headline_accuracy_is_case_level(self):
		# Correct cases: c0 and c5. Weights: c3 counts twice, so 2 of 7 weighted, 2 of 6 plain.
		self.assertAlmostEqual(self.metrics["accuracy"], 2 / 7)
		self.assertAlmostEqual(self.metrics["accuracy_unweighted"], 2 / 6)
		self.assertAlmostEqual(self.metrics["weight_total"], 7.0)
		# Of the 4 answered cases, c0 and c5 are right.
		self.assertAlmostEqual(self.metrics["answered_accuracy"], 2 / 4)
		self.assertAlmostEqual(self.metrics["error_rate"], 1 / 6)
		self.assertAlmostEqual(self.metrics["abstain_rate"], 1 / 6)

	def test_queue_question(self):
		q = self.metrics["per_question"]["queue"]
		self.assertEqual((q["n"], q["n_answered"], q["n_unanswered"], q["n_correct"]), (6, 4, 2, 3))
		self.assertAlmostEqual(q["accuracy"], 3 / 6)
		self.assertEqual(q["confusion"], {"a": {"a": 1, "b": 1, UNDECIDED: 1}, "b": {"b": 2, NONE: 1}})
		self.assertAlmostEqual(q["per_label"]["a"]["precision"], 1.0)
		self.assertAlmostEqual(q["per_label"]["a"]["recall"], 1 / 3)
		self.assertAlmostEqual(q["per_label"]["a"]["f1"], 0.5)
		self.assertAlmostEqual(q["per_label"]["b"]["precision"], 2 / 3)
		self.assertAlmostEqual(q["per_label"]["b"]["recall"], 2 / 3)
		self.assertEqual(q["per_label"]["b"]["support"], 3)
		self.assertAlmostEqual(q["macro_f1"], (0.5 + 2 / 3) / 2)

	def test_urgent_question_skips_unlabelled_case(self):
		u = self.metrics["per_question"]["urgent"]
		# c5 has no urgent label, so it is not in this question's denominator.
		self.assertEqual((u["n"], u["n_answered"], u["n_unanswered"], u["n_correct"]), (5, 3, 2, 2))
		self.assertAlmostEqual(u["accuracy"], 2 / 5)
		self.assertEqual(u["confusion"], {"true": {"true": 1, "false": 1, UNDECIDED: 1}, "false": {"false": 1, NONE: 1}})
		self.assertAlmostEqual(u["per_label"]["true"]["f1"], 0.5)
		self.assertAlmostEqual(u["per_label"]["false"]["precision"], 0.5)
		self.assertAlmostEqual(u["macro_f1"], 0.5)

	def test_headline_macro_f1_is_mean_of_question_macro_f1(self):
		self.assertAlmostEqual(self.metrics["macro_f1"], ((0.5 + 2 / 3) / 2 + 0.5) / 2)

	def test_calibration_counts_answers_not_cases(self):
		cal = self.metrics["calibration"]
		# Answered question answers with a confidence: queue 4 (c0,c1,c2,c5) + urgent 3 (c0,c1,c2).
		self.assertEqual(cal["n_points"], 7)
		self.assertEqual(sum(b["count"] for b in cal["bins"]), 7)
		self.assertEqual(cal["n_cases"], 4)

	def test_headline_and_question_figures_differ_by_definition(self):
		# Case accuracy (2/6) is below each question's accuracy because a case needs every question.
		self.assertLess(self.metrics["accuracy_unweighted"], self.metrics["per_question"]["queue"]["accuracy"])


class EdgeCaseTests(unittest.TestCase):
	def test_all_errored_run(self):
		results = [_result(i, {"queue": "a", "urgent": "yes"}, None, "error") for i in range(3)]
		got = m.deployment_metrics(results, QUESTIONS)
		self.assertEqual((got["n_cases"], got["n_answered"], got["n_errored"], got["n_correct"]), (3, 0, 3, 0))
		self.assertEqual(got["accuracy"], 0.0)
		self.assertIsNone(got["answered_accuracy"])
		self.assertIsNone(got["cost_per_correct"])
		self.assertEqual(got["calibration"]["n_points"], 0)
		self.assertEqual(got["per_question"]["queue"]["confusion"], {"a": {NONE: 3}})
		# Nothing was ever predicted, so every label has recall 0 and F1 0.
		self.assertEqual(got["per_question"]["queue"]["macro_f1"], 0.0)

	def test_empty_run(self):
		got = m.deployment_metrics([], QUESTIONS)
		self.assertEqual(got["n_cases"], 0)
		self.assertIsNone(got["accuracy"])
		self.assertIsNone(got["accuracy_unweighted"])

	def test_score_question_mae_ignores_unanswered(self):
		questions = {"s": "score"}
		answered = m.score_case({"s": 0.5}, {"s": _ans(0.7)}, questions)
		errored = m.score_case({"s": 0.5}, None, questions)
		results = [
			{"case_idx": 0, "outcome": "answered", "correct": answered["correct"], "per_question": answered["per_question"], "weight": 1.0},
			{"case_idx": 1, "outcome": "error", "correct": errored["correct"], "per_question": errored["per_question"], "weight": 1.0},
		]
		got = m.deployment_metrics(results, questions)["per_question"]["s"]
		self.assertEqual((got["n"], got["n_scored"], got["n_unanswered"]), (2, 1, 1))
		self.assertAlmostEqual(got["mae"], 0.2)
		self.assertEqual(got["n_correct"], 0)


class ExpandDottedStateTests(unittest.TestCase):
	def test_flat_keys_become_nested(self):
		flat = {"ticket.body": "b", "ticket.subject": "s"}
		self.assertEqual(datasets.expand_dotted_state(flat), {"ticket": {"body": "b", "subject": "s"}})

	def test_nested_state_untouched(self):
		nested = {"ticket": {"body": "b"}}
		self.assertIs(datasets.expand_dotted_state(nested), nested)

	def test_nested_value_wins_over_dotted_duplicate(self):
		got = datasets.expand_dotted_state({"ticket": {"body": "new"}, "ticket.body": "old", "ticket.subject": "s"})
		self.assertEqual(got, {"ticket": {"body": "new", "subject": "s"}})

	def test_non_dict_passthrough(self):
		self.assertEqual(datasets.expand_dotted_state([1]), [1])


class RandomRunInvariantTests(unittest.TestCase):
	"""Recompute every count by brute force on random runs and compare with the module."""

	def test_invariants(self):
		rng = random.Random(7)
		labels = ["a", "b", "c"]
		for _ in range(60):
			results = []
			for idx in range(rng.randint(1, 15)):
				outcome = rng.choice(["answered", "answered", "abstained", "error"])
				expected = {"queue": rng.choice(labels)}
				if rng.random() < 0.7:
					expected["urgent"] = rng.choice(["yes", "no"])
				actual = {"queue": _ans(rng.choice(labels), rng.random()), "urgent": _ans(rng.random())}
				results.append(_result(idx, expected, actual, outcome, weight=float(rng.randint(0, 3))))
			got = m.deployment_metrics(results, QUESTIONS)
			self.assertEqual(got["n_cases"], len(results))
			self.assertEqual(got["n_cases"], got["n_answered"] + got["n_abstained"] + got["n_errored"])
			self.assertEqual(got["n_correct"], sum(1 for r in results if r["correct"]))
			self.assertTrue(all(r["outcome"] == "answered" for r in results if r["correct"]))
			for qid, q in got["per_question"].items():
				rows = [r["per_question"][qid] for r in results if qid in r["per_question"]]
				self.assertEqual(q["n"], len(rows))
				self.assertEqual(q["n_correct"], sum(1 for row in rows if row["correct"]))
				self.assertEqual(sum(sum(row.values()) for row in q["confusion"].values()), q["n"])
				diagonal = sum(row.get(label, 0) for label, row in q["confusion"].items())
				self.assertEqual(diagonal, q["n_correct"])
				self.assertLessEqual(q["n_answered"], q["n"])
			points = sum(1 for r in results for row in r["per_question"].values() if row["confidence"] is not None)
			self.assertEqual(got["calibration"]["n_points"], points)
			if got["accuracy"] is not None:
				self.assertTrue(0.0 <= got["accuracy"] <= 1.0)


if __name__ == "__main__":
	unittest.main()
