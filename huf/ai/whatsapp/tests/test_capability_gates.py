"""Capability gates for WhatsApp Flows, commerce, template sync, setup status, bindings and handoff release.

Each gate lets through an admin role, lets through the matching capability, and refuses a user with neither.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.api_support import require_gateway_admin_or
from huf.ai.channels import handoff_hooks, wa_flows
from huf.ai.channels.commerce import payments, templates_pack
from huf.ai.gateways import bindings_api
from huf.ai.whatsapp import management as mgmt

PLAIN_USER = "cap-gates-plain@example.com"


def _ensure_user(email: str) -> None:
	if not frappe.db.exists("User", email):
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "Gate", "send_welcome_email": 0}).insert(
			ignore_permissions=True
		)


def _caps(*granted: str):
	return patch("huf.permissions.has_capability", side_effect=lambda user, cap: cap in granted)


class TestCapabilityGates(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		_ensure_user(PLAIN_USER)

	def _as_plain(self):
		frappe.set_user(PLAIN_USER)

	def test_flows_gate(self):
		self._as_plain()
		with _caps():
			with self.assertRaises(frappe.PermissionError):
				wa_flows._require_flows_manage()
		for cap in ("whatsapp.flows.manage", "system.integrations.manage"):
			with _caps(cap):
				wa_flows._require_flows_manage()
		with _caps("whatsapp.commerce.manage", "whatsapp.templates.manage"):
			with self.assertRaises(frappe.PermissionError):
				wa_flows._require_flows_manage()
		frappe.set_user("Administrator")
		with _caps():
			wa_flows._require_flows_manage()

	def test_flow_methods_refuse_before_any_network(self):
		self._as_plain()
		resolve = MagicMock()
		calls = (
			lambda: wa_flows.list_wa_flows("gw"),
			lambda: wa_flows.create_wa_flow("gw", "f", '["OTHER"]'),
			lambda: wa_flows.publish_wa_flow("gw", "F1"),
			lambda: wa_flows.upload_wa_flow_json("gw", "F1", "{}"),
			lambda: wa_flows.get_wa_flow_validation("gw", "F1"),
		)
		with _caps(), patch.object(wa_flows.token_check, "resolve_credentials", resolve):
			for call in calls:
				with self.assertRaises(frappe.PermissionError):
					call()
		resolve.assert_not_called()

	def test_new_flow_endpoints_are_whitelisted_and_gated_by_capability(self):
		self.assertIn(wa_flows.upload_wa_flow_json, frappe.whitelisted)
		self.assertIn(wa_flows.get_wa_flow_validation, frappe.whitelisted)
		self._as_plain()
		creds = {"base": "https://graph.example/v21.0", "waba_id": "w", "token": "t"}
		resp = MagicMock(status_code=200)
		resp.json.return_value = {"success": True, "validation_errors": []}
		with (
			_caps("whatsapp.flows.manage"),
			patch.object(wa_flows.token_check, "resolve_credentials", return_value=creds),
			patch.object(wa_flows, "_graph_post", return_value=resp) as post,
		):
			out = wa_flows.upload_wa_flow_json("gw", "F1", "{}")
		self.assertEqual(out, {"success": True, "validation_errors": []})
		self.assertEqual(post.call_count, 1)

	def test_commerce_gate(self):
		self._as_plain()
		gate = lambda: require_gateway_admin_or("whatsapp.commerce.manage")  # noqa: E731
		with _caps():
			with self.assertRaises(frappe.PermissionError):
				gate()
		for cap in ("whatsapp.commerce.manage", "system.integrations.manage"):
			with _caps(cap):
				gate()
		with _caps("whatsapp.flows.manage"):
			with self.assertRaises(frappe.PermissionError):
				gate()

	def test_commerce_endpoints_refuse_a_user_with_neither(self):
		self._as_plain()
		with _caps():
			with self.assertRaises(frappe.PermissionError):
				payments.create_order_payment_link("ORD-1")
			with self.assertRaises(frappe.PermissionError):
				templates_pack.submit_templates_pack("gw")
		with _caps("whatsapp.commerce.manage"):  # past the gate: the missing gateway is reported, not a permission error
			self.assertEqual(templates_pack.submit_templates_pack("gw"), {"success": False, "error": "not_found"})

	def test_integrations_gate_covers_setup_status_token_and_template_sync(self):
		self._as_plain()
		calls = (
			lambda: mgmt.get_setup_status("gw"),
			lambda: mgmt.check_token("gw"),
			lambda: mgmt.sync_templates(account="ACC"),
			lambda: mgmt.delete_template(name="t"),
		)
		with _caps(), patch.object(mgmt.bridge, "is_available", return_value=True):
			for call in calls:
				with self.assertRaises(frappe.PermissionError):
					call()
		with _caps("system.integrations.manage"), patch.object(mgmt.bridge, "is_available", return_value=False):
			self.assertEqual(mgmt.sync_templates(account="ACC")["error"], "bridge_unavailable")
			self.assertEqual(mgmt.delete_template(name="t")["error"], "bridge_unavailable")
			self.assertFalse(mgmt.get_setup_status().get("connector_available"))
		frappe.set_user("Administrator")
		with _caps(), patch.object(mgmt.bridge, "is_available", return_value=False):
			self.assertEqual(mgmt.sync_templates(account="ACC")["error"], "bridge_unavailable")

	def test_bindings_access_by_capability_and_system_manager(self):
		self._as_plain()
		with _caps(), patch.object(frappe, "has_permission", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				bindings_api._require_gateway_access("gw", "write")
		with _caps("system.integrations.manage"), patch.object(frappe, "has_permission", return_value=False):
			bindings_api._require_gateway_access("gw", "write")
		frappe.set_user("Administrator")
		with _caps():
			bindings_api._require_gateway_access("gw", "write")

	def test_release_conversation_allows_integrations_manager_without_doctype_write(self):
		self._as_plain()
		doc = MagicMock(spec=["name", "check_permission"])
		doc.name = "CONV-1"
		doc.check_permission.side_effect = frappe.PermissionError
		with patch.object(frappe, "get_doc", return_value=doc), patch(
			"huf.ai.flow.nodes.handoff.release_handoff", return_value=["run-1"]
		) as release:
			with _caps():
				with self.assertRaises(frappe.PermissionError):
					handoff_hooks.release_conversation("CONV-1")
			release.assert_not_called()
			with _caps("system.integrations.manage"):
				self.assertEqual(handoff_hooks.release_conversation("CONV-1"), ["run-1"])
