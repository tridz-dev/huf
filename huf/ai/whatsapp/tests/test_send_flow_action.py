# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``whatsapp`` tool action ``send_flow`` (a form from a flow node) and direct-mode template sends, against the fake Graph API."""

from __future__ import annotations

import json

import frappe

from huf.ai.channels import wa_flows
from huf.ai.flow import engine
from huf.ai.tools import whatsapp as wa_tool
from huf.ai.whatsapp.tests.test_whatsapp_fake_graph import SENDER, FakeGraphCase


def _run(action, event="", **kwargs):
	with wa_tool.trusted_gateway(kwargs.get("gateway_name") or "", contact=SENDER, event=event):
		return json.loads(wa_tool.handle_action(action, **kwargs))


class TestSendFlowDirect(FakeGraphCase):
	MODE = "direct"

	def _flow(self, gateway, name="address_form", status="PUBLISHED", fid="900000000000555"):
		return frappe.get_doc(
			{"doctype": "WhatsApp Flow Cache", "gateway": gateway.name, "flow_id": fid, "flow_name": name, "status": status}
		).insert(ignore_permissions=True)

	def _flows_sent(self):
		return [m for m in self.server.sent if (m.get("interactive") or {}).get("type") == "flow"]

	def test_sends_a_signed_form_without_the_bridge(self):
		gw = self.direct_gateway
		self._flow(gw)
		event = self._inbound(gw).name
		out = _run("send_flow", event=event, gateway_name=gw.name, flow_name="address_form", cta="Add address", body="Where to?")
		self.assertTrue(out["success"], out)
		self.assertEqual(len(self._flows_sent()), 1)
		interactive = self._flows_sent()[0]["interactive"]
		self.assertEqual(interactive["body"]["text"], "Where to?")
		params = interactive["action"]["parameters"]
		self.assertEqual((params["flow_id"], params["flow_cta"]), ("900000000000555", "Add address"))
		verified = wa_flows.verify_flow_token(params["flow_token"], SENDER)
		self.assertEqual(verified["event"], event)
		self.assertIsNone(wa_flows.verify_flow_token(params["flow_token"], "15559999999"))

	def test_the_management_send_flow_works_in_direct_mode(self):
		"""``wa_flows.send_flow`` (the REST / agent tool path) used to answer ``no_account`` without a linked WhatsApp Account."""
		gw = self.direct_gateway
		self._flow(gw)
		self._inbound(gw)
		out = wa_flows.send_flow(gw.name, SENDER, "address_form", "Add address", body="Where to?")
		self.assertTrue(out["success"], out)
		self.assertTrue(out["message_id"])
		self.assertEqual(len(self._flows_sent()), 1)
		self.assertEqual(self._flows_sent()[0]["interactive"]["action"]["parameters"]["flow_cta"], "Add address")
		self.server.sent.clear()
		self.assertEqual(wa_flows.send_flow(gw.name, "15559990000", "address_form", "Open")["error"], "window_closed")
		self.assertEqual(self._flows_sent(), [])

	def test_unknown_unpublished_and_closed_window_are_refused_before_graph(self):
		gw = self.direct_gateway
		self._flow(gw, "draft_form", status="DRAFT")
		args = {"gateway_name": gw.name, "cta": "Open"}
		self._inbound(gw)
		self.assertEqual(_run("send_flow", flow_name="nope", **args)["error"], "flow_not_found")
		self.assertEqual(_run("send_flow", flow_name="draft_form", **args)["error"], "flow_not_sendable")
		self.assertEqual(_run("send_flow", gateway_name=gw.name, flow_name="draft_form")["error"], "invalid_params")
		self.assertEqual(self._flows_sent(), [])

	def test_no_open_window_is_refused(self):
		gw = self.direct_gateway
		self._flow(gw)
		out = _run("send_flow", gateway_name=gw.name, flow_name="address_form", cta="Open")
		self.assertEqual(out["error"], "proactive_send_not_permitted")
		self.assertEqual(self.server.requests, [])

	def test_form_data_must_be_an_object(self):
		gw = self.direct_gateway
		self._flow(gw)
		self._inbound(gw)
		out = _run("send_flow", gateway_name=gw.name, flow_name="address_form", cta="Open", flow_data="[1]")
		self.assertEqual(out["error"], "invalid_params")

	def test_a_template_goes_out_in_direct_mode(self):
		gw = self.direct_gateway
		self.server.add_template(
			"payment_reminder", "en", components=[{"type": "BODY", "text": "Hi {{1}}, {{2}} is due", "example": {"body_text": [["Maya", "AED 86.00"]]}}]
		)
		out = _run(
			"send_template", gateway_name=gw.name, template_name="payment_reminder", language_code="en",
			parameters=["Maya", "AED 86.00"],
		)
		self.assertTrue(out["success"], out)
		sent = self.server.sent[-1]
		self.assertEqual(sent["type"], "template")
		self.assertEqual(sent["template"]["name"], "payment_reminder")

	def test_a_flow_run_binds_the_event_of_its_own_gateway_event(self):
		gw = self.direct_gateway
		event = self._inbound(gw)
		flow_run = frappe._dict(name="FR-1", trigger_payload=json.dumps({"gateway_event": event.name}))
		frappe.db.set_value("Gateway Event", event.name, "flow_run", "FR-1", update_modified=False)
		with engine._bound_gateway(flow_run, "run-1"):
			self.assertEqual(wa_tool._trusted_event.get(), event.name)
			self.assertEqual(wa_tool._trusted_gateway.get(), gw.name)
		self.assertEqual(wa_tool._trusted_event.get(), "")
		other = frappe._dict(name="FR-2", trigger_payload=json.dumps({"gateway_event": event.name}))
		with engine._bound_gateway(other, "run-2"):
			self.assertEqual(wa_tool._trusted_event.get(), "")
