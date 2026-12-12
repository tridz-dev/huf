"""Webhook Sync mode waits (bounded) for the queued agent run; None mode names the guest requirement."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.automation import webhook

QUEUED = {"success": True, "queued": True, "status": "Queued", "response": None, "agent_run_id": "R1"}


class TestWebhookSyncWait(unittest.TestCase):
	def _call(self, run_rows, timeout=5, auth_mode="", guest_agent=None, user="Administrator", result=None):
		"""run_rows: successive Agent Run rows the poll sees. guest_agent: (automation row, agent allow_guest)."""
		trigger = MagicMock()
		trigger.name, trigger.automation = "T1", "A1"
		trigger.allowed_methods, trigger.auth_mode, trigger.response_mode = "", auth_mode, "Sync"
		trigger.signature_header = ""
		trigger.sync_timeout_seconds = timeout
		trigger.get_password.return_value = "k"
		request = MagicMock()
		request.method, request.args = "POST", {"slug": "s"}
		request.get_data.return_value = b"{}"
		request.headers = {}
		frappe.local.response = frappe._dict()
		rows = list(run_rows)

		def get_value(dt, *a, **k):
			if dt == "Agent Run":
				return rows.pop(0) if len(rows) > 1 else rows[0]
			if dt == "Automation":
				return None if a[-1] == "run_as_user" or not guest_agent else guest_agent[0]
			if dt == "Agent":
				return guest_agent[1] if guest_agent else None
			return "T1"

		session = frappe._dict(user=user)
		with (
			patch.object(webhook.frappe, "request", request),
			patch.object(webhook.frappe.local, "session", session),
			patch("huf.ai.automation.runtime_flag.automation_runtime_is_new", return_value=True),
			patch.object(webhook.frappe.db, "get_value", side_effect=get_value),
			patch.object(webhook.frappe.db, "commit") as commit,
			patch.object(webhook.frappe.db, "rollback") as rollback,
			patch.object(webhook.frappe, "log_error"),
			patch.object(webhook.frappe, "get_doc", return_value=trigger),
			patch.object(webhook.frappe, "get_request_header", return_value="k"),
			patch.object(webhook.time, "sleep"),
			patch("huf.ai.automation.runner.run_automation", return_value=result or dict(QUEUED)),
		):
			self.commit, self.rollback = commit, rollback
			return webhook.handle_automation_webhook()

	def test_polls_with_rollback_and_commits_once(self):
		rows = [{"status": "Queued"}, {"status": "Started"}, {"status": "Success", "response": "x", "error_message": None}]
		self._call(rows)
		self.assertEqual(self.commit.call_count, 1)
		self.assertEqual(self.rollback.call_count, 3)

	def test_sync_timeout_docs_state_real_cap(self):
		import inspect
		self.assertNotIn("max 600", inspect.getdoc(webhook._sync_timeout))
		self.assertIn("110", inspect.getdoc(webhook._sync_timeout))

	def test_waits_for_run_and_returns_its_response(self):
		rows = [{"status": "Queued"}, {"status": "Started"}, {"status": "Success", "response": "hello", "error_message": None}]
		out = self._call(rows)
		self.assertTrue(out["success"])
		self.assertEqual(out["result"]["response"], "hello")
		self.assertFalse(out["result"]["queued"])
		self.assertNotEqual(frappe.local.response.get("http_status_code"), 500)

	def test_failed_run_answers_500(self):
		out = self._call([{"status": "Started"}, {"status": "Failed", "response": None, "error_message": "boom"}])
		self.assertFalse(out["success"])
		self.assertEqual(frappe.local.response["http_status_code"], 500)
		self.assertNotIn("boom", str(out))

	def test_timeout_answers_202_with_run_id(self):
		with patch.object(webhook.time, "monotonic", side_effect=[0, 0, 100, 100, 100]):
			out = self._call([{"status": "Started"}], timeout=5)
		self.assertEqual(frappe.local.response["http_status_code"], 202)
		self.assertTrue(out["timed_out"])
		self.assertEqual(out["agent_run_id"], "R1")

	def test_timeout_is_configurable_and_bounded(self):
		t = MagicMock()
		for value, expected in ((30, 30), (0, 60), (None, 60), (99999, 110), ("45", 45)):
			t.get.return_value = value
			self.assertEqual(webhook._sync_timeout(t), expected, value)

	def test_timeout_respects_site_http_timeout(self):
		t = MagicMock()
		t.get.return_value = 100
		with patch.dict(webhook.frappe.conf, {"http_timeout": 60}):
			self.assertEqual(webhook._sync_timeout(t), 50)

	def test_excess_concurrent_waiters_get_immediate_202(self):
		cache = MagicMock()
		cache.incrby.return_value = webhook.SYNC_MAX_CONCURRENT + 1
		with patch.object(webhook.frappe, "cache", cache):
			out = self._call([{"status": "Started"}])
		self.assertEqual(frappe.local.response["http_status_code"], 202)
		self.assertTrue(out["busy"])
		self.assertEqual(out["agent_run_id"], "R1")
		cache.decrby.assert_called_once()

	def test_slot_released_after_wait(self):
		cache = MagicMock()
		cache.incrby.return_value = 1
		with patch.object(webhook.frappe, "cache", cache):
			out = self._call([{"status": "Success", "response": "x"}])
		self.assertTrue(out["success"])
		cache.decrby.assert_called_once()

	def test_none_mode_on_non_guest_agent_gets_a_clear_403(self):
		out = self._call([{"status": "Success"}], auth_mode="None", user="Guest",
			guest_agent=({"target_type": "Agent", "agent": "AG"}, 0))
		self.assertEqual(frappe.local.response["http_status_code"], 403)
		self.assertIn("Allow Guest", out["error"])

	def test_none_mode_on_guest_enabled_agent_runs(self):
		out = self._call([{"status": "Success", "response": "ok"}], auth_mode="None", user="Guest",
			guest_agent=({"target_type": "Agent", "agent": "AG"}, 1))
		self.assertTrue(out["success"])
