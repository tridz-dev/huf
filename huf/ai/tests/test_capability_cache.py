"""The capability cache drops at once when roles change (Q-42)."""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.service_access import capability_cache
from huf.permissions import _CACHE_KEY_PREFIX, get_user_capabilities
from huf.testing.factories import make_user


class TestCapabilityCache(IntegrationTestCase):
	def setUp(self):
		self.user = make_user(roles=("Huf Viewer",))
		self.addCleanup(lambda: frappe.delete_doc("User", self.user.name, force=True, ignore_permissions=True))

	def test_granting_a_frappe_role_shows_at_once(self):
		before = get_user_capabilities(self.user.name)  # fills the cache
		self.assertNotIn("flows.manage", before)
		self.user.add_roles("Huf Manager")
		self.assertIn("flows.manage", get_user_capabilities(self.user.name))

	def test_removing_a_frappe_role_shows_at_once(self):
		self.user.add_roles("Huf Manager")
		self.assertIn("flows.manage", get_user_capabilities(self.user.name))
		self.user.remove_roles("Huf Manager")
		self.assertNotIn("flows.manage", get_user_capabilities(self.user.name))

	def test_a_huf_role_change_clears_every_entry(self):
		keys = [f"{_CACHE_KEY_PREFIX}::cache-test-{n}@example.com" for n in range(2)]
		for key in keys:
			frappe.cache().set_value(key, ["agent.use"], expires_in_sec=300)
		capability_cache.bust_all()
		for key in keys:
			self.assertIsNone(frappe.cache().get_value(key))

	def test_saving_a_huf_role_clears_a_native_role_holders_entry(self):
		get_user_capabilities(self.user.name)
		frappe.cache().set_value(f"{_CACHE_KEY_PREFIX}::{self.user.name}", ["stale.capability"], expires_in_sec=300)
		frappe.get_doc("Huf Role", "Huf Viewer").save(ignore_permissions=True)
		self.assertNotIn("stale.capability", get_user_capabilities(self.user.name))
