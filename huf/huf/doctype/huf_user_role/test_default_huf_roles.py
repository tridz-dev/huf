# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Least-privilege defaults: every System User gets Huf Gateway User; only System Managers also get Huf Manager."""

import unittest
from unittest.mock import patch

import frappe

from huf.huf.doctype.huf_user_role.huf_user_role import (
	ensure_default_huf_roles,
	grant_default_roles_to_system_users,
)
from huf.permissions import get_user_huf_role, has_capability

DESK_ROLE = "Huf Test Desk Role"
APP_ROLE = "Huf Test App Role"
HOOK_READER = "huf.huf.doctype.huf_user_role.huf_user_role.app_declared_roles"
ANY_HUF_ROLE = {"Huf Manager", "Huf User", "Huf Viewer", "Huf Gateway User"}


class _DefaultRolesCase(unittest.TestCase):
	def setUp(self):
		if not frappe.db.exists("Role", DESK_ROLE):
			frappe.get_doc({"doctype": "Role", "role_name": DESK_ROLE, "desk_access": 1}).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		frappe.flags.huf_default_roles_in_test = True
		self.addCleanup(setattr, frappe.flags, "huf_default_roles_in_test", False)
		self.users: list[str] = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for user in self.users:
			frappe.db.delete("Huf User Role", {"user": user})
			if frappe.db.exists("User", user):
				frappe.delete_doc("User", user, ignore_permissions=True, force=True)

	def _user(self, *roles, user_type=None):
		email = f"huf-default-{frappe.generate_hash(length=8)}@example.com"
		doc = frappe.get_doc({"doctype": "User", "email": email, "first_name": "Default", "send_welcome_email": 0})
		for role in roles:
			doc.append("roles", {"role": role})
		if user_type:
			doc.user_type = user_type
		doc.insert(ignore_permissions=True)
		self.users.append(email)
		return doc

	def _legacy_default_manager(self, user):
		"""Recreate the old default: Huf Manager (granted_by_default) + gateway role on a non-System-Manager."""
		record = frappe.get_doc({"doctype": "Huf User Role", "user": user, "huf_role": "Huf Manager",
			"enabled": 1, "granted_by_default": 1})
		record.flags.default_grant = True
		record.insert(ignore_permissions=True)
		frappe.clear_cache(user=user)

	def _roles(self, user):
		return set(frappe.get_all("Has Role", {"parent": user, "parenttype": "User"}, pluck="role"))


