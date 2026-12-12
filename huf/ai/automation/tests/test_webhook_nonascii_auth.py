"""Non-ASCII credential headers must fail authentication (401), never raise (500)."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.automation import webhook


def _trigger(mode):
	trigger = MagicMock()
	trigger.auth_mode = mode
	trigger.signature_header = ""
	trigger.get_password.return_value = "secret"
	return trigger


class TestWebhookNonAsciiAuth(unittest.TestCase):
	def test_non_ascii_webhook_key_is_rejected_not_raised(self):
		with patch.object(webhook.frappe, "get_request_header", return_value="kéy"):
			self.assertFalse(webhook.is_authenticated(_trigger("Webhook Key"), b""))

	def test_non_ascii_signature_is_rejected_not_raised(self):
		with patch.object(webhook.frappe, "get_request_header", return_value="éé"):
			self.assertFalse(webhook.is_authenticated(_trigger("Signature"), b"{}"))

	def test_correct_key_still_authenticates(self):
		with patch.object(webhook.frappe, "get_request_header", return_value="secret"):
			self.assertTrue(webhook.is_authenticated(_trigger("Webhook Key"), b""))

	def test_password_lookup_does_not_raise_when_unset(self):
		trigger = _trigger("Webhook Key")
		with patch.object(webhook.frappe, "get_request_header", return_value="x"):
			webhook.is_authenticated(trigger, b"")
		trigger.get_password.assert_called_with("webhook_key", raise_exception=False)
