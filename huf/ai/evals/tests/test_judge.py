"""Unit tests for Decision Runtime judge metrics (FakeDecisionBackend, no DB).
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_judge
"""

import unittest

from huf.ai.decision.backends.fake import FakeDecisionBackend
from huf.ai.decision.types import (
	DecisionAnswer,
	DecisionCapabilities,
	DecisionIdentity,
	DecisionStatus,
	QuestionKind,
)
from huf.ai.evals import judge as J


def fake(value=0.8, **kw):
	answers = {m: DecisionAnswer(m, QuestionKind.JUDGE, value, confidence=1.0) for m in J.METRICS}
	return FakeDecisionBackend(answers=answers, **kw)


CASE = {"input_prompt": "Capital of France?", "expected_output": "Paris", "rubric": "Must say Paris"}


class TestRequestConstruction(unittest.TestCase):
	def test_deterministic(self):
		a = J.build_request(J.ANSWER_CORRECTNESS, question="q", expected="e", actual="a", rubric="r")
		b = J.build_request(J.ANSWER_CORRECTNESS, question="q", expected="e", actual="a", rubric="r")
		self.assertEqual(a, b)

	def test_judge_only_and_pinned_policy(self):
		for m in J.METRICS:
			p = J.policy_for(m)
			self.assertEqual({q.kind for q in p.questions}, {QuestionKind.JUDGE})
			self.assertEqual(p.version, J.version_key(m))
			self.assertEqual(p.version, J.version_key(m))

	def test_policy_stable_across_rubrics(self):
		a = J.build_request(J.ANSWER_CORRECTNESS, rubric="one").policy.fingerprint
		self.assertEqual(
			J.validate_policy(J.build_request(J.ANSWER_CORRECTNESS, rubric="two").policy).fingerprint,
			J.validate_policy(J.build_request(J.ANSWER_CORRECTNESS, rubric="one").policy).fingerprint,
		)
		self.assertEqual(a, "")

	def test_unknown_metric(self):
		with self.assertRaises(ValueError):
			J.policy_for("nope")

	def test_sanitizes_control_chars_and_truncates(self):
		req = J.build_request(J.ANSWER_CORRECTNESS, actual="a\x00b\x1f" + "x" * 10000)
		self.assertNotIn("\x00", req.state["actual"])
		self.assertEqual(len(req.state["actual"]), J.MAX_TEXT_CHARS)

	def test_identity_sanitized(self):
		req = J.build_request(J.ANSWER_CORRECTNESS, identity=DecisionIdentity(canonical_model="m" * 500))
		self.assertLessEqual(len(req.identity.canonical_model or ""), 500)


class TestEvidence(unittest.TestCase):
	def test_permission_filter_and_bounds(self):
		chunks = [{"text": "public"}, {"text": "secret", "private": True}, "plain"]
		out = J.filter_evidence(chunks, can_read=lambda c: not (isinstance(c, dict) and c.get("private")))
		self.assertEqual(out, ["public", "plain"])
		self.assertEqual(len(J.filter_evidence(["x"] * 50)), J.MAX_EVIDENCE_CHUNKS)

	def test_split_claims_capped(self):
		text = " ".join(f"Claim number {i} is here." for i in range(20))
		self.assertEqual(len(J.split_claims(text, 3)), 3)
		self.assertEqual(J.split_claims(text, 3), J.split_claims(text, 3))


