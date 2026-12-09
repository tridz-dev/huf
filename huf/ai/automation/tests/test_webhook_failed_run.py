"""A webhook whose Automation run failed must not answer 200 success (the caller retries or alerts on it)."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.automation import webhook


class TestWebhookFailedRun(unittest.TestCase):
	def setUp(self):
		self._saved_response = getattr(frappe.local, "response", None)

	def tearDown(self):
		frappe.local.response = self._saved_response

	def _call(self, run_result):
		trigger = MagicMock()
		trigger.name = "T1"
		trigger.automation = "A1"
		trigger.get_password.return_value = "k"
		trigger.get.return_value = None
		request = MagicMock()
		request.args = {"slug": "s"}
		request.get_data.return_value = b"{}"
		request.headers = {}
		request.method = "POST"
		frappe.local.response = frappe._dict()
		with (
			patch.object(webhook.frappe, "request", request),
			patch("huf.ai.automation.runtime_flag.automation_runtime_is_new", return_value=True),
			patch.object(webhook.frappe.db, "get_value", return_value="T1"),
			patch.object(webhook.frappe, "get_doc", return_value=trigger),
			patch.object(webhook.frappe, "get_request_header", return_value="k"),
			patch("huf.ai.automation.runner.run_automation", return_value=run_result),
		):
			return webhook.handle_automation_webhook()

	def test_swallowed_failure_is_reported_as_failure(self):
		out = self._call(None)
		self.assertFalse(out["success"])
		self.assertEqual(frappe.local.response["http_status_code"], 500)

	def test_agent_level_failure_is_reported_as_failure(self):
		out = self._call({"success": False, "error": "x"})
		self.assertFalse(out["success"])

	def test_successful_run_still_succeeds(self):
		out = self._call({"success": True, "agent_run_id": "R1"})
		self.assertTrue(out["success"])
		self.assertEqual(out["result"]["agent_run_id"], "R1")
