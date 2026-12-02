# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import unittest
from unittest.mock import patch

import frappe

from huf.ai.flow.parallel import status


class TestParallelStatus(unittest.TestCase):
	def test_returns_only_the_boolean(self):
		with patch("huf.ai.flow.app_scope.api_guards.guard_huf_only"), patch.object(
			frappe.session, "user", "someone@example.com"
		):
			for flag in (True, False):
				with patch.object(status, "parallel_enabled", return_value=flag):
					self.assertEqual(status.get_parallel_status(), {"enabled": flag})

	def test_guest_is_refused(self):
		with patch("huf.ai.flow.app_scope.api_guards.guard_huf_only"), patch.object(frappe.session, "user", "Guest"):
			with self.assertRaises(frappe.AuthenticationError):
				status.get_parallel_status()

	def test_is_whitelisted_without_guest_access(self):
		self.assertIn(status.get_parallel_status, frappe.whitelisted)
		self.assertNotIn(status.get_parallel_status, frappe.guest_methods)
