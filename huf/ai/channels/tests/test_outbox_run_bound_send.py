# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""B4: the outbox sends as an app-only run user, inside ``run_bound_send`` and only for a row bound to its run."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels.outbound import outbox
from huf.ai.gateway_adapters import whatsapp_bridge as bridge

GATEWAY = "b4-gateway"
USER = "b4.service@example.com"
PHONE = "+15550001111"


def _run(nodes) -> str:
	pinned = json.dumps({"fingerprint": "f", "graph": {"nodes": nodes}})
	doc = frappe.get_doc(
		{
			"doctype": "Agent Flow Run",
			"flow_id": "_b4-flow",
			"status": "Running",
			"trigger_type": "Manual",
			"pinned_definition": pinned,
		}
	)
	doc.flags.ignore_links = doc.flags.ignore_mandatory = True
	return doc.insert(ignore_permissions=True).name


def _node(gateway=GATEWAY, ntype="send.message"):
	return {"id": "send1", "type": ntype, "config": {"gateway": gateway}}


def _row(run_id, node_id="send1"):
	return SimpleNamespace(
		channel="whatsapp",
		gateway=GATEWAY,
		template="hello_tpl",
		token_names="[]",
		header=None,  # noqa: S106
		language=None,
		run_id=run_id,
		node_id=node_id,
		step_key="sk-b4",
	)


class TestOutboxRunBoundSend(IntegrationTestCase):
	def setUp(self):
		if not frappe.db.exists("User", USER):  # no Frappe role: like journey.send@
			frappe.get_doc(
				{"doctype": "User", "email": USER, "first_name": "B4", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		self.posts: list = []
		stubs = [
			patch("huf.ai.whatsapp.management._send_authority", return_value=None),
			patch("huf.ai.flow.nodes.send.channel_of", return_value="whatsapp"),
			patch.object(bridge, "_account_or_error", return_value={}),
			patch.object(bridge, "_refuse_if_disconnected"),
			patch.object(bridge, "_template_row", return_value=None),
			patch.object(bridge.policy, "enforce_template"),
			patch.object(bridge.policy, "note_template_sent"),
			patch.object(bridge, "_pre_send"),
			patch.object(bridge, "_graph_post", side_effect=self._post),
			patch.object(bridge, "_mirror_template_send", return_value={"message_id": "wamid.b4"}),
			patch.object(outbox, "template_is_named", return_value=False),
		]
		for stub in stubs:
			stub.start()
		self.addCleanup(patch.stopall)
		self.addCleanup(frappe.set_user, "Administrator")
		self.run_id = _run([_node()])
		frappe.set_user(USER)

	def _post(self, *args, **kwargs):
		self.posts.append(args)
		return {"wamid": "wamid.b4", "message_status": None}

	def test_service_user_sends_a_bound_row(self):
		self.assertFalse(frappe.has_permission("WhatsApp Message", "create"))
		outbox.whatsapp_transport(_row(self.run_id), PHONE, None, {})
		self.assertEqual(len(self.posts), 1)
		self.assertFalse(bridge._run_bound.get())

	def test_direct_send_without_binding_is_refused_and_scope_does_not_leak(self):
		outbox.whatsapp_transport(_row(self.run_id), PHONE, None, {})
		self.assertRaises(
			frappe.PermissionError, bridge.send_template, "acct", PHONE, "hello_tpl", [], [], force_graph=True
		)
		self.assertEqual(len(self.posts), 1)  # only the bound send

	def test_forged_rows_are_refused_with_no_post(self):
		other_gateway = _run([_node(gateway="other-gateway")])
		not_a_send = _run([_node(ntype="wait")])
		for row in (
			_row(self.run_id, node_id="missing"),
			_row(other_gateway),
			_row(not_a_send),
			_row("no-such-run"),
			_row(None),
		):
			self.assertRaises(frappe.PermissionError, outbox.whatsapp_transport, row, PHONE, None, {})
		self.assertEqual(self.posts, [])
		self.assertFalse(bridge._run_bound.get())

	def test_no_gateway_write_is_refused_before_the_scope_opens(self):
		with patch("huf.ai.whatsapp.management._send_authority", return_value="no_gateway_write"):
			self.assertRaises(
				frappe.PermissionError, outbox.whatsapp_transport, _row(self.run_id), PHONE, None, {}
			)
		self.assertEqual(self.posts, [])
		self.assertFalse(bridge._run_bound.get())
