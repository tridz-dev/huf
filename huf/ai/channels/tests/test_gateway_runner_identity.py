# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""One service user can build a channel and run its gateways: Channel Builder Service may be a gateway's execution user (Q-22)."""

from __future__ import annotations

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.service_access.execution_roles import execution_roles
from huf.ai.service_access.service_users import create_service_user, ensure_service_role


def _gateway(user):
	phone = "555" + str(int(frappe.generate_hash(length=7), 16) % 10**8).zfill(8)
	settings = frappe.get_doc({"doctype": "Integration Settings", "service": "whatsapp", "credentials": [
		{"key": "phone_number_id", "value": phone}, {"key": "access_token", "value": "tok"},
		{"key": "webhook_verify_token", "value": "verify"}, {"key": "app_secret", "value": "sec"}]}).insert(ignore_permissions=True)
	return frappe.get_doc({"doctype": "Gateway", "gateway_name": f"Runner {frappe.generate_hash(length=6)}", "provider": "WhatsApp", "is_enabled": 1,
		"integration_settings": settings.name, "execution_user": user, "direct_policy": "Allow list", "handoff_message": ""})


class TestGatewayRunnerIdentity(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		ensure_service_role()

	def test_the_default_roles_and_a_hook_are_unioned(self):
		self.assertEqual(execution_roles()[:2], ["Huf Gateway User", "Channel Builder Service"])

	def test_a_builder_service_user_can_be_the_execution_user_of_its_gateways(self):
		user = create_service_user(f"runner-{frappe.generate_hash(length=6)}", "Channel Builder Service")["user"]
		_gateway(user).insert(ignore_permissions=True)  # raises when the role is not accepted

	def test_a_plain_user_still_cannot(self):
		email = f"plain-{frappe.generate_hash(length=6)}@example.com"
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "Plain", "send_welcome_email": 0}).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			_gateway(email).insert(ignore_permissions=True)
