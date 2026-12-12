"""Real-bench tests: db_state permissions/impersonation and run-level metrics.
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_assertions_bench
"""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.evals import assertions as A
from huf.ai.evals import metrics as M
from huf.testing.factories import make_agent

LOW = "evals_dbstate_low@example.com"
OTHER = "evals_dbstate_other@example.com"


def _user(email, roles=()):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "T", "send_welcome_email": 0}
		).insert()
	u = frappe.get_doc("User", email)
	u.roles = []
	for r in roles:
		u.append("has_role", {"role": r})
	u.save()


class TestDbState(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		_user(LOW)
		_user(OTHER)
		self.note = frappe.get_doc(
			{"doctype": "Note", "title": "evals-db-" + frappe.generate_hash(length=6), "public": 0}
		).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def spec(self, **kw):
		return {"kind": "db_state", "doctype": "Note", "filters": {"name": self.note.name}, **kw}

	def test_count_and_fields(self):
		self.assertTrue(
			A.evaluate(self.spec(expect_count=1, expect_fields={"title": self.note.title}), {}).passed
		)
		self.assertFalse(A.evaluate(self.spec(expect_count=0), {}).passed)
		self.assertFalse(A.evaluate(self.spec(expect_fields={"title": "other"}), {}).passed)

	def test_unknown_field_and_doctype_fail_closed(self):
		self.assertFalse(A.evaluate(self.spec(expect_fields={"nope": 1}), {}).passed)
		self.assertFalse(
			A.evaluate({"kind": "db_state", "doctype": "No Such DT", "expect_min_count": 0}, {}).passed
		)

	def test_runs_with_user_permissions_not_get_all(self):
		frappe.set_user(LOW)
		r = A.evaluate(self.spec(expect_count=1), {})
		self.assertFalse(r.passed)  # private Note of Administrator is invisible to a low-privilege user

	def test_doctype_whitelist(self):
		old = frappe.conf.get("huf_eval_db_state_doctypes")
		frappe.conf.huf_eval_db_state_doctypes = ["ToDo"]
		try:
			r = A.evaluate(self.spec(expect_count=1), {})
		finally:
			frappe.conf.huf_eval_db_state_doctypes = old
		self.assertFalse(r.passed)
		self.assertIn("not enabled", r.message)

	def test_as_user_denied_for_low_user_and_restores(self):
		frappe.set_user(LOW)
		r = A.evaluate(self.spec(expect_min_count=0, as_user=OTHER), {"as_user_allowlist": [OTHER]})
		self.assertFalse(r.passed)
		self.assertEqual(frappe.session.user, LOW)

	def test_as_user_system_manager_audited_and_restored(self):
		before = frappe.db.count("Comment", {"reference_doctype": "User", "reference_name": OTHER})
		r = A.evaluate(self.spec(expect_count=0, as_user=OTHER), {})
		self.assertFalse(
			r.passed
		)  # OTHER has no read permission on Note: the query runs as OTHER and is denied
		self.assertIn("permission denied", r.message)
		self.assertEqual(frappe.session.user, "Administrator")
		self.assertEqual(
			frappe.db.count("Comment", {"reference_doctype": "User", "reference_name": OTHER}), before + 1
		)

	def test_cannot_impersonate_administrator(self):
		r = A.evaluate(self.spec(expect_min_count=0, as_user="Administrator"), {})
		self.assertFalse(r.passed)

	def test_user_restored_when_query_raises(self):
		r = A.evaluate(
			{"kind": "db_state", "doctype": "Note", "expect_fields": {"nope": 1}, "as_user": OTHER}, {}
		)
		self.assertFalse(r.passed)
		self.assertEqual(frappe.session.user, "Administrator")


class TestRunMetricsBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.agent = make_agent()
		self.ds = frappe.get_doc(
			{"doctype": "Evaluation Dataset", "dataset_name": "t04pr4-" + frappe.generate_hash(length=6)}
		).insert()
		self.cases = [
			frappe.get_doc(
				{
					"doctype": "Evaluation Case",
					"dataset": self.ds.name,
					"case_id": f"c{i}",
					"input_prompt": "p",
					"tags": "t",
				}
			).insert()
			for i in range(2)
		]

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _run(self, statuses, baseline=None):
		run = frappe.get_doc(
			{
				"doctype": "Evaluation Run",
				"dataset": self.ds.name,
				"agent": self.agent.name,
				"status": "Completed",
				"triggered_by": "Administrator",
				"baseline_run": baseline,
			}
		).insert()
		for case, status in zip(self.cases, statuses, strict=False):
			frappe.get_doc(
				{
					"doctype": "Evaluation Result",
					"evaluation_run": run.name,
					"case": case.name,
					"status": status,
					"latency_ms": 10,
					"metrics_json": frappe.as_json(
						{"assertions": [{"kind": "tool_called", "passed": status == "Pass"}]}
					),
				}
			).insert()
		return run.name

	def test_run_metrics_with_baseline_regression_and_feedback(self):
		base = self._run(["Pass", "Pass"])
		cur = self._run(["Pass", "Fail"], baseline=base)
		frappe.get_doc(
			{"doctype": "Agent Run Feedback", "feedback": "Thumbs Up", "agent": self.agent.name}
		).insert()
		out = M.run_metrics(cur)
		self.assertEqual(out["pass_rate"], 50.0)
		self.assertEqual(out["tool_selection_accuracy"], 50.0)
		self.assertEqual(out["pass_rate_by_tag"], {"t": 50.0})
		self.assertTrue(out["regression"]["regressed"])
		self.assertEqual(out["regression"]["newly_failing"], ["c1"])
		self.assertEqual(out["regression"]["baseline_run"], base)
		self.assertIn("feedback_rate", out["feedback"])

	def test_run_metrics_permission_denied(self):
		name = self._run(["Pass", "Pass"])
		_user(LOW)
		frappe.set_user(LOW)
		with self.assertRaises(frappe.PermissionError):
			M.run_metrics(name)
