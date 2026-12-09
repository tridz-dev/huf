"""Eval report invariants: every scope's counts add up and use one vocabulary.

A case is decided, undecided or errored per question. The headline row counts a case as answered only
when every question was decided, so a judge that sits on 0.5 for every case shows up as undecided in the
headline, the question header, the matrix and the calibration note alike.
"""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from huf.ai.decision.evaluation import metrics as m

QUESTIONS = {"queue": "select", "urgent": "judge"}


def _ans(value, confidence=None):
	return {"value": value, "probabilities": None, "confidence": confidence}


def _result(idx, expected, actual, outcome="answered"):
	scored = m.score_case(expected, actual if outcome == "answered" else None, QUESTIONS)
	return {
		"case_idx": idx, "deployment": "d", "weight": 1.0, "outcome": outcome,
		"correct": scored["correct"], "per_question": scored["per_question"],
		"latency_ms": 5.0, "cost": 0.0,
	}


def _urgent_undecided_run():
	"""12 cases: the queue is always decided, the urgent judge is 0.5 on 11 and decided on one;
	one more case errors outright (so it is also in the 12)."""
	rows = []
	for idx in range(10):
		rows.append(_result(idx, {"queue": "a", "urgent": "yes"}, {"queue": _ans("a", 0.9), "urgent": _ans(0.5)}))
	rows.append(_result(10, {"queue": "a", "urgent": "yes"}, {"queue": _ans("a", 0.9), "urgent": _ans(0.5)}))
	rows.append(_result(11, {"queue": "a", "urgent": "yes"}, {"queue": _ans("a", 0.9), "urgent": _ans(0.9)}))
	return rows


class UndecidedAggregateTests(unittest.TestCase):
	def setUp(self):
		self.rows = _urgent_undecided_run()
		self.metrics = m.deployment_metrics(self.rows, QUESTIONS)

	def test_headline_abstain_reflects_question_abstentions(self):
		got = self.metrics
		self.assertEqual((got["n_cases"], got["n_answered"], got["n_abstained"], got["n_errored"]), (12, 1, 11, 0))
		self.assertAlmostEqual(got["abstain_rate"], 11 / 12)

	def test_question_counts_use_the_same_numbers(self):
		urgent = self.metrics["per_question"]["urgent"]
		self.assertEqual((urgent["n_answered"], urgent["n_undecided"], urgent["n_errored"]), (1, 11, 0))
		queue = self.metrics["per_question"]["queue"]
		self.assertEqual((queue["n_answered"], queue["n_undecided"], queue["n_errored"]), (12, 0, 0))
		self.assertEqual(urgent["confusion"]["true"][m.ABSTAIN_LABEL], 11)

	def test_calibration_is_scoped_per_question(self):
		urgent = self.metrics["per_question"]["urgent"]["calibration"]
		queue = self.metrics["per_question"]["queue"]["calibration"]
		self.assertEqual(urgent["n_points"], 1)
		self.assertEqual(urgent["n_undecided_excluded"], 11)
		self.assertEqual(queue["n_points"], 12)
		self.assertEqual(queue["n_undecided_excluded"], 0)

	def test_urgent_with_no_decided_case_has_no_calibration_points(self):
		rows = [r for r in self.rows if r["case_idx"] != 11]
		urgent = m.deployment_metrics(rows, QUESTIONS)["per_question"]["urgent"]
		self.assertEqual(urgent["calibration"]["n_points"], 0)
		self.assertEqual(urgent["n_answered"], 0)

	def test_metrics_carry_a_version(self):
		self.assertEqual(m.run_metrics(self.rows, QUESTIONS)["metrics_version"], m.METRICS_VERSION)


