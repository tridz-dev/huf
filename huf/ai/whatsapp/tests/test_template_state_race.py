"""Q-66: a template row and Huf's template state that disagree never keep an APPROVED template unsendable."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from huf.ai.channels.templates import lookup
from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.whatsapp.template_access import state_store, status_refresh
from huf.ai.whatsapp.tests.test_whatsapp_template_lifecycle import LifecycleCase


class TestTemplateStateRace(LifecycleCase):
	MODE = "bridge"

	def _created(self, name):
		"""A template created through Huf: row and state both PENDING, the state holds no review event."""
		self._need_bridge()
		made = self._make_template(template_name=name, body="Hi {{1}}, your receipt is ready today", sample_values="Ann",
			header_type=None, header=None, sample=None, footer=None, buttons=None)
		self.assertTrue(made["success"], made)
		key = status_refresh._cache_key(self.account.name, made["name"])
		frappe.cache().delete_value(key)
		self.addCleanup(frappe.cache().delete_value, key)
		state = self._state(made["name"])
		self.assertEqual((state.status, state.last_event or ""), ("PENDING", ""))
		return made["name"], made["id"]

	def _gets(self, template_id):
		return [r for r in self.server.requests if r["method"] == "GET" and r["path"].rstrip("/").endswith(f"/{template_id}")]

	def _approve_row_only(self, docname):
		"""What the lost race leaves: frappe_whatsapp's webhook update reached the row, Huf's state update did not."""
		frappe.db.set_value("WhatsApp Templates", docname, "status", "APPROVED")

	def test_row_approved_state_pending_is_settled_by_meta(self):
		docname, tid = self._created("q66_receipt")
		self._approve_row_only(docname)
		self.server.set_template_status("q66_receipt", "APPROVED")
		found = lookup.find_template(self.bridge_gateway.name, "q66_receipt")
		self.assertEqual((found["status"], found["blocked"]), ("APPROVED", False))
		self.assertEqual(self._state(docname).status, "APPROVED")  # the two records agree again
		self.assertEqual(len(self._gets(tid)), 1)
		self.assertFalse(lookup.find_template(self.bridge_gateway.name, "q66_receipt")["blocked"])
		self.assertEqual(len(self._gets(tid)), 1)  # agreeing records are never read again

	def test_meta_saying_otherwise_wins_on_both_records(self):
		docname, _tid = self._created("q66_paused")
		self._approve_row_only(docname)
		self.server.set_template_status("q66_paused", "PAUSED")
		found = lookup.find_template(self.bridge_gateway.name, "q66_paused")
		self.assertNotEqual(found["status"], "APPROVED")
		self.assertEqual(frappe.db.get_value("WhatsApp Templates", docname, "status"), "PAUSED")
		self.assertEqual(self._state(docname).status, "PAUSED")

	def test_without_an_answer_from_meta_the_template_stays_blocked(self):
		docname, _tid = self._created("q66_down")
		self._approve_row_only(docname)
		with patch.object(status_refresh, "fetch_status", return_value=None):
			found = lookup.find_template(self.bridge_gateway.name, "q66_down")
		self.assertEqual((found["status"], found["blocked"]), ("APPROVED", True))

	def test_a_state_insert_that_loses_the_race_updates_the_winner(self):
		docname, tid = self._created("q66_dup")
		key = bridge.state_key(self.account.name, docname)
		real_exists = frappe.db.exists

		def unseen(doctype, name=None, *args, **kwargs):  # our read ran before the other writer committed its row
			if doctype == bridge.STATE_DOCTYPE and name == key:
				return None
			return real_exists(doctype, name, *args, **kwargs)

		with patch.object(frappe.db, "exists", side_effect=unseen):
			got = state_store.record(template_id=tid, account=self.account.name, docname=docname, event="APPROVED")
		self.assertEqual(got, docname)
		state = self._state(docname)
		self.assertEqual((state.status, state.last_event), ("APPROVED", "APPROVED"))

	def test_the_create_never_replaces_a_review_result_that_arrived_first(self):
		docname, tid = self._created("q66_order")
		bridge.record_template_state(template_id=tid, account=self.account.name, docname=docname, event="APPROVED")
		bridge.record_template_state(docname=docname, template_id=tid, account=self.account.name, status="PENDING", source="create")
		self.assertEqual(self._state(docname).status, "APPROVED")
		# a new template under the same name (another Meta id) starts PENDING again
		bridge.record_template_state(docname=docname, template_id="99999", account=self.account.name, status="PENDING", source="create")
		self.assertEqual(self._state(docname).status, "PENDING")
