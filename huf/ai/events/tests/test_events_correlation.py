# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Events name the conversation (Q-25), skip a deleted subject (Q-27) and report an unclear router (Q-31); ids only."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.events import emit as emit_mod
from huf.ai.events import feed, producers
from huf.ai.events.access import Viewer
from huf.ai.events.tests.test_events_outbox import _ctx, _types
from huf.ai.flow.engine_parts import router_llm
from huf.api.v1.events import handlers as endpoint

NOBODY = "evt-corr-nobody@example.com"
OPTIONS = [{"label": "Order", "node_id": "order"}, {"label": "Help", "node_id": "help"}]


def _run(**kw):
	base = {"name": "evt-run-c1", "flow_id": "evt-flow-c", "status": "Running", "gateway_event": "GE-1", "trigger_payload": json.dumps({"gateway": "evt-gw-c", "text": "hello there"})}
	return frappe._dict({**base, **kw})


class TestEventsCorrelation(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Huf Event")
		frappe.local.form_dict = frappe._dict()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(lambda: setattr(frappe.local, "form_dict", frappe._dict()))

	def _list(self, **form):
		frappe.local.form_dict = frappe._dict(form)
		return endpoint.handle_list_events(_ctx())["items"]

	def test_flow_run_events_carry_the_conversation_and_gateway_event(self):
		with patch.object(frappe.db, "get_value", return_value="CONV-77"):
			producers.on_flow_event(_run(), "flow_node_start", {"node_id": "t", "node_type": "trigger.whatsapp"})
		item = self._list(types="flow_run.*")[0]
		self.assertEqual(item["correlation"], {"run_id": "evt-run-c1", "operation_id": None, "gateway_event": "GE-1", "conversation": "CONV-77"})
		self.assertNotIn("conversation", item["data"])
		self.assertNotIn("hello", json.dumps(item))  # ids only, never the message

	def test_a_chat_run_names_its_gateway_event_in_the_trigger_payload(self):
		run = _run(gateway_event=None, trigger_payload=json.dumps({"gateway": "evt-gw-c", "gateway_event": "GE-9", "text": "hello there"}))
		with patch.object(frappe.db, "get_value", return_value="CONV-5"):
			self.assertEqual(producers._run_refs(run), {"gateway_event": "GE-9", "conversation": "CONV-5"})
		self.assertEqual(producers._run_refs(_run(gateway_event=None, trigger_payload="not json")), {})
		self.assertEqual(producers._run_refs(_run(gateway_event=None, trigger_payload={"gateway_event": "GE-2"}))["gateway_event"], "GE-2")

	def test_a_run_without_a_gateway_event_has_no_extra_ids(self):
		producers.on_flow_event(_run(gateway_event=None), "flow_completed", {"node_id": "end"})
		item = self._list(types="flow_run.completed")[0]
		self.assertEqual(set(item["correlation"]), {"run_id", "operation_id"})

	def test_a_deleted_flow_does_not_fail_the_page_for_a_plain_user(self):
		if not frappe.db.exists("User", NOBODY):
			frappe.get_doc({"doctype": "User", "email": NOBODY, "first_name": "Nobody", "send_welcome_email": 0}).insert(ignore_permissions=True)
			self.addCleanup(lambda: frappe.delete_doc("User", NOBODY, force=True, ignore_permissions=True))
		emit_mod.emit("flow_run.completed", "flow_run", "r-gone", flow="a-flow-that-was-deleted", transition_key="x")
		emit_mod.emit("config.applied", "bundle", "evt/corr", bundle="evt/corr")
		items, cursor, more = feed.fetch(Viewer(NOBODY), 0)
		self.assertEqual((items, more), ([], False))
		self.assertTrue(cursor > 0)
		self.assertEqual(_types(feed.fetch(Viewer("Administrator"), 0)[0]), ["flow_run.completed", "config.applied"])

	def _route(self, reply, *, raises=None):
		cfg = {"prompt": "Pick", "options": OPTIONS, "default": "fallback"}
		engine_patches = [
			patch("huf.ai.flow.engine.resolve_router_model", return_value=("p", "m")),
			patch("huf.ai.flow.engine._router_completion", return_value=reply, side_effect=raises),
			patch("huf.ai.flow.engine._context_of"),
			patch("huf.ai.flow.engine._run_context"),
			patch("huf.ai.flow.engine.render_text_refs", return_value="Pick"),
			patch("huf.ai.flow.engine.build_router_llm_prompt", return_value="p"),
			patch.object(router_llm, "_router_llm_ai_block", return_value=None),
		]
		for p in engine_patches:
			p.start()
			self.addCleanup(p.stop)
		with patch.object(frappe.db, "get_value", return_value="CONV-9"):
			return router_llm._exec_router_llm(_run(), {"id": "route1", "type": "router.llm"}, cfg, {})

	def test_an_unclear_router_reports_not_understood_with_ids_and_a_code(self):
		res = self._route("banana")
		self.assertEqual(res["next_node_id"], "fallback")
		item = self._list(types="flow_run.not_understood")[0]
		self.assertEqual(item["data"], {"flow": "evt-flow-c", "node_id": "route1", "reason": "no_match", "default": "fallback"})
		self.assertEqual((item["gateway"], item["correlation"]["conversation"]), ("evt-gw-c", "CONV-9"))
		self.assertNotIn("hello", json.dumps(item))

	def test_no_answer_and_an_error_have_their_own_codes(self):
		self._route("")
		self.assertEqual(self._list(types="flow_run.not_understood")[0]["data"]["reason"], "no_answer")

	def test_a_clear_choice_emits_nothing(self):
		self.assertEqual(self._route("Order")["next_node_id"], "order")
		self.assertEqual(self._list(types="flow_run.not_understood"), [])

	def test_occurred_at_utc_is_the_same_instant_with_a_zone(self):
		emit_mod.emit("config.applied", "bundle", "evt/tz", bundle="evt/tz")
		with patch("frappe.utils.get_system_timezone", return_value="Asia/Kolkata"):
			item = self._list(types="config.applied")[0]
		naive = frappe.utils.get_datetime(item["occurred_at"])
		self.assertTrue(item["occurred_at_utc"].endswith("Z"))
		self.assertEqual(frappe.utils.get_datetime(item["occurred_at_utc"].rstrip("Z")), naive - frappe.utils.datetime.timedelta(minutes=330))
