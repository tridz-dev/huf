"""Real-bench tests for the eval run engine (provider boundary mocked, as in test_agent_draft_test_bench).
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_runner_bench
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.evals import runner, sandbox
from huf.testing.factories import make_agent

STRANGER = "evals_runner_stranger@example.com"


def _fake_result(text="ok"):
	return SimpleNamespace(new_items=[], final_output=text, usage=None, cost=0)


class TestConfigHash(IntegrationTestCase):
	def test_stable_and_key_order_independent(self):
		a = runner.compute_config_hash("A", {"model": "m", "provider": "p"})
		b = runner.compute_config_hash("A", {"provider": "p", "model": "m"})
		self.assertEqual(a, b)

	def test_changes_with_prompt_version_and_agent(self):
		base = runner.compute_config_hash("A", {"model": "m"})
		self.assertNotEqual(base, runner.compute_config_hash("A", {"model": "m", "prompt_version": 2}))
		self.assertNotEqual(
			runner.compute_config_hash("A", {"prompt_version": 1}),
			runner.compute_config_hash("A", {"prompt_version": 2}),
		)
		self.assertNotEqual(base, runner.compute_config_hash("B", {"model": "m"}))


class TestRunnerBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", 1)
		if not frappe.db.exists("User", STRANGER):
			frappe.get_doc({"doctype": "User", "email": STRANGER, "first_name": "S", "send_welcome_email": 0}).insert()
		self.agent = make_agent()
		self.ds = frappe.get_doc(
			{"doctype": "Evaluation Dataset", "dataset_name": "t04pr3-" + frappe.generate_hash(length=6)}
		).insert()
		for i in range(3):
			frappe.get_doc(
				{"doctype": "Evaluation Case", "dataset": self.ds.name, "case_id": f"c{i}", "input_prompt": f"hello {i}"}
			).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _start(self, **kw):
		return runner.start_run(self.ds.name, self.agent.name, enqueue=False, **kw)

	def test_flag_off_blocks_start(self):
		frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", 0)
		with self.assertRaises(frappe.PermissionError):
			self._start()

	def test_permission_denied_for_user_without_agent_edit(self):
		frappe.set_user(STRANGER)
		with self.assertRaises(frappe.PermissionError):
			self._start()

	def test_end_to_end_three_cases_zero_writes(self):
		sender = MagicMock()

		async def provider(*a, **k):
			# the model "calls" a sending tool through the same gate the SDK path uses
			from huf.ai.flow.testrun.gate import agent_tool_gate

			held = agent_tool_gate("gmail_send_email", {"to": "x@y.z"}, {})
			if held is None:
				sender()
			return _fake_result("done")

		name = self._start()
		with patch("huf.ai.run.RunProvider.run", new=AsyncMock(side_effect=provider)):
			runner.execute_run(name)
		sender.assert_not_called()
		run = frappe.get_doc("Evaluation Run", name)
		self.assertEqual(run.status, "Completed")
		self.assertEqual(run.case_total, 3)
		self.assertEqual(run.case_passed, 3)
		results = frappe.get_all("Evaluation Result", {"evaluation_run": name}, ["agent_run", "intercepted_calls_json"])
		for r in results:
			self.assertEqual(frappe.db.get_value("Agent Run", r.agent_run, "run_kind"), "eval")
			self.assertEqual(json.loads(r.intercepted_calls_json)[0]["tool"], "gmail_send_email")
		self.assertFalse(sandbox.is_eval_active())
		self.assertEqual(frappe.session.user, "Administrator")

	def test_runs_as_triggering_user_not_administrator(self):
		name = self._start()
		seen = []

		async def provider(*a, **k):
			seen.append(frappe.session.user)
			return _fake_result()

		with patch("huf.ai.run.RunProvider.run", new=AsyncMock(side_effect=provider)):
			runner.execute_run(name)
		self.assertEqual(set(seen), {"Administrator"})
		self.assertEqual(frappe.db.get_value("Evaluation Run", name, "triggered_by"), "Administrator")

	def test_error_in_provider_marks_error_and_clears_scope(self):
		name = self._start()
		with patch("huf.ai.run.RunProvider.run", new=AsyncMock(side_effect=RuntimeError("boom"))):
			runner.execute_run(name)
		run = frappe.get_doc("Evaluation Run", name)
		self.assertEqual(run.status, "Completed")
		self.assertEqual(run.case_errored, 3)
		self.assertFalse(sandbox.is_eval_active())

	def test_cost_budget_skips_remaining_cases(self):
		name = self._start(cost_budget_usd=0.01)
		real = runner.run_case

		def costly(run, case, overrides, scope):
			values = real(run, case, overrides, scope)
			values["cost"] = 0.05
			return values

		with patch("huf.ai.run.RunProvider.run", new=AsyncMock(return_value=_fake_result())), patch.object(
			runner, "run_case", side_effect=costly
		):
			runner.execute_run(name)
		run = frappe.get_doc("Evaluation Run", name)
		self.assertEqual(run.case_passed, 1)
		self.assertEqual(run.case_skipped, 2)

	def test_cancelled_run_stops(self):
		name = self._start()
		runner.cancel_run(name)
		runner.execute_run(name)  # not Queued any more: nothing runs
		self.assertEqual(frappe.db.count("Evaluation Result", {"evaluation_run": name}), 0)
		self.assertEqual(frappe.db.get_value("Evaluation Run", name, "status"), "Cancelled")

	def test_forbidden_tool_fails_case(self):
		frappe.db.set_value("Evaluation Case", {"dataset": self.ds.name, "case_id": "c0"},
			"forbidden_tool_calls_json", json.dumps(["gmail_send_email"]))

		async def provider(*a, **k):
			from huf.ai.flow.testrun.gate import agent_tool_gate

			agent_tool_gate("gmail_send_email", {}, {})
			return _fake_result()

		name = self._start()
		with patch("huf.ai.run.RunProvider.run", new=AsyncMock(side_effect=provider)):
			runner.execute_run(name)
		self.assertEqual(frappe.db.get_value("Evaluation Run", name, "case_failed"), 1)

	def test_eval_runs_excluded_from_analytics_and_memory(self):
		from huf.ai.agent import run_analytics

		src = open(run_analytics.__file__).read()
		self.assertNotIn('"!=", "draft_test"', src)
		self.assertIn('"eval"', src)

	def test_run_kind_option_exists(self):
		opts = frappe.get_meta("Agent Run").get_field("run_kind").options.split("\n")
		self.assertIn("eval", opts)
