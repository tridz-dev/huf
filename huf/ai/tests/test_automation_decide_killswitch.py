# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Pure-mock tests: a Decision automation does nothing when the kill switch is off."""

from unittest import TestCase
from unittest.mock import MagicMock, patch

from huf.ai.automation import decision_runner


class TestDecisionRunnerKillSwitch(TestCase):
	def _automation(self, on_failure):
		automation = MagicMock()
		automation.name = "AUTO-1"
		automation.decision_on_failure = on_failure
		automation.decision_fallback_value = "Medium"
		return automation

	def _run(self, on_failure):
		ctx = {"reference_doctype": "ToDo", "reference_name": "T-1"}
		with (
			patch("huf.ai.decision.service.is_runtime_enabled", return_value=False),
			patch("huf.ai.decision.service.run_policy") as run_policy,
			patch.object(decision_runner, "_write_decision_output_field") as write,
			patch.object(decision_runner.frappe, "get_doc") as get_doc,
			patch.object(decision_runner.frappe, "log_error") as log_error,
			patch("huf.ai.automation.runner._update_automation_bookkeeping") as book,
			patch("huf.ai.automation.runner._update_trigger_bookkeeping") as tbook,
		):
			result = decision_runner._execute_decision(self._automation(on_failure), "TRG", ctx, commit=False)
		for m in (run_policy, write, get_doc, log_error, book, tbook):
			m.assert_not_called()
		return result

	def test_set_fallback_value_does_not_write(self):
		result = self._run("Set Fallback Value")
		self.assertEqual(result, {"success": True, "status": "disabled", "decision_call": None, "wrote": False})

	def test_mark_error_records_no_error(self):
		result = self._run("Mark Error")
		self.assertTrue(result["success"])
		self.assertFalse(result["wrote"])