class TestScoring(unittest.TestCase):
	def test_answer_correctness_persists_policy_pin(self):
		out = J.judge_case(CASE, "Paris", fake(0.9), metrics=[J.ANSWER_CORRECTNESS])
		m = out["judge"][J.ANSWER_CORRECTNESS]
		self.assertEqual((m["status"], m["score"], m["policy_version"]), ("ok", 0.9, "answer_correctness.v1"))
		self.assertEqual(len(m["policy_fingerprint"]), 64)

	def test_faithfulness_per_claim_mean(self):
		out = J.judge_case(
			CASE,
			"Paris is in France. It is big.",
			fake(0.5),
			metrics=[J.FAITHFULNESS],
			evidence=["Paris is in France"],
		)
		m = out["judge"][J.FAITHFULNESS]
		self.assertEqual(m["score"], 0.5)
		self.assertEqual(m["details"]["claims"], 2)

	def test_faithfulness_no_evidence_is_error_not_fail(self):
		out = J.judge_case(
			CASE, "Paris", fake(), metrics=[J.FAITHFULNESS], evidence=[], can_read=lambda c: False
		)
		self.assertEqual(out["judge"][J.FAITHFULNESS]["status"], "error")

	def test_unreadable_evidence_never_sent(self):
		backend = fake()
		J.judge_case(
			CASE,
			"Paris is great.",
			backend,
			metrics=[J.FAITHFULNESS],
			evidence=["ok", "secret"],
			can_read=lambda c: c != "secret",
		)
		self.assertNotIn("secret", str(backend.last_request.state))

	def test_repeat_median(self):
		backend = fake(0.2)
		s = J.judge_metric(J.ANSWER_CORRECTNESS, backend, repeat=3, actual="a")
		self.assertEqual(backend.call_count, 3)
		self.assertEqual(s.score, 0.2)

	def test_outage_is_error_status(self):
		s = J.judge_case(
			CASE, "Paris", fake(status=DecisionStatus.UNAVAILABLE), metrics=[J.ANSWER_CORRECTNESS]
		)
		m = s["judge"][J.ANSWER_CORRECTNESS]
		self.assertEqual(m["status"], "error")
		self.assertIsNone(m["score"])

	def test_capability_check_fails_early(self):
		caps = DecisionCapabilities(primitives=frozenset({QuestionKind.SELECT}))
		with self.assertRaises(J.JudgeUnavailableError):
			J.judge_case(CASE, "x", FakeDecisionBackend(capabilities=caps))

	def test_decision_calls_recorded_via_sink(self):
		seen = []
		s = J.judge_metric(J.REFUSAL, fake(), telemetry_sink=seen.append, actual="no")
		self.assertEqual(len(seen), 1)
		self.assertTrue(s.decision_calls[0].startswith("decision-"))

	def test_judge_cost_separate(self):
		out = J.judge_case(CASE, "Paris", fake(), metrics=[J.ANSWER_CORRECTNESS])
		self.assertEqual(out["judge_cost"], 0.0)


class TestThresholds(unittest.TestCase):
	JUDGE = {  # noqa: RUF012
		"answer_correctness": {"status": "ok", "score": 0.4},
		"faithfulness_to_evidence": {"status": "error", "score": None},
	}

	def test_no_threshold_never_flips(self):
		self.assertEqual(J.apply_thresholds("Pass", self.JUDGE, None), ("Pass", []))

	def test_threshold_flips_with_reason(self):
		status, reasons = J.apply_thresholds("Pass", self.JUDGE, {"answer_correctness": 0.7})
		self.assertEqual(status, "Fail")
		self.assertIn("answer_correctness", reasons[0])

	def test_errored_metric_never_fails(self):
		self.assertEqual(J.apply_thresholds("Pass", self.JUDGE, {"faithfulness_to_evidence": 0.9})[0], "Pass")

	def test_error_status_preserved(self):
		self.assertEqual(J.apply_thresholds("Error", self.JUDGE, {"answer_correctness": 0.9})[0], "Error")

	def test_at_threshold_passes(self):
		self.assertEqual(J.apply_thresholds("Pass", self.JUDGE, {"answer_correctness": 0.4})[0], "Pass")


class TestSelfJudge(unittest.TestCase):
	def test_warns_same_model(self):
		self.assertIsNotNone(J.self_judging_warning("GPT-4o", "gpt-4o"))
		self.assertIsNone(J.self_judging_warning("a", "b"))
		self.assertIsNone(J.self_judging_warning(None, "b"))
