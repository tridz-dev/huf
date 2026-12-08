"""Webhook trigger settings (allowed_methods, auth_mode, response_mode) must change behaviour."""

import base64
import hashlib
import hmac
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.automation import webhook

BODY = b'{"order": "ORD-1"}'


class FakeTrigger:
	name = "T1"
	automation = "A1"

	def __init__(self, **fields):
		self._fields = fields

	def get(self, key, default=None):
		return self._fields.get(key, default)

	def get_password(self, _field):
		return self._fields.get("webhook_key", "")


class TestWebhookSettings(unittest.TestCase):
	def _call(self, method="POST", headers=None, body=BODY, run_result=None, **fields):
		fields.setdefault("webhook_key", "s3cret")
		trigger = FakeTrigger(**fields)
		headers = headers or {}
		request = MagicMock()
		request.args = {"slug": "s"}
		request.method = method
		request.get_data.return_value = body
		request.headers = headers
		frappe.local.response = frappe._dict()
		run = MagicMock(return_value=run_result or {"success": True, "agent_run_id": "R1"})
		with (
			patch.object(webhook.frappe, "request", request),
			patch("huf.ai.automation.runtime_flag.automation_runtime_is_new", return_value=True),
			patch.object(webhook.frappe.db, "get_value", return_value="T1"),
			patch.object(webhook.frappe, "get_doc", return_value=trigger),
			patch.object(
				webhook.frappe,
				"get_request_header",
				side_effect=lambda name, default=None: {k.lower(): v for k, v in headers.items()}.get(
					name.lower(), default
				),
			),
			patch("huf.ai.automation.runner.run_automation", run),
		):
			out = webhook.handle_automation_webhook()
		return out, frappe.local.response.get("http_status_code"), run

	# allowed_methods
	def test_post_only_rejects_get(self):
		out, status, run = self._call(method="GET", allowed_methods="POST", headers={"X-Webhook-Key": "s3cret"})
		self.assertEqual(status, 405)
		run.assert_not_called()

	def test_put_allowed_when_configured(self):
		out, status, _run = self._call(method="PUT", allowed_methods="PUT", headers={"X-Webhook-Key": "s3cret"})
		self.assertTrue(out["success"])

	def test_any_allows_delete(self):
		out, _status, _run = self._call(method="DELETE", allowed_methods="ANY", headers={"X-Webhook-Key": "s3cret"})
		self.assertTrue(out["success"])

	def test_blank_methods_keep_get_and_post(self):
		self.assertTrue(self._call(method="GET", headers={"X-Webhook-Key": "s3cret"})[0]["success"])
		self.assertEqual(self._call(method="PUT", headers={"X-Webhook-Key": "s3cret"})[1], 405)

	# auth_mode
	def test_none_needs_no_credentials(self):
		out, _status, run = self._call(auth_mode="None")
		self.assertTrue(out["success"])
		run.assert_called_once()

	def test_bearer_token(self):
		ok = self._call(auth_mode="Bearer Token", headers={"Authorization": "Bearer s3cret"})
		bad = self._call(auth_mode="Bearer Token", headers={"X-Webhook-Key": "s3cret"})
		self.assertTrue(ok[0]["success"])
		self.assertEqual(bad[1], 401)

	def test_bearer_token_in_x_webhook_authorization(self):
		# Frappe answers 401 to an unrecognised Authorization header before the handler runs.
		ok = self._call(auth_mode="Bearer Token", headers={"X-Webhook-Authorization": "Bearer s3cret"})
		self.assertTrue(ok[0]["success"])

	def test_basic_auth_in_x_webhook_authorization(self):
		good = "Basic " + base64.b64encode(b"hook:s3cret").decode()
		self.assertTrue(self._call(auth_mode="Basic Auth", headers={"X-Webhook-Authorization": good})[0]["success"])

	def test_basic_auth(self):
		good = "Basic " + base64.b64encode(b"hook:s3cret").decode()
		wrong = "Basic " + base64.b64encode(b"hook:nope").decode()
		self.assertTrue(self._call(auth_mode="Basic Auth", headers={"Authorization": good})[0]["success"])
		self.assertEqual(self._call(auth_mode="Basic Auth", headers={"Authorization": wrong})[1], 401)

	def test_signature(self):
		sig = hmac.new(b"s3cret", BODY, hashlib.sha256).hexdigest()
		ok = self._call(auth_mode="Signature", signature_header="X-Hub-Sig", headers={"X-Hub-Sig": "sha256=" + sig})
		bad = self._call(auth_mode="Signature", signature_header="X-Hub-Sig", headers={"X-Hub-Sig": "sha256=00"})
		self.assertTrue(ok[0]["success"])
		self.assertEqual(bad[1], 401)

	def test_key_mode_fails_closed_without_secret(self):
		_out, status, run = self._call(auth_mode="Bearer Token", webhook_key="", headers={"Authorization": "Bearer "})
		self.assertEqual(status, 401)
		run.assert_not_called()

	# response_mode
	def test_sync_runs_in_request(self):
		_out, _status, run = self._call(response_mode="Sync", headers={"X-Webhook-Key": "s3cret"})
		self.assertTrue(run.call_args.kwargs["now"])

	def test_async_keeps_queue_first(self):
		_out, _status, run = self._call(response_mode="Async", headers={"X-Webhook-Key": "s3cret"})
		self.assertFalse(run.call_args.kwargs["now"])
