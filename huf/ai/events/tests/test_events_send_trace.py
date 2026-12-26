"""A flow step's send is remembered, so the delivery statuses of its message name the run and the node."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.events import producers, send_trace
from huf.ai.events.tests.test_events_outbox import _ctx
from huf.api.v1.events import handlers as endpoint
from huf.ai.flow.tool_executor import tool_run_context
from huf.ai.gateway_adapters.whatsapp_parts import send_ref
from huf.ai.tools.invocation import RunContext


class TestSendTrace(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Huf Event")
		frappe.local.form_dict = frappe._dict()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(lambda: setattr(frappe.local, "form_dict", frappe._dict()))

	def _list(self, **form):
		frappe.local.form_dict = frappe._dict(form)
		return endpoint.handle_list_events(_ctx())

	def test_wamid_of_reads_both_result_shapes(self):
		self.assertEqual(send_trace.wamid_of(json.dumps({"success": True, "data": {"message_id": "wamid.A"}})), "wamid.A")
		self.assertEqual(send_trace.wamid_of(json.dumps({"success": True, "data": {"messages": [{"id": "wamid.B"}]}})), "wamid.B")
		self.assertIsNone(send_trace.wamid_of("not json"))
		self.assertIsNone(send_trace.wamid_of(json.dumps({"success": False})))

	def test_statuses_of_a_flow_step_send_name_the_run_and_node(self):
		run = frappe.get_doc({"doctype": "Agent Flow Run", "flow_id": "_trace-flow", "status": "Running", "trigger_type": "Manual"})
		run.flags.ignore_mandatory = True
		run.flags.ignore_links = True
		run.insert(ignore_permissions=True)
		reply = json.dumps({"success": True, "data": {"message_id": "wamid.TRACE"}})
		with tool_run_context(RunContext(extra={"flow_run": run.name, "flow_node_id": "menu_send"})):
			out = send_ref.run_in_step(lambda: reply, "g1")
		self.assertEqual(out, reply)
		for status in ("sent", "delivered"):
			producers.on_delivery_status(gateway="g1", provider_message_id="wamid.TRACE", status=status)
		items = self._list(types="message.status_changed")["items"]
		self.assertEqual([i["data"]["node_id"] for i in items], ["menu_send", "menu_send"])
		self.assertEqual({i["correlation"]["run_id"] for i in items}, {run.name})
		self.assertEqual({i["flow"] for i in items}, {"_trace-flow"})

	def test_an_agent_or_unknown_send_stays_without_a_run(self):
		producers.on_delivery_status(gateway="g1", provider_message_id="wamid.OTHER", status="sent")
		item = self._list(types="message.status_changed")["items"][0]
		self.assertNotIn("node_id", item["data"])
		self.assertIsNone(item["correlation"]["run_id"])
		with patch.object(send_trace, "remember") as remember:
			send_ref.run_in_step(lambda: json.dumps({"success": True, "data": {"message_id": "wamid.Z"}}), "g1")  # no flow step
		remember.assert_not_called()