class InvariantTests(unittest.TestCase):
	def _scopes(self, rows):
		out = m.deployment_metrics(rows, QUESTIONS)
		yield "deployment", out["n_cases"], out["n_answered"] + out["n_abstained"] + out["n_errored"]
		for question_id, q in out["per_question"].items():
			yield question_id, q["n"], q["n_answered"] + q["n_undecided"] + q["n_errored"]
			yield f"{question_id} unanswered", q["n_unanswered"], q["n_undecided"] + q["n_errored"]

	def test_counts_add_up_for_every_scope(self):
		mixed = _urgent_undecided_run() + [
			_result(12, {"queue": "b", "urgent": "no"}, None, "error"),
			_result(13, {"queue": "a", "urgent": "yes"}, None, "abstained"),
			_result(14, {"queue": "a"}, {"queue": _ans("b", 0.4)}),
		]
		for rows in ([], mixed, mixed[:1], mixed[11:], _urgent_undecided_run()):
			for scope, total, parts in self._scopes(rows):
				self.assertEqual(total, parts, scope)

	def test_rates_match_their_counts(self):
		out = m.deployment_metrics(_urgent_undecided_run(), QUESTIONS)
		for question_id, q in out["per_question"].items():
			self.assertAlmostEqual(q["answered_rate"], q["n_answered"] / q["n"], msg=question_id)
			self.assertAlmostEqual(q["undecided_rate"], q["n_undecided"] / q["n"], msg=question_id)
		self.assertAlmostEqual(out["abstain_rate"], out["n_abstained"] / out["n_cases"])

	def test_case_and_question_state_are_exclusive(self):
		for item in _urgent_undecided_run() + [_result(20, {"queue": "a"}, None, "error")]:
			self.assertIn(m.case_state(item), ("answered", "undecided", "errored"))
			for row in item["per_question"].values():
				self.assertIn(m.question_state(item, row), ("decided", "undecided", "errored"))


class RecomputeTests(unittest.TestCase):
	def test_recompute_rebuilds_old_aggregates_from_stored_results(self):
		from huf.ai.decision.evaluation import recompute, runner

		stored = []
		for item in _urgent_undecided_run():
			stored.append(SimpleNamespace(
				case_idx=item["case_idx"], deployment="d", outcome="answered", correct=item["correct"],
				per_question_json=json.dumps(item["per_question"]), latency_ms=5, cost=0,
				decision_call=None, error_code=None, score=0,
			))
		old = {"by_deployment": {"d": {"n_cases": 12, "n_answered": 12, "n_abstained": 0, "n_errored": 0}}}
		doc = SimpleNamespace(
			name="EVR-1", status="Done", policy="p", policy_version_doc="v", eval_set="S", set_fingerprint="",
			results=stored, metrics_json=json.dumps(old), save=mock.Mock(),
		)
		with (
			mock.patch.object(runner.frappe, "get_doc", return_value=doc),
			mock.patch.object(runner.frappe, "db", mock.Mock(exists=mock.Mock(return_value=False))),
			mock.patch.object(runner.datasets, "questions_for_policy", return_value=QUESTIONS),
			mock.patch.object(recompute, "_stored_answers", side_effect=lambda call: {
				"queue": {"value": "a", "confidence": 0.9}, "urgent": {"value": 0.5, "confidence": None},
			}),
			mock.patch("huf.ai.decision.api.common.require_capability") as capability,
		):
			for row in stored:
				row.decision_call = "DC-1"
			out = runner.recompute_eval_run_metrics("EVR-1")
		capability.assert_called_once_with("decision.author")
		saved = json.loads(doc.metrics_json)
		self.assertEqual(saved["metrics_version"], m.METRICS_VERSION)
		self.assertEqual(saved["by_deployment"]["d"]["n_abstained"], 12)
		self.assertEqual(out["metrics"], saved)
		doc.save.assert_called_once()

	def test_recompute_refuses_a_run_still_going(self):
		from huf.ai.decision.evaluation import recompute, runner

		doc = SimpleNamespace(name="EVR-2", status="Running")
		with (
			mock.patch.object(runner.frappe, "get_doc", return_value=doc),
			mock.patch("huf.ai.decision.api.common.require_capability"),
			mock.patch.object(runner.frappe, "throw", side_effect=RuntimeError("busy")),
		):
			with self.assertRaises(RuntimeError):
				runner.recompute_eval_run_metrics("EVR-2")


if __name__ == "__main__":
	unittest.main()
