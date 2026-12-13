"""GW-36: structured `components` support in the WhatsApp send_template tool action.

Only the UI/structured-parameter half of GW-36 is covered here (no real WABA
credential is available to verify send_template end-to-end -- see
HUF_INTEGRATIONS_GATEWAYS_TODO.md GW-36). These tests exercise the
components-handling logic directly, with the outbound Meta API call mocked.
"""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from huf.ai.tools import whatsapp as whatsapp_tool


class FakeResponse:
	def __init__(self, status_code: int, body: dict):
		self.status_code = status_code
		self._body = body
		self.text = json.dumps(body)

	def json(self):
		return self._body


class TestSendTemplateComponents(unittest.TestCase):
	def _kwargs(self, **overrides):
		kwargs = {
			"to": "15551234567",
			"template_name": "order_update",
			"language_code": "en_US",
			"phone_number_id": "phone-123",
			"access_token": "token-abc",
		}
		kwargs.update(overrides)
		return kwargs

	@patch("huf.ai.tools.whatsapp.requests.post")
	def test_components_list_is_passed_through_to_template_payload(self, mock_post):
		mock_post.return_value = FakeResponse(200, {"messages": [{"id": "wamid.1"}]})
		components = [{"type": "body", "parameters": [{"type": "text", "text": "Jane"}]}]

		result = json.loads(whatsapp_tool._send_template(self._kwargs(components=components)))

		self.assertTrue(result["success"])
		sent_payload = mock_post.call_args.kwargs["json"]
		self.assertEqual(sent_payload["template"]["components"], components)

	@patch("huf.ai.tools.whatsapp.requests.post")
	def test_components_as_json_string_is_parsed(self, mock_post):
		mock_post.return_value = FakeResponse(200, {"messages": [{"id": "wamid.2"}]})
		components = [{"type": "body", "parameters": [{"type": "text", "text": "Jane"}]}]

		result = json.loads(
			whatsapp_tool._send_template(self._kwargs(components=json.dumps(components)))
		)

		self.assertTrue(result["success"])
		sent_payload = mock_post.call_args.kwargs["json"]
		self.assertEqual(sent_payload["template"]["components"], components)

	def test_invalid_components_json_string_is_a_clean_error(self):
		result = json.loads(whatsapp_tool._send_template(self._kwargs(components="{not json")))
		self.assertFalse(result["success"])
		self.assertIn("components", result["error"])

	def test_non_list_components_is_a_clean_error(self):
		result = json.loads(whatsapp_tool._send_template(self._kwargs(components={"type": "body"})))
		self.assertFalse(result["success"])
		self.assertIn("components", result["error"])

	@patch("huf.ai.tools.whatsapp.requests.post")
	def test_no_components_omits_the_key_entirely(self, mock_post):
		"""Regression: template calls without parameters (the common case)
		must keep sending the exact payload shape as before this change."""
		mock_post.return_value = FakeResponse(200, {"messages": [{"id": "wamid.3"}]})
		whatsapp_tool._send_template(self._kwargs())
		sent_payload = mock_post.call_args.kwargs["json"]
		self.assertNotIn("components", sent_payload["template"])

	@patch("huf.ai.tools.whatsapp.requests.post")
	def test_send_template_preview_whitelisted_wrapper_delegates(self, mock_post):
		mock_post.return_value = FakeResponse(200, {"messages": [{"id": "wamid.4"}]})
		result = json.loads(
			whatsapp_tool.send_template_preview(
				to="15551234567",
				template_name="order_update",
				language_code="en_US",
				components=json.dumps([{"type": "body", "parameters": [{"type": "text", "text": "Jane"}]}]),
				phone_number_id="phone-123",
				access_token="token-abc",
			)
		)
		self.assertTrue(result["success"])


if __name__ == "__main__":
	unittest.main()
