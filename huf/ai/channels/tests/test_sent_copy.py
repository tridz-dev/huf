# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""A sandbox gateway keeps the text of what it sent, so get_conversation shows both sides (Q-26); a live gateway keeps nothing."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels import api
from huf.ai.channels.sent_copy import log as sent_log
from huf.ai.gateway_adapters.whatsapp_parts import sent_copy
from huf.ai.channels.tests._support import make_gateway_conversation
from huf.ai.flow.tool_executor import tool_run_context
from huf.ai.tools.invocation import RunContext

SANDBOX = "huf.ai.gateway_adapters.whatsapp_parts.sandbox_graph.is_sandbox_graph_url"
RECORD = sent_copy.keep
URL = "http://127.0.0.1:8615/v21.0"


def _text(to, body):
	return {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": body}}


class TestSentLog(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.gw, self.conv = make_gateway_conversation("15550009999")

	def test_text_of_reads_each_payload_shape(self):
		self.assertEqual(sent_log.text_of(_text("1", "hi")), ("text", "hi"))
		interactive = {"type": "interactive", "interactive": {"type": "button", "body": {"text": "Pick one"}, "footer": {"text": "Thanks"}}}
		self.assertEqual(sent_log.text_of(interactive), ("interactive:button", "Pick one\nThanks"))
		self.assertEqual(sent_log.text_of({"type": "template", "template": {"name": "order_update"}}), ("template", "[template] order_update"))
		self.assertEqual(sent_log.text_of({"type": "image", "image": {"caption": "Look"}}), ("image", "Look"))
		self.assertEqual(sent_log.text_of({"type": "document", "document": {}}), ("document", "[document]"))
		self.assertEqual(sent_log.text_of(None), ("", ""))

	def test_a_sandbox_send_is_kept_with_its_conversation_and_step(self):
		with patch(SANDBOX, return_value=True), tool_run_context(RunContext(extra={"flow_run": "run-1", "flow_node_id": "greet"})):
			sent_copy.keep(self.gw.name, URL, _text("15550009999", "Your order is ready"), "wamid.FLOW1")
		row = frappe.get_doc("Channel Sent Message", {"provider_message_id": "wamid.FLOW1"})
		self.assertEqual((row.conversation, row.text, row.run_id, row.node_id), (self.conv.name, "Your order is ready", "run-1", "greet"))
		self.assertNotIn("15550009999", json.dumps(row.as_dict(), default=str))  # a link, never the number

	def test_a_live_gateway_keeps_nothing(self):
		with patch(SANDBOX, return_value=False):
			sent_copy.keep(self.gw.name, "https://graph.facebook.com/v21.0", _text("15550009999", "private"), "wamid.LIVE")
		self.assertFalse(frappe.db.exists("Channel Sent Message", {"provider_message_id": "wamid.LIVE"}))

	def test_a_failure_to_log_never_raises(self):
		with patch(SANDBOX, return_value=True), patch.object(frappe, "get_doc", side_effect=RuntimeError("db")):
			sent_copy.keep(self.gw.name, URL, _text("1", "x"), "wamid.X")

	def test_get_conversation_shows_outbound_text_for_replies_and_flow_sends(self):
		ev = frappe.get_doc({"doctype": "Gateway Event", "gateway": self.gw.name, "idempotency_key": "k-" + self.conv.name, "provider_event_id": "wamid.IN",
			"status": "Succeeded", "sender_id": "15550009999", "message_text": "hi", "reply_message_id": "wamid.REPLY", "channel_conversation": self.conv.name})
		ev.flags.ignore_links = True
		ev.insert(ignore_permissions=True)
		with patch(SANDBOX, return_value=True):
			sent_copy.keep(self.gw.name, URL, _text("15550009999", "Hello, how can I help?"), "wamid.REPLY")
			with tool_run_context(RunContext(extra={"flow_run": "run-2", "flow_node_id": "menu"})):
				sent_copy.keep(self.gw.name, URL, _text("15550009999", "Here is the menu"), "wamid.MENU")
		out = api.get_conversation(self.conv.name)["messages"]
		self.assertEqual([(m["direction"], m["text"]) for m in out], [("in", "hi"), ("out", "Hello, how can I help?"), ("out", "Here is the menu")])
		self.assertEqual((out[2]["sent_by"], out[2]["flow_run"], out[2]["node_id"]), ("flow", "run-2", "menu"))

	def test_an_agent_reply_without_a_copy_falls_back_to_the_runs_answer(self):
		ev = frappe.get_doc({"doctype": "Gateway Event", "gateway": self.gw.name, "idempotency_key": "k2-" + self.conv.name, "provider_event_id": "wamid.IN2",
			"status": "Succeeded", "sender_id": "15550009999", "message_text": "hi", "reply_message_id": "wamid.R2", "agent_run": "run-x", "channel_conversation": self.conv.name})
		ev.flags.ignore_links = True
		ev.insert(ignore_permissions=True)
		with patch("huf.ai.channels.api._run_responses", return_value={"run-x": "The agent said this"}):
			out = api.get_conversation(self.conv.name)["messages"]
		self.assertEqual(out[1]["text"], "The agent said this")

	def test_purge_deletes_only_old_rows(self):
		with patch(SANDBOX, return_value=True):
			sent_copy.keep(self.gw.name, URL, _text("15550009999", "old"), "wamid.OLD")
			sent_copy.keep(self.gw.name, URL, _text("15550009999", "new"), "wamid.NEW")
		frappe.db.set_value("Channel Sent Message", {"provider_message_id": "wamid.OLD"}, "creation", frappe.utils.add_days(frappe.utils.now_datetime(), -30), update_modified=False)
		self.assertEqual(sent_log.purge_expired(), 1)
		self.assertTrue(frappe.db.exists("Channel Sent Message", {"provider_message_id": "wamid.NEW"}))

	def test_a_tool_send_through_run_in_step_is_kept(self):
		from huf.ai.gateway_adapters.whatsapp_parts import send_ref

		def action():
			send_ref.apply(_text("15550009999", "From the tool"))
			return json.dumps({"success": True, "data": {"message_id": "wamid.TOOL"}})

		with patch(SANDBOX, return_value=True), patch("huf.ai.tools.whatsapp._graph_root", return_value=URL):
			send_ref.run_in_step(action, self.gw.name)
		self.assertEqual(frappe.db.get_value("Channel Sent Message", {"provider_message_id": "wamid.TOOL"}, "text"), "From the tool")
		with patch(SANDBOX, return_value=True), patch("huf.ai.tools.whatsapp._graph_root", return_value=URL):
			send_ref.run_in_step(lambda: json.dumps({"success": True, "data": {"message_id": "wamid.NOPOST"}}), self.gw.name)  # posted nothing
		self.assertFalse(frappe.db.exists("Channel Sent Message", {"provider_message_id": "wamid.NOPOST"}))
