# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""T4 failure/webhook fixes: BUG-1 nested template info, BUG-2 pause codes, BUG-3 stale error code,
BUG-4 status_meta merge, BUG-5 error table."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from frappe.tests import IntegrationTestCase

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.gateway_adapters import whatsapp_errors as errors
from huf.ai.whatsapp.broadcast import status as bstatus


class TestT4StatusFixes(IntegrationTestCase):
	def test_bug1_template_change_is_flattened_for_frappe_whatsapp(self):
		change = {"field": "template_category_update", "value": {
			"message_template_id": "123", "message_template_name": "t", "new_category": "MARKETING",
			"disable_info": {"disable_date": "2026-01-01"}, "rejection_info": {"reason": "X"}}}
		webhook = MagicMock()
		with patch.object(bridge, "is_available", return_value=True), patch.object(bridge.importlib, "import_module", return_value=webhook):
			self.assertTrue(bridge.forward_status(change))
		sent = webhook.update_status.call_args[0][0]
		self.assertEqual(sent["field"], "template_category_update")
		self.assertEqual(sent["value"]["new_category"], "MARKETING")
		self.assertTrue(all(not isinstance(v, (dict, list)) for v in sent["value"].values()))
		self.assertIn("disable_info", change["value"])  # caller's object untouched

	def test_bug1_a_template_status_with_nested_blocks_reaches_the_row(self):
		"""Q-67: a status goes to the bridge row by its name; the nested blocks never reach SQL."""
		change = {"field": "message_template_status_update", "value": {
			"event": "DISABLED", "message_template_id": "123", "message_template_name": "t",
			"reason": "ABUSIVE_CONTENT", "disable_info": {"disable_date": "2026-01-01"}}}
		with patch.object(bridge, "is_available", return_value=True), \
			patch("frappe.get_all", return_value=["t-en"]), patch("frappe.db.sql") as sql:
			self.assertTrue(bridge.forward_status(change))
		self.assertEqual(sql.call_args.args[1], ("DISABLED", "t-en"))

	def test_bug2_broadcast_pause_codes_match_error_table(self):
		for code in (132015, 132016, 131042, 135000):
			self.assertIn(code, bstatus.PAUSE_ON_FAILURE_CODES)
		self.assertNotIn(131026, bstatus.PAUSE_ON_FAILURE_CODES)

	def test_bug3_stale_failed_does_not_store_error_code(self):
		change = {"field": "messages", "value": {"statuses": [{"id": "w1", "status": "failed", "errors": [{"code": 131026}]}]}}
		with patch.object(bridge, "is_available", return_value=True), patch("frappe.db.exists", return_value=True), \
			patch("frappe.db.get_value", return_value="delivered"), patch.object(bridge, "store_status_billing") as store, \
			patch.object(bridge.importlib, "import_module", return_value=MagicMock()):
			self.assertFalse(bridge.forward_status(change))
		for call in store.call_args_list:
			self.assertFalse(bridge.status_billing_fields(call[0][0])["status_error_code"] and call.kwargs.get("with_error", True))

	def test_bug4_status_meta_is_merged(self):
		meta = MagicMock()
		meta.has_field.return_value = True
		existing = json.dumps({"pricing_model": "PMP", "pricing_billable": "1"})
		with patch("frappe.db", new_callable=MagicMock) as db, patch("frappe.get_meta", return_value=meta):
			db.get_value.side_effect = lambda dt, f, fld=None, *a, **k: existing if fld == "status_meta" else "WAM-1"
			self.assertTrue(bridge.store_status_billing({"id": "w", "status": "read", "conversation": {"id": "c1"}}))
			stored = json.loads(db.set_value.call_args[0][2]["status_meta"])
		self.assertEqual(stored["pricing_model"], "PMP")
		self.assertEqual(stored["conversation_id"], "c1")

	def test_bug5_missing_codes_classified(self):
		for code in (131063, 132018):
			self.assertNotEqual(errors.classify({"code": code})["kind"], "unknown", code)
