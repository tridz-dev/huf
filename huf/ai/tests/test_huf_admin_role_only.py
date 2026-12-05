"""The Frappe role "Huf Admin" on its own resolves to Huf Manager capabilities and gets the app shell.

Run with:
    bench --site <site> run-tests --app huf --module huf.ai.tests.test_huf_admin_role_only
"""

from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf import permissions
from huf.www import huf as page

USER = "y4-hufadmin-role@example.com"


class TestHufAdminRoleOnly(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		if not frappe.db.exists("User", USER):
			# Shared benches create many users per hour; do not let the creation throttle fail this test.
			frappe.local.conf["throttle_user_limit"] = 100000
			frappe.get_doc(
				{"doctype": "User", "email": USER, "first_name": "y4", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", USER)
		user.set("roles", [])
		user.add_roles("Huf Admin")
		frappe.db.delete("Huf User Role", {"user": USER})
		frappe.clear_cache(user=USER)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Huf User Role", {"user": USER})
		if frappe.db.exists("User", USER):
			frappe.delete_doc("User", USER, ignore_permissions=True, force=True)

	def test_frappe_role_huf_admin_resolves_to_manager(self):
		self.assertEqual(permissions.get_user_huf_role(USER), "Huf Manager")
		caps = set(permissions.get_user_capabilities(USER))
		self.assertIn("agent.use", caps)
		self.assertNotIn("users.manage", caps)  # Huf Manager cannot manage users

	def test_shell_is_served_not_a_403(self):
		frappe.set_user(USER)
		with mock.patch("huf.ai.flow.app_scope.api_guards.is_app_only", return_value=True):
			page._check_huf_access()  # raises HufNotPermitted (403) without the Huf Admin mapping

	def _store_row(self, huf_role):
		frappe.get_doc(
			{"doctype": "Huf User Role", "user": USER, "huf_role": huf_role, "enabled": 1}
		).insert(ignore_permissions=True)
		permissions._bust_cache(USER)

	def test_stored_gateway_row_does_not_hide_native_huf_admin_role(self):
		"""A stored low-privilege row unions with the native role: the higher one wins."""
		self._store_row("Huf Gateway User")
		self.assertEqual(permissions.get_user_huf_role(USER), "Huf Manager")
		self.assertTrue(permissions.has_capability(USER, "decision.run"))

	def test_stored_higher_row_still_wins_over_native_role(self):
		self._store_row("Huf Admin")
		self.assertEqual(permissions.get_user_huf_role(USER), "Huf Admin")

	def test_stored_custom_role_adds_its_capabilities_to_a_native_role(self):
		"""Capabilities union over every Huf role held: a native Huf Manager keeps what a custom stored role adds."""
		role = f"_y4 extra {frappe.generate_hash(length=5)}"
		doc = frappe.get_doc(
			{"doctype": "Huf Role", "role_name": role, "permissions": [{"capability": "flows.execute_code"}]}
		).insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("Huf Role", doc.name, force=True, ignore_permissions=True))
		self.assertNotIn("flows.execute_code", permissions.get_user_capabilities(USER))
		self._store_row(role)
		caps = set(permissions.get_user_capabilities(USER))
		self.assertIn("flows.execute_code", caps)
		self.assertIn("agent.use", caps)
		self.assertNotIn("users.manage", caps)
