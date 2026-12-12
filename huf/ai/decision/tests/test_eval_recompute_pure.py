"""Failure labels share the metrics classifier; recompute repairs legacy runs from Decision Calls."""

from __future__ import annotations

import json
import random
import unittest
from types import SimpleNamespace
from unittest import mock

from huf.ai.decision.evaluation import metrics as m
from huf.ai.decision.evaluation.counts import NOT_RECOMPUTABLE, failure_kind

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


class FailureKindTests(unittest.TestCase):
	def test_undecided_is_never_wrong_whatever_is_expected(self):
		for want in ("yes", "no"):
			item = _result(0, {"queue": "a", "urgent": want}, {"queue": _ans("b"), "urgent": _ans(0.5)})
			# queue is wrong AND urgent undecided: undecided wins.
			self.assertEqual(failure_kind(item), "undecided")

	def test_precedence(self):
		self.assertEqual(failure_kind(_result(0, {"queue": "a"}, None, "error")), "error")
		self.assertEqual(failure_kind(_result(0, {"queue": "a"}, None, "abstained")), "undecided")
		self.assertEqual(failure_kind(_result(0, {"queue": "a"}, {"queue": _ans("b")})), "wrong")
		self.assertIsNone(failure_kind(_result(0, {"queue": "a"}, {"queue": _ans("a")})))
		self.assertIsNone(failure_kind({"outcome": NOT_RECOMPUTABLE, "correct": False}))

	def test_undecided_labels_equal_metrics_count_for_random_runs(self):
		rng = random.Random(7)
		for _ in range(60):
			rows = []
			for idx in range(rng.randint(0, 40)):
				expected = {"queue": rng.choice("ab"), "urgent": rng.choice(["yes", "no"])}
				roll = rng.random()
				if roll < 0.1:
					rows.append(_result(idx, expected, None, "error"))
				elif roll < 0.2:
					rows.append(_result(idx, expected, None, "abstained"))
				else:
					actual = {"queue": _ans(rng.choice("ab")), "urgent": _ans(rng.choice([0.5, 0.1, 0.9]))}
					rows.append(_result(idx, expected, actual))
			out = m.deployment_metrics(rows, QUESTIONS)
			kinds = [failure_kind(r) for r in rows]
			self.assertEqual(kinds.count("undecided"), out["n_abstained"])
			self.assertEqual(kinds.count("error"), out["n_errored"])


def _legacy_row(idx, call, expected="yes", actual=True):
	"""A pre-v2 stored result: judge actual thresholded to true, no abstained flag."""
	per_question = {"urgent": {"kind": "judge", "expected": expected, "actual": actual, "confidence": 0.5,
		"correct": actual == (expected == "yes"), "abs_err": None}}
	return SimpleNamespace(
		case_idx=idx, deployment="d", outcome="answered", correct=per_question["urgent"]["correct"],
		per_question_json=json.dumps(per_question), latency_ms=5, cost=0, decision_call=call,
		error_code=None, score=1.0,
	)


class RecomputeLegacyTests(unittest.TestCase):
	def _run(self, rows, calls):
		from huf.ai.decision.evaluation import runner

		doc = SimpleNamespace(
			name="EVR-9", status="Done", policy="p", policy_version_doc="v", eval_set="S", set_fingerprint="",
			results=rows, metrics_json="{}", save=mock.Mock(),
		)

		def get_value(doctype, name, field):
			return calls.get(name)

		with (
			mock.patch.object(runner.frappe, "get_doc", return_value=doc),
			mock.patch.object(runner.frappe, "db", mock.Mock(exists=mock.Mock(return_value=False), get_value=get_value, commit=mock.Mock())),
			mock.patch.object(runner.datasets, "questions_for_policy", return_value={"urgent": "judge"}),
			mock.patch("huf.ai.decision.api.common.require_capability"),
		):
			return runner.recompute_eval_run_metrics("EVR-9"), doc

	def test_repairs_from_call_and_excludes_unrecoverable(self):
		rows = [_legacy_row(0, "DC-1"), _legacy_row(1, "DC-2"), _legacy_row(2, None), _legacy_row(3, "DC-GONE")]
		calls = {
			"DC-1": json.dumps({"urgent": {"kind": "judge", "value": 0.5, "probabilities": None, "confidence": 1.0}}),
			"DC-2": json.dumps({"urgent": 0.9}),  # bare legacy value
		}
		out, doc = self._run(rows, calls)
		self.assertEqual((out["repaired"], out["unrecoverable"]), (2, 2))
		self.assertEqual(rows[0].outcome, "answered")
		self.assertTrue(json.loads(rows[0].per_question_json)["urgent"]["abstained"])
		self.assertEqual(rows[1].correct, 1)
		self.assertEqual(rows[2].outcome, NOT_RECOMPUTABLE)
		self.assertEqual(rows[3].outcome, NOT_RECOMPUTABLE)
		self.assertIn("2 result", out["note"])
		d = out["metrics"]["by_deployment"]["d"]
		self.assertEqual((d["n_cases"], d["n_abstained"], d["n_answered"]), (2, 1, 1))
		self.assertEqual(out["metrics"]["n_not_recomputable"], 2)
		doc.save.assert_called_once()

	def test_recompute_is_repeatable(self):
		rows = [_legacy_row(0, None)]
		self._run(rows, {})
		out, _ = self._run(rows, {})
		self.assertEqual(out["unrecoverable"], 1)
		self.assertEqual(out["metrics"]["by_deployment"], {})


if __name__ == "__main__":
	unittest.main()
