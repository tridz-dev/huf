"""``send.message`` parameters: template values read from the run at delivery, never from a token provider."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels.outbound import outbox, param_binder, token_binder
from huf.ai.channels.tests.test_outbox import resolver, request
from huf.ai.flow import engine
from huf.ai.flow.nodes import send
from huf.ai.graph.executor import GraphContext


class FakeTransport:
	def __init__(self):
		self.seen = []

	def __call__(self, row, recipient, text, values):
		self.seen.append((json.loads(row.token_names), dict(values)))
		return {"message_id": "wamid." + row.step_key}


class TestParamBinder(IntegrationTestCase):
	def test_names_and_split(self):
		self.assertEqual(param_binder.names_for(2), ["__param0", "__param1"])
		self.assertEqual(param_binder.split_names(["1", "__param0", "2"]), (["1", "2"], ["__param0"]))

	def test_resolve_reads_literals_and_references_and_refuses_empty_or_structured(self):
		ctx = GraphContext({"customer": "Maya", "total": 86.5, "empty": "", "rows": [1]})
		values = param_binder.resolve(["Hello", {"$from": "input.customer"}, {"$from": "input.total"}], ctx.resolve)
		self.assertEqual(values, {"__param0": "Hello", "__param1": "Maya", "__param2": "86.5"})
		for bad in ({"$from": "input.empty"}, {"$from": "input.rows"}, {"$from": "input.missing"}, True):
			with self.assertRaises(param_binder.ParamUnbound):
				param_binder.resolve([bad], ctx.resolve)


class TestNamedParameters(IntegrationTestCase):
	"""Q-55: ``parameters`` as ``{name: value}`` fills a NAMED template."""

	def test_named_slots_resolve_and_map_back_to_template_names(self):
		refs = {"first_name": {"$from": "input.customer"}, "amount": "AED 86.00"}
		slots = param_binder.names_for(refs)
		self.assertEqual(slots, ["__param:first_name", "__param:amount"])
		self.assertEqual(param_binder.split_names(["1", *slots]), (["1"], slots))
		values = param_binder.resolve(refs, GraphContext({"customer": "Maya"}).resolve)
		self.assertEqual(values, {"__param:first_name": "Maya", "__param:amount": "AED 86.00"})
		self.assertEqual(send._body_params(slots, values, named=True), {"first_name": "Maya", "amount": "AED 86.00"})
		self.assertEqual(send._body_params(["__param0"], {"__param0": "x"}, named=True), {"__param0": "x"})  # unchanged shape

	def test_config_accepts_a_map_of_valid_names_only(self):
		base = TestSendConfig.CONFIG
		self.assertIsNone(send.config_problem({**base, "parameters": {"first_name": "x", "_n2": {"$from": "input.a"}}}))
		for bad in ({"First": "x"}, {"1abc": "x"}, {"a-b": "x"}, {f"p{i}": "x" for i in range(21)}):
			self.assertIn("Parameters", send.config_problem({**base, "parameters": bad}), bad)

	def test_the_outbox_keeps_the_names_and_delivers_named_values(self):
		run = TestOutboxDeliversParams._run(self)
		refs = {"first_name": {"$from": "input.customer"}}
		with patch.object(frappe.db, "commit"), patch.object(outbox, "_blocked_now", return_value=None):
			name = outbox.enqueue(request(token_names=param_binder.names_for(refs), param_refs=refs, member_key=None, run_id=run.name), deliver_now=False)
			self.assertEqual(json.loads(frappe.db.get_value(outbox.DOCTYPE, name, "param_refs")), refs)
			transport = FakeTransport()
			with patch("huf.ai.flow.engine._context_of", return_value=GraphContext({"customer": "Maya"})):
				self.assertEqual(outbox.deliver(name, transport=transport, resolver=resolver), "Sent")
		self.assertEqual(transport.seen[0], (["__param:first_name"], {"__param:first_name": "Maya"}))
		frappe.db.rollback()


class TestSendConfig(IntegrationTestCase):
	CONFIG = {"gateway": "gw", "recipient": {"$from": "input.phone"}, "template": "reminder", "category": "service"}

	def test_parameters_need_a_template_and_a_list(self):
		self.assertIsNone(send.config_problem({**self.CONFIG, "parameters": [{"$from": "input.name"}]}))
		self.assertIn("Parameters", send.config_problem({**self.CONFIG, "parameters": "x"}))
		self.assertIn("Parameters", send.config_problem({**self.CONFIG, "parameters": ["a"] * 21}))
		text_only = {"gateway": "gw", "recipient": "x", "text": "hi", "category": "service", "parameters": ["a"]}
		self.assertIn("Parameters", send.config_problem(text_only))


class TestOutboxDeliversParams(IntegrationTestCase):
	def setUp(self):
		patch.object(frappe.db, "commit").start()
		patch.object(outbox, "_blocked_now", return_value=None).start()
		self.addCleanup(patch.stopall)
		self.addCleanup(frappe.db.rollback)

	def _run(self):
		run = frappe.get_doc({"doctype": "Agent Flow Run", "flow_id": "_param-flow", "status": "Running", "trigger_type": "Manual"})
		run.flags.ignore_mandatory = True
		run.flags.ignore_links = True
		return run.insert(ignore_permissions=True)

	def _queue(self, refs, **over):
		over.setdefault("run_id", self._run().name)
		return outbox.enqueue(request(token_names=param_binder.names_for(len(refs)), param_refs=refs, member_key=None, **over), deliver_now=False)

	def test_values_come_from_the_run_context_at_delivery(self):
		name = self._queue([{"$from": "input.customer"}, "AED 86.00"])
		self.assertEqual(json.loads(frappe.db.get_value(outbox.DOCTYPE, name, "param_refs")), [{"$from": "input.customer"}, "AED 86.00"])
		ctx = GraphContext({"customer": "Maya"})
		transport = FakeTransport()
		with patch("huf.ai.flow.engine._context_of", return_value=ctx):
			status = outbox.deliver(name, transport=transport, resolver=resolver)
		self.assertEqual(status, "Sent", frappe.db.get_value(outbox.DOCTYPE, name, "error_code"))
		slots, values = transport.seen[0]
		self.assertEqual(slots, ["__param0", "__param1"])
		self.assertEqual(values, {"__param0": "Maya", "__param1": "AED 86.00"})

	def test_an_unreadable_value_blocks_without_sending(self):
		name = self._queue([{"$from": "input.missing"}])
		transport = FakeTransport()
		with patch.object(outbox, "_param_values", side_effect=param_binder.ParamUnbound("__param0")):
			status = outbox.deliver(name, transport=transport, resolver=resolver)
		self.assertEqual(status, "Blocked")
		self.assertEqual(transport.seen, [])
		self.assertEqual(frappe.db.get_value(outbox.DOCTYPE, name, "error_code"), "param_unbound")

	def test_provider_tokens_and_parameters_share_one_slot_list(self):
		name = outbox.enqueue(request(token_names=["1", "__param0"], param_refs=["tail"]), deliver_now=False)
		transport = FakeTransport()
		with patch.object(token_binder, "bind", return_value={"1": "head"}), patch.object(outbox, "_param_values", return_value={"__param0": "tail"}):
			self.assertEqual(outbox.deliver(name, transport=transport, resolver=resolver), "Sent")
		self.assertEqual(transport.seen[0], (["1", "__param0"], {"1": "head", "__param0": "tail"}))
