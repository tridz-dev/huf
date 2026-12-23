# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""bridge.trusted_read (an app's own role-checked studio reads, no session switch) and the broadcast prepare retry savepoint."""

import unittest
from unittest.mock import patch

import frappe

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.whatsapp import management as m
from huf.ai.whatsapp.broadcast import api as bc_api
from huf.ai.whatsapp.broadcast import recipients as br


class TestTrustedRead(unittest.TestCase):
	def test_management_reexports_the_scope(self):
		self.assertIs(m.trusted_read, bridge.trusted_read)

	def test_scope_is_set_and_reset(self):
		self.assertIsNone(bridge.trusted_read_gateway())
		with bridge.trusted_read("GW-A"):
			self.assertEqual(bridge.trusted_read_gateway(), "GW-A")
		self.assertIsNone(bridge.trusted_read_gateway())

	def test_reset_after_an_error(self):
		with self.assertRaises(ValueError), bridge.trusted_read("GW-A"):
			raise ValueError("x")
		self.assertIsNone(bridge.trusted_read_gateway())

	def test_gateway_read_only_for_the_scoped_gateway(self):
		with patch.object(m, "_can_manage_integrations", return_value=False), patch.object(frappe, "has_permission", return_value=False):
			self.assertFalse(m._gateway_read_allowed("GW-A"))
			with bridge.trusted_read("GW-A"):
				self.assertTrue(m._gateway_read_allowed("GW-A"))
				self.assertFalse(m._gateway_read_allowed("GW-B"))

	def test_doctype_check_skips_reads_only(self):
		with patch.object(frappe, "has_permission", return_value=False), bridge.trusted_read("GW-A"):
			m._has_doctype_permission("WhatsApp Templates", "read")
			m._has_doctype_permission("WhatsApp Message", "read")
			for doctype, ptype in (("WhatsApp Templates", "write"), ("WhatsApp Message", "create"), ("Gateway", "read")):
				with self.assertRaises(frappe.PermissionError):
					m._has_doctype_permission(doctype, ptype)

	def test_account_readable_only_for_the_scoped_gateways_account(self):
		with patch.object(m, "_can_manage_integrations", return_value=False), \
				patch.object(m, "_gateway_whatsapp_account", side_effect=lambda g: {"GW-A": "ACC-A"}.get(g)), \
				patch.object(frappe, "get_list", return_value=[]), bridge.trusted_read("GW-A"):
			self.assertTrue(m._account_readable("ACC-A"))
			self.assertFalse(m._account_readable("ACC-B"))

	def test_session_is_untouched(self):
		before = (frappe.session.user, frappe.session.sid, dict(frappe.session.data or {}))
		with bridge.trusted_read("GW-A"):
			pass
		self.assertEqual(before, (frappe.session.user, frappe.session.sid, dict(frappe.session.data or {})))


class TestPrepareRetrySavepoint(unittest.TestCase):
	def test_duplicate_rolls_back_to_the_savepoint_only(self):
		calls = []
		results = [frappe.DuplicateEntryError("dup"), {"added": 1, "skipped_total": 0, "invalid_total": 0, "capped_count": 0}]

		def prepare(name, rows):
			r = results.pop(0)
			if isinstance(r, Exception):
				raise r
			return r

		with patch.object(bc_api, "_require_broadcast_write", return_value={"status": "Draft", "consent_attested": 0}), \
				patch.object(br, "prepare", side_effect=prepare), patch.object(bc_api, "_broadcast_audit"), \
				patch.object(bc_api.time, "sleep"), \
				patch.object(frappe.db, "rollback", side_effect=lambda **kw: calls.append(("rollback", kw))), \
				patch.object(frappe.db, "savepoint", side_effect=lambda sp: calls.append(("savepoint", sp))), \
				patch.object(frappe.db, "release_savepoint", side_effect=lambda sp: calls.append(("release", sp))):
			out = bc_api.add_broadcast_recipients(broadcast="BC-1", recipients=["+15550001111"])
		self.assertTrue(out.get("success"), out)
		self.assertIn(("rollback", {"save_point": "huf_bc_prepare_0"}), calls)
		self.assertNotIn(("rollback", {}), calls)  # never the whole transaction on a duplicate
		self.assertIn(("release", "huf_bc_prepare_1"), calls)