class TestDefaultHufRoles(_DefaultRolesCase):
	def test_custom_huf_role_is_not_outranked_by_a_native_role(self):
		custom = f"Huf Test Custom {frappe.generate_hash(length=6)}"
		frappe.get_doc(
			{"doctype": "Huf Role", "role_name": custom, "permissions": [{"capability": "flows.execute_code"}]}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "Huf Role", custom, ignore_permissions=True, force=True)
		user = self._user(DESK_ROLE, "Huf Manager")
		frappe.db.delete("Huf User Role", {"user": user.name})
		frappe.get_doc({"doctype": "Huf User Role", "user": user.name, "huf_role": custom, "enabled": 1}).insert(
			ignore_permissions=True
		)
		frappe.cache().delete_value(f"huf_user_capabilities::{user.name}")
		self.assertEqual(get_user_huf_role(user.name), custom)
		self.assertTrue(has_capability(user.name, "flows.execute_code"))

	def test_new_system_user_gets_only_the_gateway_role(self):
		user = self._user(DESK_ROLE)
		self.assertEqual(user.user_type, "System User")
		roles = self._roles(user.name)
		self.assertIn("Huf Gateway User", roles)
		self.assertNotIn("Huf Manager", roles)
		self.assertFalse(frappe.db.exists("Huf User Role", {"user": user.name}))
		self.assertEqual(get_user_huf_role(user.name), "Huf Gateway User")
		self.assertTrue(has_capability(user.name, "agent.use"))  # all DeskAI chat/inline/voice check
		self.assertFalse(has_capability(user.name, "agent.create"))
		frappe.get_doc("User", user.name).save(ignore_permissions=True)
		self.assertNotIn("Huf Manager", self._roles(user.name))

	def test_system_manager_is_huf_admin_without_a_default_record(self):
		user = self._user(DESK_ROLE, "System Manager")
		self.assertEqual(get_user_huf_role(user.name), "Huf Admin")
		self.assertNotIn("Huf Manager", self._roles(user.name))
		self.assertFalse(frappe.db.get_value("Huf User Role", {"user": user.name}, "granted_by_default"))

	def test_explicit_record_is_authoritative(self):
		user = self._user(DESK_ROLE)
		frappe.get_doc({"doctype": "Huf User Role", "user": user.name, "huf_role": "Huf Manager",
			"enabled": 1}).insert(ignore_permissions=True)
		frappe.get_doc("User", user.name).save(ignore_permissions=True)
		self.assertIn("Huf Manager", self._roles(user.name))
		self.assertFalse(frappe.db.get_value("Huf User Role", {"user": user.name}, "granted_by_default"))

	def test_patch_revokes_unearned_default_manager_only(self):
		from huf.huf.doctype.huf_user_role.huf_user_role import revoke_unearned_default_managers
		legacy = self._user(DESK_ROLE)
		self._legacy_default_manager(legacy.name)
		self.assertIn("Huf Manager", self._roles(legacy.name))
		explicit = self._user(DESK_ROLE)
		frappe.get_doc({"doctype": "Huf User Role", "user": explicit.name, "huf_role": "Huf Manager",
			"enabled": 1}).insert(ignore_permissions=True)
		admin = self._user(DESK_ROLE, "System Manager")
		frappe.db.set_value("Huf User Role", {"user": admin.name},
			{"huf_role": "Huf Manager", "granted_by_default": 1})
		frappe.db.set_value("Has Role", {"parent": admin.name, "role": "Huf Gateway User"}, "role", "Huf Gateway User")
		frappe.get_doc({"doctype": "Has Role", "parent": admin.name, "parenttype": "User", "parentfield": "roles",
			"role": "Huf Manager"}).db_insert()
		self.assertGreaterEqual(revoke_unearned_default_managers(), 1)
		self.assertNotIn("Huf Manager", self._roles(legacy.name))
		self.assertIn("Huf Gateway User", self._roles(legacy.name))
		self.assertFalse(frappe.db.exists("Huf User Role", {"user": legacy.name}))
		self.assertIn("Huf Manager", self._roles(explicit.name))
		self.assertIn("Huf Manager", self._roles(admin.name))
		self.assertEqual(revoke_unearned_default_managers(), 0)  # idempotent

	def test_website_user_gets_nothing(self):
		user = self._user()
		self.assertEqual(user.user_type, "Website User")
		self.assertFalse(self._roles(user.name) & {"Huf Manager", "Huf Gateway User"})
		self.assertFalse(frappe.db.exists("Huf User Role", {"user": user.name}))

	def test_assigned_huf_role_is_kept_and_only_the_gateway_role_added(self):
		frappe.flags.huf_skip_default_roles = True
		try:
			user = self._user(DESK_ROLE, "Huf Viewer")
		finally:
			frappe.flags.huf_skip_default_roles = False
		self.assertTrue(ensure_default_huf_roles(user.name))
		self.assertEqual(get_user_huf_role(user.name), "Huf Viewer")
		roles = self._roles(user.name)
		self.assertIn("Huf Gateway User", roles)
		self.assertNotIn("Huf Manager", roles)

	def test_switched_off_access_is_not_restored(self):
		user = self._user(DESK_ROLE)
		self._legacy_default_manager(user.name)
		record = frappe.get_doc("Huf User Role", {"user": user.name})
		record.enabled = 0
		record.save(ignore_permissions=True)
		self.assertFalse(self._roles(user.name) & {"Huf Manager", "Huf Gateway User"})

		frappe.get_doc("User", user.name).save(ignore_permissions=True)
		self.assertFalse(ensure_default_huf_roles(user.name))
		self.assertFalse(self._roles(user.name) & {"Huf Manager", "Huf Gateway User"})
		self.assertFalse(frappe.db.get_value("Huf User Role", {"user": user.name}, "enabled"))

	def test_changing_the_huf_role_keeps_the_gateway_role(self):
		user = self._user(DESK_ROLE)
		self._legacy_default_manager(user.name)
		record = frappe.get_doc("Huf User Role", {"user": user.name})
		record.huf_role = "Huf User"
		record.save(ignore_permissions=True)
		roles = self._roles(user.name)
		self.assertIn("Huf User", roles)
		self.assertIn("Huf Gateway User", roles)
		self.assertNotIn("Huf Manager", roles)

	def test_backfill_covers_existing_system_users_once(self):
		frappe.flags.huf_skip_default_roles = True
		try:
			user = self._user(DESK_ROLE)
		finally:
			frappe.flags.huf_skip_default_roles = False
		self.assertFalse(self._roles(user.name) & {"Huf Manager", "Huf Gateway User"})
		grant_default_roles_to_system_users()
		self.assertIn("Huf Gateway User", self._roles(user.name))
		self.assertNotIn("Huf Manager", self._roles(user.name))
		self.assertFalse(ensure_default_huf_roles(user.name))  # nothing left to grant

	def test_administrator_gets_the_gateway_role_only(self):
		had = "Huf Gateway User" in self._roles("Administrator")
		ensure_default_huf_roles("Administrator")
		roles = self._roles("Administrator")
		self.assertIn("Huf Gateway User", roles)
		self.assertNotIn("Huf Manager", roles)
		self.assertEqual(get_user_huf_role("Administrator"), "Huf Admin")
		if not had:
			frappe.db.delete("Has Role", {"parent": "Administrator", "role": "Huf Gateway User"})


