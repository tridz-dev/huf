# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

from frappe.tests import IntegrationTestCase

from huf.ai.graph.error_copy import describe_gateway_error
from huf.ai.providers.errors import ProviderError


class TestHufInferenceErrors(IntegrationTestCase):
	def test_insufficient_balance_has_recharge_hint(self):
		err = ProviderError.from_gateway_code("insufficient_balance", 402)
		self.assertEqual(err.kind, "quota_exceeded")
		self.assertIn("Recharge", str(err))
		self.assertEqual(describe_gateway_error("insufficient_balance"), str(err))

	def test_forbidden_codes(self):
		for code in ("spend_cap_reached", "key_revoked", "account_suspended"):
			err = ProviderError.from_gateway_code(code, 403)
			self.assertEqual(err.kind, "auth")
			self.assertEqual(str(err), describe_gateway_error(code))
			self.assertNotIn("API key", str(err))

	def test_model_unavailable(self):
		err = ProviderError.from_gateway_code("model_unavailable", 404)
		self.assertEqual(err.kind, "model_not_found")
		self.assertIn("not available", str(err))

	def test_unknown_code_falls_back(self):
		err = ProviderError.from_gateway_code("weird", 500)
		self.assertEqual(err.kind, "unknown")
		self.assertIsNone(describe_gateway_error("weird"))


class TestHufInferenceSanitizedChatError(IntegrationTestCase):
	def test_402_from_gateway_shows_recharge_copy_not_provider_billing(self):
		from huf.ai.providers.unavailable import _sanitize_provider_error_message

		raw = "API error for model 'x': litellm.APIError: APIError: OpenAIException - Insufficient balance. Recharge to continue."
		for provider, status in (("HUF Inference", 402), (None, None)):
			msg = _sanitize_provider_error_message(raw, "anthropic/claude-haiku-4-5", provider, status)
			self.assertEqual(msg, describe_gateway_error("insufficient_balance"))
			self.assertNotIn("check billing at the provider", msg)

	def test_other_provider_402_keeps_provider_billing_copy(self):
		from huf.ai.providers.unavailable import _sanitize_provider_error_message

		msg = _sanitize_provider_error_message("payment required", "gpt-4o", "OpenAI", 402)
		self.assertIn("check billing at the provider", msg)
