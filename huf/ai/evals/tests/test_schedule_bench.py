"""Real-bench tests for scheduled and CI evaluation triggers (T04-PR8).

Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_schedule_bench
The job queue is stubbed (no worker is needed); runs are created Queued and their status is set by hand.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.evals import api, scheduler
from huf.testing.factories import make_agent

STRANGER = "evals_sched_stranger@example.com"
OWNER = "evals_sched_owner@example.com"


def _ensure_user(email, roles=()):
	if not frappe.db.exists("User", email):
		doc = frappe.get_doc({"doctype": "User", "email": email, "first_name": "S", "send_welcome_email": 0})
		for role in roles:
			doc.append("roles", {"role": role})
		doc.insert(ignore_permissions=True)
	return email


class ScheduleBase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", 1)
		_ensure_user(STRANGER)
		_ensure_user(OWNER, roles=["Huf Manager"])
		frappe.db.set_value("User", OWNER, "enabled", 1)  # earlier runs may have committed a disabled user
		self.agent = make_agent()
		self.ds = frappe.get_doc(
			{"doctype": "Evaluation Dataset", "dataset_name": "t04pr8-" + frappe.generate_hash(length=6)}
		).insert()
		frappe.get_doc(
			{"doctype": "Evaluation Case", "dataset": self.ds.name, "case_id": "c1", "input_prompt": "hi"}
		).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _schedule(self, **overrides):
		values = {
			"doctype": "Evaluation Schedule",
			"enabled": 1,
			"dataset": self.ds.name,
			"agent": self.agent.name,
			"cron_expression": "0 6 * * *",
			"cost_budget_usd": 1,
			"run_as": OWNER,
		}
		values.update(overrides)
		return frappe.get_doc(values)


class TestScheduleValidation(ScheduleBase):
	def test_valid_schedule_gets_next_run(self):
		doc = self._schedule().insert()
		self.assertIsNotNone(doc.next_run)
		self.assertGreater(doc.next_run, frappe.utils.now_datetime())

	def test_disabled_schedule_has_no_next_run(self):
		doc = self._schedule(enabled=0).insert()
		self.assertIsNone(doc.next_run)

	def test_invalid_cron_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self._schedule(cron_expression="nonsense").insert()

	def test_budget_is_mandatory_and_capped(self):
		for bad in (0, -1, 51):
			with self.subTest(budget=bad), self.assertRaises(frappe.ValidationError):
				self._schedule(cost_budget_usd=bad).insert()

	def test_run_as_administrator_and_guest_rejected(self):
		for user in ("Administrator", "Guest"):
			with self.subTest(user=user), self.assertRaises(frappe.ValidationError):
				self._schedule(run_as=user).insert()

	def test_run_as_without_agent_edit_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self._schedule(run_as=STRANGER).insert()

	def test_run_as_disabled_user_rejected(self):
		frappe.db.set_value("User", OWNER, "enabled", 0)
		try:
			with self.assertRaises(frappe.ValidationError):
				self._schedule().insert()
		finally:
			frappe.db.set_value("User", OWNER, "enabled", 1)


class TestScheduledRuns(ScheduleBase):
	def setUp(self):
		super().setUp()
		self.enqueue = patch("frappe.enqueue").start()
		self.addCleanup(patch.stopall)

	def test_due_schedule_starts_run_as_run_as_user(self):
		doc = self._schedule().insert()
		frappe.db.set_value("Evaluation Schedule", doc.name, "next_run", frappe.utils.add_to_date(None, minutes=-5))
		with patch.object(scheduler, "evals_enabled", return_value=True):
			scheduler.run_due_schedules()
		row = frappe.db.get_value(
			"Evaluation Schedule", doc.name, ["active_run", "last_run", "next_run"], as_dict=True
		)
		self.assertTrue(row.active_run)
		self.assertIsNotNone(row.last_run)
		self.assertGreater(row.next_run, frappe.utils.now_datetime())
		run = frappe.get_doc("Evaluation Run", row.active_run)
		self.assertEqual(run.trigger, "scheduled")
		self.assertEqual(run.triggered_by, OWNER)
		self.assertEqual(run.status, "Queued")
		self.assertEqual(frappe.session.user, "Administrator")

	def test_flag_off_starts_nothing(self):
		doc = self._schedule().insert()
		frappe.db.set_value("Evaluation Schedule", doc.name, "next_run", frappe.utils.add_to_date(None, minutes=-5))
		frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", 0)
		scheduler.run_due_schedules()
		self.assertFalse(frappe.db.get_value("Evaluation Schedule", doc.name, "active_run"))

	def test_one_active_run_per_schedule(self):
		doc = self._schedule().insert()
		first = scheduler.start_scheduled_run(doc.name)
		self.assertTrue(first)
		second = scheduler.start_scheduled_run(doc.name)
		self.assertIsNone(second)
		self.assertEqual(frappe.db.count("Evaluation Run", {"dataset": self.ds.name}), 1)

	def test_permission_loss_is_recorded_not_raised(self):
		doc = self._schedule().insert()
		with patch("huf.ai.evals.runner.start_run", side_effect=frappe.PermissionError("no access")):
			self.assertIsNone(scheduler.start_scheduled_run(doc.name))
		row = frappe.db.get_value("Evaluation Schedule", doc.name, ["active_run", "last_summary"], as_dict=True)
		self.assertFalse(row.active_run)
		self.assertIn("Could not start run", row.last_summary)


class TestFinishAndNotify(ScheduleBase):
	def _finish(self, status, failed=0):
		doc = self._schedule(notify_on_regression=1).insert()
		with patch("frappe.enqueue"):
			run_name = scheduler.start_scheduled_run(doc.name)
		frappe.db.set_value(
			"Evaluation Run",
			run_name,
			{"status": status, "case_total": 1, "case_passed": 1 - failed, "case_failed": failed, "case_errored": 0},
		)
		with patch("frappe.sendmail") as sendmail:
			scheduler.finish_finished_runs()
		return doc.name, sendmail

	def test_passing_run_clears_active_and_does_not_notify(self):
		name, sendmail = self._finish("Completed")
		row = frappe.db.get_value("Evaluation Schedule", name, ["active_run", "last_regressed"], as_dict=True)
		self.assertFalse(row.active_run)
		self.assertEqual(row.last_regressed, 0)
		sendmail.assert_not_called()

	def test_failing_run_notifies_run_as(self):
		name, sendmail = self._finish("Completed", failed=1)
		self.assertEqual(frappe.db.get_value("Evaluation Schedule", name, "last_regressed"), 1)
		sendmail.assert_called_once()
		self.assertEqual(sendmail.call_args.kwargs["recipients"], [OWNER])

	def test_summarize_in_progress_has_no_verdict(self):
		doc = self._schedule().insert()
		with patch("frappe.enqueue"):
			run_name = scheduler.start_scheduled_run(doc.name)
		result = scheduler.summarize_run(run_name)
		self.assertIsNone(result["passed"])
		self.assertEqual(result["status"], "Queued")

	def test_summarize_failed_run_is_not_passed(self):
		doc = self._schedule().insert()
		with patch("frappe.enqueue"):
			run_name = scheduler.start_scheduled_run(doc.name)
		frappe.db.set_value("Evaluation Run", run_name, {"status": "Failed", "case_errored": 1})
		result = scheduler.summarize_run(run_name)
		self.assertIs(result["passed"], False)
		self.assertEqual(set(result), {"run", "status", "passed", "regressions", "regressed", "summary"})


class TestCiApi(ScheduleBase):
	def setUp(self):
		super().setUp()
		self.enqueue = patch("frappe.enqueue").start()
		self.addCleanup(patch.stopall)

	def _key(self, scopes=("evals:run",), mode="all", agents=(), user=OWNER):
		ctx = SimpleNamespace(
			user=user,
			credential_scopes=list(scopes),
			credential_agent_restriction={"mode": mode, "agents": list(agents)},
		)
		patch.object(api, "_api_key_context", return_value=ctx).start()
		return ctx

	def test_session_without_capability_is_denied(self):
		frappe.set_user(STRANGER)
		with patch.object(api, "_api_key_context", return_value=None), self.assertRaises(frappe.PermissionError):
			api.run_evaluation(self.ds.name, self.agent.name, cost_budget_usd=1)

	def test_guest_without_key_is_denied(self):
		frappe.set_user("Guest")
		with patch.object(api, "_api_key_context", return_value=None), self.assertRaises(frappe.PermissionError):
			api.run_evaluation(self.ds.name, self.agent.name, cost_budget_usd=1)

	def test_key_without_evals_run_scope_is_rejected(self):
		self._key(scopes=("agents:read",))
		with self.assertRaises(frappe.PermissionError):
			api.run_evaluation(self.ds.name, self.agent.name, cost_budget_usd=1)

	def test_key_restricted_to_other_agent_is_rejected(self):
		self._key(mode="selected", agents=["someone-else"])
		with self.assertRaises(frappe.PermissionError):
			api.run_evaluation(self.ds.name, self.agent.name, cost_budget_usd=1)

	def test_wait_and_missing_budget_are_rejected(self):
		self._key()
		with self.assertRaises(frappe.ValidationError):
			api.run_evaluation(self.ds.name, self.agent.name, cost_budget_usd=1, wait=1)
		with self.assertRaises(frappe.ValidationError):
			api.run_evaluation(self.ds.name, self.agent.name)

	def test_key_starts_ci_run_as_key_owner_and_polls_verdict(self):
		self._key()
		out = api.run_evaluation(self.ds.name, self.agent.name, cost_budget_usd=1)
		self.assertEqual(out["status"], "Queued")
		run = frappe.get_doc("Evaluation Run", out["run"])
		self.assertEqual(run.trigger, "ci")
		self.assertEqual(run.triggered_by, OWNER)
		status = api.get_evaluation_status(out["run"])
		self.assertIsNone(status["passed"])
		self.assertEqual(frappe.session.user, "Administrator")

	def test_status_for_restricted_key_hides_other_agents_runs(self):
		self._key()
		out = api.run_evaluation(self.ds.name, self.agent.name, cost_budget_usd=1)
		self._key(mode="selected", agents=["someone-else"])
		with self.assertRaises(frappe.PermissionError):
			api.get_evaluation_status(out["run"])
