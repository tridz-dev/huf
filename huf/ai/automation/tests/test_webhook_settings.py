"""Automation Trigger webhook settings (allowed_methods, auth_mode, response_mode) change behaviour."""

import hashlib
import hmac
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.automation import webhook

KEY, SECRET = "the-key", "the-secret"


class TestWebhookSettings(unittest.TestCase):
	def _call(self, method="POST", headers=None, body=b"{}", **fields):
		trigger = MagicMock()
		trigger.name = "T1"
		trigger.automation = "A1"
		trigger.allowed_methods = fields.get("allowed_methods", "")
		trigger.auth_mode = fields.get("auth_mode", "")
		trigger.response_mode = fields.get("response_mode", "")
		trigger.signature_header = fields.get("signature_header", "")
		trigger.get_password.side_effect = lambda f: {"webhook_key": KEY, "secret": SECRET}[f]
		request = MagicMock()
		request.method = method
		request.args = {"slug": "s"}
		request.get_data.return_value = body
		request.headers = headers or {}
		frappe.local.response = frappe._dict()
		runner = MagicMock(return_value={"success": True, "agent_run_id": "R1"})
		with (
			patch.object(webhook.frappe, "request", request),
			patch("huf.ai.automation.runtime_flag.automation_runtime_is_new", return_value=True),
			patch.object(webhook.frappe.db, "get_value", return_value="T1"),
			patch.object(webhook.frappe, "get_doc", return_value=trigger),
			patch.object(webhook.frappe, "get_request_header", side_effect=lambda h: (headers or {}).get(h)),
			patch("huf.ai.automation.runner.run_automation", runner),
		):
			out = webhook.handle_automation_webhook()
		return out, frappe.local.response.get("http_status_code"), runner

	def test_allowed_methods_rejects_other_method_and_does_not_run(self):
		out, status, runner = self._call(method="GET", headers={"X-Webhook-Key": KEY}, allowed_methods="POST")
		self.assertEqual(status, 405)
		self.assertFalse(out["success"])
		runner.assert_not_called()

	def test_allowed_methods_accepts_configured_put(self):
		out, status, runner = self._call(method="PUT", headers={"X-Webhook-Key": KEY}, allowed_methods="PUT")
		self.assertTrue(out["success"])
		runner.assert_called_once()

	def test_allowed_methods_blank_keeps_get_and_post_only(self):
		for method, ok in (("GET", True), ("POST", True), ("DELETE", False)):
			out, status, _ = self._call(method=method, headers={"X-Webhook-Key": KEY})
			self.assertEqual(out["success"], ok, method)

	def test_allowed_methods_any_accepts_delete(self):
		out, _, _ = self._call(method="DELETE", headers={"X-Webhook-Key": KEY}, allowed_methods="ANY")
		self.assertTrue(out["success"])

	def test_auth_none_needs_no_key(self):
		out, status, runner = self._call(auth_mode="None")
		self.assertTrue(out["success"])
		runner.assert_called_once()

	def test_default_and_webhook_key_still_require_the_key(self):
		for mode in ("", "Webhook Key"):
			_, status, runner = self._call(auth_mode=mode, headers={"X-Webhook-Key": "bad"})
			self.assertEqual(status, 401, mode)
			runner.assert_not_called()

	def test_signature_mode_checks_hmac_of_body_and_not_the_key(self):
		body = b'{"a":1}'
		good = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
		out, _, _ = self._call(auth_mode="Signature", signature_header="X-Hub-Sig", headers={"X-Hub-Sig": good}, body=body)
		self.assertTrue(out["success"])
		_, status, _ = self._call(auth_mode="Signature", signature_header="X-Hub-Sig", headers={"X-Hub-Sig": "sha256=00"}, body=body)
		self.assertEqual(status, 401)
		_, status, _ = self._call(auth_mode="Signature", signature_header="X-Hub-Sig", headers={"X-Webhook-Key": KEY}, body=body)
		self.assertEqual(status, 401)

	def test_async_response_mode_answers_202(self):
		_, status, _ = self._call(headers={"X-Webhook-Key": KEY}, response_mode="Async")
		self.assertEqual(status, 202)
		_, status, _ = self._call(headers={"X-Webhook-Key": KEY}, response_mode="Sync")
		self.assertNotEqual(status, 202)
