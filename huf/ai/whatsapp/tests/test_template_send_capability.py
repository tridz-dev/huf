"""``channels.send_templates`` (Q-55): a user without WhatsApp Message create may send an approved template from a gateway
it may write, such as a service user sending a rule's reminder. Without the capability nothing changes."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf import permissions
from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.service_access import service_users
from huf.ai.whatsapp import management


class TestTemplateSendCapability(IntegrationTestCase):
	def _bypass_inside(self, may_create: bool, capable: bool) -> bool:
		with (
			patch.object(frappe, "has_permission", return_value=may_create),
			patch.object(permissions, "has_capability", return_value=capable) as cap,
			management._template_send_scope(),
		):
			inside = bridge._may_bypass(False)
		if not may_create:
			self.assertEqual(cap.call_args.args[1], "channels.send_templates")
		return inside

	def test_capability_opens_only_the_create_check(self):
		self.assertTrue(self._bypass_inside(may_create=False, capable=True))
		self.assertFalse(self._bypass_inside(may_create=False, capable=False))
		self.assertFalse(self._bypass_inside(may_create=True, capable=True))  # the normal path needs no scope
		self.assertFalse(bridge._may_bypass(False))  # the scope ends with the send

	def test_catalogue_and_preset(self):
		self.assertIn("channels.send_templates", permissions.CAPABILITIES)
		self.assertIn("channels.send_templates", service_users.SERVICE_ROLE_CAPABILITIES)
		options = frappe.get_meta("Huf Role Permission").get_field("capability").options.split("\n")
		self.assertIn("channels.send_templates", options)

	def test_gateway_write_authority_is_still_checked_first(self):
		with (
			patch.object(management.bridge, "is_available", return_value=True),
			patch.object(management, "_gateway_write_allowed", return_value=False),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(management.bridge, "send_template") as sent,
			self.assertRaises(frappe.PermissionError),
		):
			management.send_template_message(to="+15550001111", template_name="hello", gateway_name="G")
		sent.assert_not_called()
