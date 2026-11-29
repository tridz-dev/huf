# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""F3: pricing, conversation and error fields captured from status callbacks."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from frappe.tests import IntegrationTestCase

from huf.ai.gateway_adapters import whatsapp_bridge as bridge

V24 = {
	"id": "wamid.V24", "status": "delivered", "timestamp": "1792000000", "recipient_id": "919876543210",
	"pricing": {"billable": True, "pricing_model": "PMP", "category": "utility"},
}
LEGACY = {
	"id": "wamid.LEG", "status": "sent", "timestamp": "1792000000", "recipient_id": "919876543210",
	"conversation": {"id": "conv-123", "origin": {"type": "service"}, "expiration_timestamp": "1792086400"},
	"pricing": {"billable": False, "pricing_model": "CBP", "category": "service"},
}
FAILED = {
	"id": "wamid.FAIL", "status": "failed", "timestamp": "1792000000", "recipient_id": "919876543210",
	"errors": [{"code": 131047, "title": "Re-engagement message", "message": "x",
		"error_data": {"details": "reply from +919876543210 missing"}}],
}


class TestStatusBilling(IntegrationTestCase):
	def test_v24_per_message_pricing(self):
		f = bridge.status_billing_fields(V24)
		self.assertEqual(f["pricing_billable"], "1")
		self.assertEqual(f["pricing_model"], "PMP")
		self.assertEqual(f["pricing_category"], "utility")
		self.assertIsNone(f["conversation_origin_type"])
		self.assertIsNone(f["conversation_expiration"])
		self.assertIsNone(f["status_error_code"])

	def test_legacy_conversation(self):
		f = bridge.status_billing_fields(LEGACY)
		self.assertEqual(f["pricing_billable"], "0")
		self.assertEqual(f["conversation_id"], "conv-123")
		self.assertEqual(f["conversation_origin_type"], "service")
		self.assertEqual(f["conversation_expiration"], "1792086400")

	def test_failed_errors_code_only_no_pii(self):
		f = bridge.status_billing_fields(FAILED)
		self.assertEqual(f["status_error_code"], "131047")
		self.assertNotIn("919876543210", json.dumps(f))
		self.assertNotIn("Re-engagement", json.dumps(f))

	def test_missing_blocks_store_nulls(self):
		f = bridge.status_billing_fields({"id": "w", "status": "read"})
		self.assertTrue(all(v is None for v in f.values()))
		self.assertEqual(bridge.status_billing_fields({"pricing": "bad", "conversation": [], "errors": "x"}), f)

	def test_store_writes_only_present_fields_and_never_status(self):
		meta = MagicMock()
		meta.has_field.side_effect = lambda n: n != "pricing_category"
		with patch("frappe.db", new_callable=MagicMock) as db, patch("frappe.get_meta", return_value=meta):
			db.get_value.return_value = "WAM-1"
			self.assertTrue(bridge.store_status_billing(V24))
			args = db.set_value.call_args
			self.assertEqual(args[0][:2], ("WhatsApp Message", "WAM-1"))
			values = args[0][2]
			self.assertNotIn("status", values)
			self.assertEqual(values["pricing_model"], "PMP")
			self.assertNotIn("pricing_category", values)
			self.assertEqual(json.loads(values["status_meta"])["pricing_category"], "utility")

	def test_store_missing_row_or_block_is_noop(self):
		with patch("frappe.db", new_callable=MagicMock) as db:
			db.get_value.return_value = None
			self.assertFalse(bridge.store_status_billing(V24))
			self.assertFalse(bridge.store_status_billing({"id": "w", "status": "read"}))
			db.set_value.assert_not_called()

	def test_forward_status_stores_and_forwards(self):
		change = {"field": "messages", "value": {"statuses": [V24]}}
		webhook = MagicMock()
		with patch.object(bridge, "is_available", return_value=True), \
			patch("frappe.db.exists", return_value=True), \
			patch("frappe.db.get_value", return_value="sent"), \
			patch.object(bridge, "store_status_billing") as store, \
			patch.object(bridge.importlib, "import_module", return_value=webhook):
			self.assertTrue(bridge.forward_status(change))
		store.assert_called_once_with(V24, with_error=True)
		webhook.update_status.assert_called_once_with(change)
