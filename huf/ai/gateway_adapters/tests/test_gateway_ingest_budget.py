"""A verified redelivery of stored messages is not charged against the ingest rate limit (Q-43)."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai import gateway_webhook
from huf.ai.gateway_adapters.types import GatewayInboundRequest
from huf.ai.gateway_core.event_helpers import _idempotency_key
from huf.ai.gateway_parts import ingest_budget


def _msg(mid):
	return SimpleNamespace(provider_event_id=mid, sender_id="1", conversation_id="1", thread_id="", message_text="t",
		is_room=0, mentioned=0, kind="message", raw_payload={"message": {"id": mid}})


def _stored(*mids):
	return patch.object(ingest_budget.frappe, "get_all", return_value=[_idempotency_key("GW", m) for m in mids])


class TestHasNewMessages(unittest.TestCase):
	def test_all_stored_is_free(self):
		with _stored("a", "b"):
			self.assertFalse(ingest_budget.has_new_messages("GW", [_msg("a"), _msg("b"), _msg("a")]))

	def test_one_new_message_is_charged(self):
		with _stored("a"):
			self.assertTrue(ingest_budget.has_new_messages("GW", [_msg("a"), _msg("c")]))

	def test_a_message_without_an_id_is_charged(self):
		self.assertTrue(ingest_budget.has_new_messages("GW", [_msg("")]))

	def test_no_messages_is_free(self):
		self.assertFalse(ingest_budget.has_new_messages("GW", []))


class TestIngestLimit(unittest.TestCase):
	def test_default_and_site_config(self):
		with patch.dict(frappe.conf, {"huf_gateway_ingest_rate_limit": None}):
			self.assertEqual(ingest_budget.ingest_limit(), 100)
		with patch.dict(frappe.conf, {"huf_gateway_ingest_rate_limit": 600}):
			self.assertEqual(ingest_budget.ingest_limit(), 600)
		with patch.dict(frappe.conf, {"huf_gateway_ingest_rate_limit": "junk"}):
			self.assertEqual(ingest_budget.ingest_limit(), 100)


class TestBatchedDeliveryCharge(unittest.TestCase):
	def _deliver(self, stored):
		parsed = SimpleNamespace(messages=(_msg("a"), _msg("b")), statuses=(), template_updates=(), ignored=0,
			unknown_phone_ids=(), calls=())
		adapter = MagicMock()
		adapter.parse_payload.return_value = parsed
		ingest = MagicMock(return_value={"duplicate": True, "event_name": "E"})
		with (
			_stored(*stored),
			patch.object(gateway_webhook, "_ingest_rate_gate") as gate,
			patch.object(gateway_webhook, "touch_last_event"),
			patch.object(gateway_webhook, "_warn"),
			patch.object(gateway_webhook, "_record_unknown_phone_ids"),
			patch.object(gateway_webhook, "_set_gateway_error"),
			patch.object(gateway_webhook, "_savepoint"),
			patch.object(gateway_webhook, "_rollback_to_savepoint"),
			patch("huf.ai.gateway_service.ingest_gateway_event", ingest),
			patch("huf.ai.whatsapp.inbound_detail.persist_before_scrub", return_value=(None, None, None)),
			patch("huf.ai.whatsapp.inbound_detail.link_event"),
		):
			gateway_webhook._handle_batched_payload(SimpleNamespace(name="GW", whatsapp_account=""), adapter,
				GatewayInboundRequest(body=b"{}", headers={}, query={}, method="POST"))
		return gate

	def test_redelivery_of_stored_messages_is_not_charged(self):
		self.assertEqual(self._deliver(["a", "b"]).call_count, 0)

	def test_a_delivery_with_a_new_message_is_charged_once(self):
		self.assertEqual(self._deliver(["a"]).call_count, 1)
