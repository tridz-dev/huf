"""Huf Admin reaches Huf-native flows exactly like Huf Manager (it is a superset of Manager)."""

import unittest
from unittest.mock import patch

from huf.ai.flow.app_scope import access


class TestHufAdminRole(unittest.TestCase):
	def _roles(self, *roles):
		return patch.object(access.frappe, "get_roles", return_value=list(roles))

	def test_huf_admin_is_privileged_like_huf_manager(self):
		for role in ("Huf Admin", "Huf Manager"):
			with self._roles(role):
				self.assertTrue(access.is_privileged("someone@example.com"), role)

	def test_huf_admin_counts_as_a_native_role(self):
		with self._roles("Huf Admin"):
			self.assertTrue(access._has_native_role("someone@example.com"))

	def test_app_roles_alone_are_still_not_privileged(self):
		with self._roles("Some App Role"):
			self.assertFalse(access.is_privileged("someone@example.com"))
			self.assertFalse(access._has_native_role("someone@example.com"))

	def test_huf_admin_cannot_be_delegated_by_an_app(self):
		self.assertIn("Huf Admin", access.PROTECTED_ROLES)
