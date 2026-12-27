"""``send.message`` ``quick_replies`` (rest of Q-8): payloads for a template's quick-reply buttons, read from the run at delivery."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels.outbound import guard_steps, outbox, param_binder, quick_replies
from huf.ai.channels.tests.test_outbox import request, resolver
from huf.ai.channels.tests.test_outbox_params import FakeTransport, TestOutboxDeliversParams
from huf.ai.flow import engine
from huf.ai.flow.nodes import send
from huf.ai.flow.tests import test_flow_send_message as node_tests
from huf.ai.graph.executor import GraphContext

TEMPLATE = {
	"status": "APPROVED",
	"parameters": {
		"body": [],
		"header": None,
		"buttons": [
			{"index": 0, "sub_type": "quick_reply", "required": False, "label": "Pay now"},
			{"index": 1, "sub_type": "quick_reply", "required": False, "label": "Later"},
			{"index": 2, "sub_type": "url", "required": True, "label": "Invoice"},
		],
	},
}


class TestQuickReplyValues(IntegrationTestCase):
	def test_valid_maps_only(self):
		self.assertTrue(quick_replies.valid({"0": "a", 1: {"$from": "input.x"}}))
		for bad in ({}, {"10": "a"}, {"a": "x"}, {"-1": "x"}, ["a"], "a", {str(i % 10) + "x": "a" for i in range(2)}):
			self.assertFalse(quick_replies.valid(bad), bad)

	def test_resolve_reads_references_in_button_order_and_refuses_bad_values(self):
		ctx = GraphContext({"invoice": "INV-1038", "big": "x" * 257, "empty": ""})
		out = quick_replies.resolve({"1": "later", "0": {"$from": "input.invoice"}}, ctx.resolve)
		self.assertEqual(out, [
			{"index": 0, "sub_type": "quick_reply", "text": "INV-1038"},
			{"index": 1, "sub_type": "quick_reply", "text": "later"},
		])
		for bad in ({"$from": "input.big"}, {"$from": "input.empty"}, {"$from": "input.missing"}, True):
			with self.assertRaises(param_binder.ParamUnbound):
				quick_replies.resolve({"0": bad}, ctx.resolve)
		self.assertEqual(quick_replies.values({}, ctx.resolve), {})

	def test_each_index_must_be_a_quick_reply_button_of_the_template(self):
		self.assertIsNone(quick_replies.template_problem(TEMPLATE, {"0": "a", "1": "b"}))
		self.assertEqual(quick_replies.template_problem(TEMPLATE, {"2": "a"}), "template_params_invalid")
		self.assertEqual(quick_replies.template_problem(TEMPLATE, {"5": "a"}), "template_params_invalid")
		self.assertIsNone(quick_replies.template_problem(None, {"0": "a"}))  # the guard refuses an unknown template

	def test_config_needs_a_template_and_a_valid_map(self):
		base = {"gateway": "gw", "recipient": {"$from": "input.phone"}, "template": "reminder", "category": "service"}
		self.assertIsNone(send.config_problem({**base, "quick_replies": {"0": {"$from": "input.invoice"}}}))
		self.assertIn("Quick replies", send.config_problem({**base, "quick_replies": {"x": "a"}}))
		self.assertIn("Quick replies", send.config_problem({**base, "quick_replies": ["a"]}))
		text = {"gateway": "gw", "recipient": "x", "text": "hi", "category": "service", "quick_replies": {"0": "a"}}
		self.assertIn("Quick replies", send.config_problem(text))


class TestQuickReplySendStep(IntegrationTestCase):
	setUp = node_tests.TestSendMessageNode.setUp
	_record = node_tests.TestSendMessageNode._record
	run_node = node_tests.TestSendMessageNode.run_node

	def test_payloads_are_queued_as_references(self):
		ctx = GraphContext({"invoice": "INV-1038", "phone": "+919876543210"})
		with patch.object(engine, "_context_of", return_value=ctx), patch.object(guard_steps, "_load_template", return_value=TEMPLATE):
			result = self.run_node(recipient={"$from": "phone"}, quick_replies={"0": {"$from": "invoice"}})
		self.assertEqual(result["output"], {"status": "queued"})
		self.assertEqual(self.transport.call_args.args[0]["quick_replies"], {"0": {"$from": "invoice"}})
		self.assertNotIn("INV-1038", frappe.as_json(self.transport.call_args.args[0]))

	def test_a_wrong_button_or_unreadable_payload_blocks_before_the_guard(self):
		ctx = GraphContext({"phone": "+919876543210"})
		with patch.object(engine, "_context_of", return_value=ctx), patch.object(guard_steps, "_load_template", return_value=TEMPLATE):
			wrong = self.run_node(recipient={"$from": "phone"}, quick_replies={"2": "x"})
			unread = self.run_node(recipient={"$from": "phone"}, quick_replies={"0": {"$from": "missing"}})
		self.assertEqual(wrong["output"], {"status": "blocked", "reason": "template_params_invalid"})
		self.assertEqual(unread["output"], {"status": "blocked", "reason": "param_unbound"})
		self.assertEqual(self.requests, [])
		self.transport.assert_not_called()

	def test_no_quick_replies_leaves_the_request_unchanged(self):
		self.run_node()
		self.assertIsNone(self.transport.call_args.args[0]["quick_replies"])


class TestOutboxDeliversQuickReplies(IntegrationTestCase):
	setUp = TestOutboxDeliversParams.setUp
	_run = TestOutboxDeliversParams._run

	def test_payloads_are_read_from_the_run_at_delivery(self):
		refs = {"0": {"$from": "input.invoice"}}
		name = outbox.enqueue(request(token_names=[], quick_replies=refs, member_key=None, run_id=self._run().name), deliver_now=False)
		self.assertEqual(json.loads(frappe.db.get_value(outbox.DOCTYPE, name, "quick_replies")), refs)
		transport = FakeTransport()
		with patch("huf.ai.flow.engine._context_of", return_value=GraphContext({"invoice": "INV-1038"})):
			self.assertEqual(outbox.deliver(name, transport=transport, resolver=resolver), "Sent")
		self.assertEqual(transport.seen[0][1], {quick_replies.VALUES_KEY: [{"index": 0, "sub_type": "quick_reply", "text": "INV-1038"}]})

	def test_an_unreadable_payload_blocks_without_sending(self):
		name = outbox.enqueue(request(token_names=[], quick_replies={"0": {"$from": "input.gone"}}, member_key=None, run_id=self._run().name), deliver_now=False)
		transport = FakeTransport()
		with patch("huf.ai.flow.engine._context_of", return_value=GraphContext({})):
			self.assertEqual(outbox.deliver(name, transport=transport, resolver=resolver), "Blocked")
		self.assertEqual(transport.seen, [])
		self.assertEqual(frappe.db.get_value(outbox.DOCTYPE, name, "error_code"), "param_unbound")

	def test_the_transport_sends_them_after_the_required_buttons(self):
		row = frappe._dict(template="reminder", token_names=json.dumps(["__param0"]), header=None, gateway="gw", language=None,
			run_id="RUN-1", step_key="k1")
		qr = [{"index": 0, "sub_type": "quick_reply", "text": "pay:INV-1038"}]
		bridge = MagicMock(send_template=MagicMock(return_value={"message_id": "wamid.1"}))
		with (
			patch("huf.ai.gateway_adapters.whatsapp_bridge.send_template", bridge.send_template),
			patch.object(outbox.button_tokens, "required_buttons", return_value=[{"index": 2, "sub_type": "url", "required": True}]),
			patch.object(outbox, "template_is_named", return_value=False),
			patch.object(frappe.db, "get_value", return_value="acct"),
		):
			outbox._post(row, "+919876543210", None, {"__param0": "INV-1038", quick_replies.VALUES_KEY: qr})
		kwargs = bridge.send_template.call_args.kwargs
		self.assertEqual(kwargs["button_params"], [{"index": 2, "sub_type": "url", "text": "INV-1038"}, *qr])


from huf.ai.whatsapp.tests import test_whatsapp_fake_graph as fgc  # noqa: E402


class TestQuickReplyReachesGraph(fgc.FakeGraphCase):
	MODE = "bridge"

	def test_the_payload_is_posted_as_a_button_component(self):
		self._need_bridge()
		made = self._make_template(
			template_name="qr_pay", body="Invoice {{1}} is due", sample_values="INV-1", header_type=None, header=None,
			sample=None, footer=None, buttons=[{"type": "QUICK_REPLY", "text": "Pay now"}, {"type": "QUICK_REPLY", "text": "Later"}],
		)
		self.assertTrue(made["success"], made)
		self.server.approve("qr_pay")
		frappe.db.set_value("WhatsApp Templates", made["name"], "status", "APPROVED")
		row = frappe._dict(template=made["name"], token_names=json.dumps(["__param0"]), header=None, gateway=self.bridge_gateway.name,
			language=None, run_id=None, step_key="qr-k1")
		values = {"__param0": "INV-1038", quick_replies.VALUES_KEY: [{"index": 1, "sub_type": "quick_reply", "text": "later:INV-1038"}]}
		with patch.object(outbox, "template_is_named", return_value=False):
			outbox._post(row, fgc.SENDER, None, values)
		components = self.server.sent[-1]["template"]["components"]
		button = next(c for c in components if c.get("type") == "button")
		self.assertEqual(button, {"type": "button", "sub_type": "quick_reply", "index": "1",
			"parameters": [{"type": "payload", "payload": "later:INV-1038"}]})
