# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""An outbound tool with no explicit roles fails closed to System Manager; the ``whatsapp`` tool is also opened by
the ``channels.reply`` capability so a service role can run chat Flows (Q-23)."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.tools.registry import PermissionAwareToolRegistry as Registry


def _tool(name, roles=None, outbound=1):
	return SimpleNamespace(name=name, required_roles=roles, is_outbound=outbound)


class TestToolCapabilityFallback(IntegrationTestCase):
	def _check(self, tool, caps, roles=()):
		def has(user, cap):
			return cap in caps

		with (
			patch("huf.permissions.has_capability", side_effect=has),
			patch.object(frappe, "get_roles", return_value=list(roles)),
		):
			return Registry._user_has_required_role(tool, "svc@service.huf")

	def test_capability_opens_whatsapp(self):
		self.assertTrue(self._check(_tool("whatsapp"), {"channels.reply"}))

	def test_without_capability_or_role_it_stays_closed(self):
		self.assertFalse(self._check(_tool("whatsapp"), set()))

	def test_system_manager_still_passes(self):
		self.assertTrue(self._check(_tool("whatsapp"), set(), roles=["System Manager"]))

	def test_other_outbound_tool_is_not_opened(self):
		self.assertFalse(self._check(_tool("send_email_tool"), {"channels.reply"}))

	def test_explicit_roles_are_not_widened(self):
		self.assertFalse(self._check(_tool("whatsapp", roles="HUF Messaging Manager"), {"channels.reply"}))

	def test_guest_is_never_opened(self):
		self.assertFalse(Registry._user_has_required_role(_tool("whatsapp"), "Guest"))
