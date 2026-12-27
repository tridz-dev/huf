"""FIN-1: a template whose approval webhook was lost is read again from Meta when a send or lookup meets it PENDING."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import frappe

from huf.ai.channels.templates import lookup
from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.whatsapp import outbound_policy
from huf.ai.whatsapp.template_access import status_refresh
from huf.ai.whatsapp.tests import test_whatsapp_fake_graph as fgc
from huf.ai.whatsapp.tests.test_whatsapp_template_lifecycle import LifecycleCase


class TestPendingRefresh(LifecycleCase):
	MODE = "bridge"

	def _pending(self, name):
		"""A template created through Huf (Meta answers PENDING); its review result never reaches Huf."""
		self._need_bridge()
		made = self._make_template(template_name=name, body="Hi {{1}}, your order has shipped today", sample_values="Ann", header_type=None, header=None,
			sample=None, footer=None, buttons=None)
		self.assertTrue(made["success"], made)
		frappe.cache().delete_value(status_refresh._cache_key(self.account.name, made["name"]))
		self.addCleanup(frappe.cache().delete_value, status_refresh._cache_key(self.account.name, made["name"]))
		self.assertEqual(frappe.db.get_value("WhatsApp Templates", made["name"], "status"), "PENDING")
		return made["name"], made["id"]

	def _gets(self, template_id):
		return [r for r in self.server.requests if r["method"] == "GET" and r["path"].rstrip("/").endswith(f"/{template_id}")]

	def test_a_lookup_reads_a_lost_approval_again_and_stores_it(self):
		docname, tid = self._pending("fin_lost")
		self.server.set_template_status("fin_lost", "APPROVED")  # the webhook it returns is never delivered
		found = lookup.find_template(self.bridge_gateway.name, "fin_lost")
		self.assertEqual(found["status"], "APPROVED")
		self.assertEqual(frappe.db.get_value("WhatsApp Templates", docname, "status"), "APPROVED")
		self.assertEqual(self._state(docname).status, "APPROVED")
		self.assertEqual(len(self._gets(tid)), 1)
		self.assertEqual(lookup.find_template(self.bridge_gateway.name, "fin_lost")["status"], "APPROVED")
		self.assertEqual(len(self._gets(tid)), 1)  # an APPROVED row is never read again

	def test_still_pending_is_asked_at_most_once_a_minute(self):
		docname, tid = self._pending("fin_wait")
		for _ in range(3):
			self.assertEqual(status_refresh.refresh_pending(self.account.name, docname, "PENDING"), "PENDING")
		self.assertEqual(len(self._gets(tid)), 1)
		self.assertEqual(frappe.db.get_value("WhatsApp Templates", docname, "status"), "PENDING")

	def test_a_rejection_is_stored_with_its_reason(self):
		docname, _tid = self._pending("fin_rej")
		self.server.set_template_status("fin_rej", "REJECTED")
		self.assertEqual(status_refresh.refresh_pending(self.account.name, docname, "PENDING"), "REJECTED")
		self.assertEqual(self._state(docname).status, "REJECTED")

	def test_the_bridge_send_gate_reads_it_again(self):
		docname, _tid = self._pending("fin_gate")
		self.server.set_template_status("fin_gate", "APPROVED")
		row = bridge._template_row(docname)
		self.assertEqual(row["status"], "PENDING")
		outbound_policy.enforce_template(self.account.name, fgc.SENDER, row, self.bridge_gateway.name)  # no refusal
		self.assertEqual(row["status"], "APPROVED")

	def test_errors_leave_the_status_and_never_raise(self):
		self.assertEqual(status_refresh.refresh_pending("acct", "doc", "APPROVED"), "APPROVED")
		self.assertIsNone(status_refresh.refresh_row("acct", None))
		boom = MagicMock(side_effect=RuntimeError("down"))
		with (
			patch.object(frappe.db, "get_value", return_value="9001"),
			patch.object(status_refresh, "_claim", return_value=True),
			patch.object(bridge, "resolve_account", return_value={"url": "https://graph.example", "version": "v1", "token": "t"}),
		):
			self.assertEqual(status_refresh.refresh_pending("acct", "doc", "PENDING", http_get=boom), "PENDING")
