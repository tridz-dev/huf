"""Reset one customer's session on a gateway: runs, member row, saved flow data, 24h window, table rows."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from huf.ai.channels import conversation as conv
from huf.ai.channels.reset import session as session_reset
from huf.ai.flow import state as flow_state
from huf.ai.flow.runs import member
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.channel_session import handlers as channel_session
from huf.api.v1.errors import AuthorizationError

CUSTOMER, OTHER = "971500000777", "971500000888"
TABLE = "Reset Bookings"
DOCTYPE = f"HF {TABLE}"


def _gateway():
	creds = [
		{"key": "phone_number_id", "value": "555" + str(int(frappe.generate_hash(length=7), 16) % 10**8).zfill(8)},
		{"key": "access_token", "value": "tok"}, {"key": "webhook_verify_token", "value": "v"}, {"key": "app_secret", "value": "s"},
	]
	settings = frappe.get_doc({"doctype": "Integration Settings", "service": "whatsapp", "credentials": creds}).insert(ignore_permissions=True)
	return frappe.get_doc({
		"doctype": "Gateway", "gateway_name": f"Reset {frappe.generate_hash(length=6)}", "provider": "WhatsApp", "is_enabled": 1,
		"integration_settings": settings.name, "execution_user": "Administrator", "direct_policy": "Allow list",
	}).insert(ignore_permissions=True)


class TestSessionReset(IntegrationTestCase):
	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for reg in frappe.get_all("Huf Data Table", filters={"table_name": TABLE}, fields=["name", "doctype_name"]):
			if frappe.db.exists("DocType", reg.doctype_name):
				frappe.delete_doc("DocType", reg.doctype_name, force=True, ignore_permissions=True)
			frappe.delete_doc("Huf Data Table", reg.name, force=True, ignore_permissions=True)
		frappe.db.sql_ddl(f"drop table if exists `tab{DOCTYPE}`")  # deleting a custom DocType in a test keeps its table
		frappe.db.commit()
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.gw = _gateway()
		defn = {"entry": "t", "nodes": [{"id": "t", "type": "trigger.whatsapp", "config": {"gateway": self.gw.name}}]}
		self.flow = frappe.get_doc({
			"doctype": "Flow Definition", "flow_id": f"_test-reset-{frappe.generate_hash(length=8)}", "flow_name": "Reset flow",
			"status": "Draft", "definition_json": json.dumps(defn),
		})
		self.flow.flags.ignore_validate = True
		self.flow.insert(ignore_permissions=True)
		self.fid = self.flow.name
		for who in (CUSTOMER, OTHER):
			flow_state.set_state(self.fid, f"session:{who}", {"step": "menu"})
			member.upsert_member(self.fid, who)
		self.conversation = conv.get_or_create_conversation(self.gw.name, CUSTOMER)
		conv.touch_inbound(self.conversation)

	def _reset(self, contact=CUSTOMER, **body):
		frappe.local.form_dict = frappe._dict(body)
		ctx = RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION)
		with patch("huf.ai.gateway_adapters.whatsapp.WhatsAppGatewayAdapter.is_sandbox", return_value=True):
			return channel_session.handle_reset_contact(ctx, self.gw.name, contact)

	def test_flows_of_a_gateway_are_found_through_their_chat_trigger(self):
		self.assertEqual(session_reset.gateway_flows(self.gw.name), [self.fid])

	def test_reset_clears_one_contact_and_leaves_the_others(self):
		out = self._reset()
		self.assertEqual((out["flows"], out["members_removed"], out["flow_state_removed"], out["conversations"]), ([self.fid], 1, 1, 1))
		self.assertFalse(flow_state.get_state(self.fid, f"session:{CUSTOMER}")[0])
		self.assertTrue(flow_state.get_state(self.fid, f"session:{OTHER}")[0])
		self.assertFalse(frappe.db.exists("Flow Member State", member.member_name(self.fid, CUSTOMER)))
		self.assertTrue(frappe.db.exists("Flow Member State", member.member_name(self.fid, OTHER)))
		self.assertFalse(conv.is_within_24h(frappe.get_doc("Channel Conversation", self.conversation.name)))

	def test_a_phone_number_may_be_written_with_plus_and_spaces(self):
		out = self._reset("+971 50 000 0777")
		self.assertEqual(out["members_removed"], 1)

	def test_exact_state_keys_replace_the_contains_match(self):
		flow_state.set_state(self.fid, "other-key", 1)
		out = self._reset(state_keys=["other-key"])
		self.assertEqual(out["flow_state_removed"], 1)
		self.assertTrue(flow_state.get_state(self.fid, f"session:{CUSTOMER}")[0])

	def test_unfinished_runs_of_the_contact_are_cancelled(self):
		run = frappe.get_doc({"doctype": "Agent Flow Run", "flow_definition": self.fid, "flow_id": self.fid, "status": "Waiting User",
			"trigger_type": "Gateway", "member_key": CUSTOMER}).insert(ignore_permissions=True)
		self._reset()
		self.assertEqual(frappe.db.get_value("Agent Flow Run", run.name, "status"), "Cancelled")

	def test_close_mode_closes_the_conversation(self):
		self._reset(conversation="close")
		self.assertEqual(frappe.db.get_value("Channel Conversation", self.conversation.name, "status"), "closed")

	def test_table_rows_by_contact_field(self):
		table = TABLE
		from huf.huf.doctype.huf_data_table import api as table_api

		if not frappe.db.exists("Huf Data Table", {"table_name": table}):
			table_api.create_data_table(table, fields=[{"fieldname": "phone", "label": "Phone", "fieldtype": "Data"}])
		doctype = frappe.db.get_value("Huf Data Table", {"table_name": table}, "doctype_name")
		for who in (CUSTOMER, OTHER):
			frappe.get_doc({"doctype": doctype, "phone": who}).insert(ignore_permissions=True)
		out = self._reset(tables=[{"table": table, "field": "phone"}])
		self.assertEqual(out["table_rows_removed"], {table: 1})
		self.assertEqual(frappe.db.count(doctype, {"phone": OTHER}), 1)
		with self.assertRaises(Exception):
			self._reset(tables=[{"table": table, "field": "nope"}])

	def test_a_live_gateway_needs_allow_live(self):
		frappe.local.form_dict = frappe._dict()
		ctx = RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION)
		with self.assertRaises(AuthorizationError):
			channel_session.handle_reset_contact(ctx, self.gw.name, CUSTOMER)  # no graph_api_url credential: a live gateway
		self.assertTrue(flow_state.get_state(self.fid, f"session:{CUSTOMER}")[0])
		frappe.local.form_dict = frappe._dict({"allow_live": True})
		self.assertEqual(channel_session.handle_reset_contact(ctx, self.gw.name, CUSTOMER)["members_removed"], 1)

	def test_a_gateway_on_an_allowlisted_graph_host_is_a_sandbox_gateway(self):
		settings = frappe.get_doc("Integration Settings", self.gw.integration_settings)
		settings.append("credentials", {"key": "graph_api_url", "value": "http://127.0.0.1:8699"})
		settings.save(ignore_permissions=True)
		self.assertFalse(session_reset._is_sandbox(self.gw.name))
		with patch.dict(frappe.conf, {"whatsapp_sandbox_graph_hosts": ["127.0.0.1:8699"]}):
			self.assertTrue(session_reset._is_sandbox(self.gw.name))
			frappe.local.form_dict = frappe._dict()
			ctx = RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION)
			self.assertEqual(channel_session.handle_reset_contact(ctx, self.gw.name, CUSTOMER)["members_removed"], 1)

	def test_the_scope_is_required_and_a_bare_user_is_refused(self):
		frappe.local.form_dict = frappe._dict()
		with self.assertRaises(AuthorizationError):
			channel_session.handle_reset_contact(
				RequestContext(user="Administrator", auth_mode=AuthMode.API_KEY, credential_scopes=frozenset({"channels:reply"})), self.gw.name, CUSTOMER)
