# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Template sync is an integrations action: the Channel Builder Service role (no DocType permission) may run it."""

from __future__ import annotations

import frappe

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.permissions_api import create_service_user
from huf.ai.service_access import service_users
from huf.ai.whatsapp.tests.test_whatsapp_fake_graph import FakeGraphCase


class TestTemplateSyncPermission(FakeGraphCase):
	MODE = "bridge"

	def test_service_user_may_sync_and_a_bare_user_may_not(self):
		self._need_bridge()
		service_users.ensure_service_role()
		out = create_service_user(f"sync-svc-{frappe.generate_hash(length=5)}", service_users.SERVICE_ROLE)
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.db.delete("Huf API Key", {"owner": out["user"]}),
			frappe.db.delete("Huf User Role", {"user": out["user"]}), frappe.delete_doc("User", out["user"], force=True, ignore_permissions=True)))
		frappe.set_user(out["user"])
		self.assertTrue(bridge.sync_templates(self.account.name)["success"])
		frappe.set_user("Administrator")
		email = "sync-nobody@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Nobody", "send_welcome_email": 0}).insert(ignore_permissions=True)
			self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.delete_doc("User", email, force=True, ignore_permissions=True)))
		frappe.set_user(email)
		with self.assertRaises(frappe.PermissionError):
			bridge.sync_templates(self.account.name)
