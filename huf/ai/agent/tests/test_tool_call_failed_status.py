"""F-S2: a tool that raises is recorded as Failed on Agent Tool Call, not Completed.

Pure mock tests (no site needed).
Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_tool_call_failed_status
"""
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.agent import integration
from huf.ai.providers import litellm as lp


class TestToolResultFailed(unittest.TestCase):
	def test_synthesised_error_string_is_failed(self):
		self.assertTrue(lp._tool_result_failed("Error executing tool boom: kaput"))

	def test_plain_result_is_not_failed(self):
		self.assertFalse(lp._tool_result_failed({"output": "fine"}))
		self.assertFalse(lp._tool_result_failed("all good"))


class TestProcessToolCallOutputStatus(unittest.TestCase):
	def _finish(self, result, error=None):
		doc = MagicMock()
		doc.name = "TC1"
		captured = {}
		doc.update.side_effect = lambda data: captured.update(data)
		with patch.object(integration, "touch_run_alive"), \
			patch.object(integration.frappe, "get_all", return_value=["TC1"]), \
			patch.object(integration.frappe, "get_doc", return_value=doc), \
			patch.object(integration.frappe, "has_permission", return_value=True):
			integration.process_tool_call("RUN1", "CONV1", result=result, error=error, is_output=True, tool_call_id="call_1")
		return captured

	def test_raising_tool_is_marked_failed_with_message(self):
		data = self._finish("Error executing tool boom: kaput")
		self.assertEqual(data["status"], "Failed")
		self.assertIn("kaput", data["error_message"])

	def test_error_payload_is_marked_failed(self):
		data = self._finish({"ok": False, "error": {"code": "E", "message": "denied"}})
		self.assertEqual(data["status"], "Failed")
		self.assertEqual(data["error_message"], "denied")

	def test_success_is_completed(self):
		data = self._finish({"rows": 3})
		self.assertEqual(data["status"], "Completed")
		self.assertNotIn("error_message", data)
