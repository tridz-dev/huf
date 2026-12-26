# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""An open (public) direct-message policy for a WhatsApp number: opt-in, limited, STOP honoured."""

from __future__ import annotations

import unittest

import frappe

from huf.ai import gateway_service
from huf.ai.gateways import identity_policy as ip
from huf.ai.whatsapp.tests.test_whatsapp_fake_graph import FakeGraphCase

STRANGER = "15559870000"


class TestOpenDirectRules(unittest.TestCase):
	def test_whatsapp_needs_the_acknowledgement_and_a_sender_limit(self):
		self.assertEqual(ip.open_direct_problem("WhatsApp", 0, 20), ip.OPEN_ACK_MESSAGE)
		self.assertEqual(ip.open_direct_problem("WhatsApp", 1, 0), ip.OPEN_LIMIT_MESSAGE)
		self.assertEqual(ip.open_direct_problem("WhatsApp", 1, None), ip.OPEN_LIMIT_MESSAGE)
		self.assertEqual(ip.open_direct_problem("WhatsApp", 1, 20), "")
		self.assertEqual(ip.open_direct_problem("whatsapp", 1, 5), "")

	def test_other_providers_are_unchanged(self):
		self.assertEqual(ip.open_direct_problem("Slack", 0, 0), "")
		self.assertEqual(ip.open_direct_problem("Microsoft Teams", 0, 0), "")
		for provider in ("Telegram", "Email", "Discord", ""):
			self.assertEqual(ip.open_direct_problem(provider, 1, 20), ip.OPEN_DIRECT_MESSAGE)


class TestOpenWhatsAppGateway(FakeGraphCase):
	MODE = "direct"

	def _open(self, **values):
		gw = self.direct_gateway
		gw.reload()
		gw.update({"direct_policy": "Open", **values})
		return gw

	def test_save_is_refused_without_the_acknowledgement(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._open().save(ignore_permissions=True)
		self.assertIn("Anyone may message this number", str(ctx.exception))

	def test_save_is_refused_when_the_sender_limit_is_off(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._open(open_direct_ack=1, inbound_sender_limit=0).save(ignore_permissions=True)
		self.assertIn("limit", str(ctx.exception))

	def test_an_acknowledged_open_gateway_admits_a_stranger_but_allow_list_does_not(self):
		gw = self.direct_gateway
		context = {"sender_id": STRANGER, "conversation_id": STRANGER, "is_room": False}
		self.assertFalse(gateway_service._admission(gw, context)[0])  # Allow list: not on the list
		self._open(open_direct_ack=1, inbound_sender_limit=20).save(ignore_permissions=True)
		self.assertEqual(gateway_service._admission(gw, context), (True, ""))

	def test_a_stranger_can_stop_an_open_gateway(self):
		self._open(open_direct_ack=1, inbound_sender_limit=20).save(ignore_permissions=True)
		gw = self.direct_gateway
		from huf.testing import fake_graph_server as fake

		result = self._deliver_webhook(gw, fake.inbound_text_webhook(self.server.phone_id, STRANGER, "wamid.STOP1", "STOP"))
		self.assertTrue(result["success"], result)
		event = frappe.get_all("Gateway Event", filters={"gateway": gw.name, "provider_event_id": "wamid.STOP1"}, fields=["status", "error_message"])[0]
		self.assertIn("opted out (STOP) on an Open gateway", event.error_message)
		self.assertTrue(gateway_service.is_opted_out(gw.name, STRANGER))
