"""Bench test: judge calls persist Decision Call rows with the pinned policy fingerprint.
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_judge_bench
"""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.decision.backends.fake import FakeDecisionBackend
from huf.ai.decision.persistence import make_frappe_telemetry_sink
from huf.ai.evals import judge as J


class TestJudgeBench(IntegrationTestCase):
	def test_decision_call_persisted(self):
		J.ensure_policies()
		J.ensure_policies()  # idempotent
		self.assertEqual(
			frappe.db.count("Decision Policy Version", {"version_key": J.version_key(J.REFUSAL)}), 1
		)
		sink = make_frappe_telemetry_sink()
		s = J.judge_metric(
			J.ANSWER_CORRECTNESS, FakeDecisionBackend(), telemetry_sink=sink, actual="x", expected="x"
		)
		self.assertEqual(s.status, "ok")
		row = frappe.db.get_value(
			"Decision Call",
			{"policy": f"eval.{J.ANSWER_CORRECTNESS}"},
			["policy_version", "policy_fingerprint", "surface"],
			as_dict=True,
		)
		self.assertIsNotNone(row)
		self.assertEqual(row.policy_version, J.version_key(J.ANSWER_CORRECTNESS))
		self.assertEqual(row.policy_fingerprint, s.policy_fingerprint)
		self.assertEqual(row.surface, J.SURFACE)
