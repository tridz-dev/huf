# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""A ``send.message`` text in direct mode (the gateway has no WhatsApp Account) goes out through the gateway adapter (Q-37)."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels.outbound import outbox

ROW = SimpleNamespace(template=None, gateway="gw-direct", run_id="r", step_key="s", token_names="[]", header=None, language=None)


class TestOutboxDirectText(IntegrationTestCase):
	def test_no_account_uses_the_adapter_not_the_bridge(self):
		with (
			patch.object(frappe.db, "get_value", return_value=None),
			patch("huf.ai.channels.reply_api.send_free_text", return_value="wamid.DIRECT") as adapter,
			patch("huf.ai.gateway_adapters.whatsapp_bridge.send_text") as bridge_send,
		):
			out = outbox._post(ROW, "+971500000321", "hello", {})
		self.assertEqual(out, {"message_id": "wamid.DIRECT"})
		adapter.assert_called_once_with("gw-direct", "971500000321", "hello")
		bridge_send.assert_not_called()

	def test_an_account_still_goes_through_the_bridge(self):
		with (
			patch.object(frappe.db, "get_value", return_value="acct"),
			patch("huf.ai.channels.reply_api.send_free_text") as adapter,
			patch("huf.ai.gateway_adapters.whatsapp_bridge.send_text", return_value={"message_id": "wamid.B"}) as bridge_send,
		):
			out = outbox._post(ROW, "+971500000321", "hello", {})
		self.assertEqual(out, {"message_id": "wamid.B"})
		adapter.assert_not_called()
		self.assertEqual(bridge_send.call_args.args[0], "acct")