class TestAppUsersGetNoDefaultHufRole(_DefaultRolesCase):
	"""A user holding an installed app's own role (hook ``huf_app_roles``) gets no default Huf role."""

	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Role", APP_ROLE):
			frappe.get_doc({"doctype": "Role", "role_name": APP_ROLE, "desk_access": 1}).insert(ignore_permissions=True)
		real = frappe.get_hooks

		def hooks(hook=None, *args, **kwargs):
			if hook == "huf_app_roles":
				return [APP_ROLE, "All", "Huf Manager"]
			return real(hook, *args, **kwargs)

		patcher = patch.object(frappe, "get_hooks", hooks)
		patcher.start()
		self.addCleanup(patcher.stop)

	def _assert_no_huf(self, user):
		self.assertFalse(self._roles(user) & ANY_HUF_ROLE)
		self.assertFalse(frappe.db.exists("Huf User Role", {"user": user}))
		self.assertIsNone(get_user_huf_role(user))
		self.assertFalse(has_capability(user, "flows.use"))

	def test_insert_update_and_backfill_grant_nothing(self):
		user = self._user(APP_ROLE)
		self.assertEqual(user.user_type, "System User")
		self._assert_no_huf(user.name)
		user.save(ignore_permissions=True)
		grant_default_roles_to_system_users()
		self.assertFalse(ensure_default_huf_roles(user.name))
		self._assert_no_huf(user.name)

	def test_default_is_taken_back_when_the_app_role_comes_later(self):
		user = self._user(DESK_ROLE)
		self._legacy_default_manager(user.name)
		self.assertIn("Huf Manager", self._roles(user.name))
		user.reload()
		user.add_roles(APP_ROLE)
		self._assert_no_huf(user.name)
		self.assertFalse({r.role for r in user.roles} & ANY_HUF_ROLE)
		user.save(ignore_permissions=True)
		self._assert_no_huf(user.name)
		self.assertIn(APP_ROLE, self._roles(user.name))

	def test_backfill_takes_back_a_default_only(self):
		user = self._user(DESK_ROLE)
		self._legacy_default_manager(user.name)
		frappe.get_doc({"doctype": "Has Role", "parent": user.name, "parenttype": "User", "parentfield": "roles",
			"role": APP_ROLE}).db_insert()
		frappe.clear_cache(user=user.name)
		grant_default_roles_to_system_users()
		self._assert_no_huf(user.name)

	def test_a_saved_role_record_is_assigned_and_kept(self):
		user = self._user(DESK_ROLE)
		self._legacy_default_manager(user.name)
		frappe.get_doc("Huf User Role", {"user": user.name}).save(ignore_permissions=True)
		frappe.get_doc("User", user.name).add_roles(APP_ROLE)
		self.assertTrue({"Huf Manager", "Huf Gateway User"} <= self._roles(user.name))

	def test_role_assigned_with_the_app_role_is_kept(self):
		user = self._user(APP_ROLE, "Huf Viewer")
		self.assertEqual(get_user_huf_role(user.name), "Huf Viewer")
		self.assertIn("Huf Gateway User", self._roles(user.name))
		self.assertNotIn("Huf Manager", self._roles(user.name))

	def test_hook_error_grants_nothing(self):
		with patch(HOOK_READER, side_effect=RuntimeError("boom")):
			user = self._user(DESK_ROLE)
			grant_default_roles_to_system_users()
		self._assert_no_huf(user.name)
