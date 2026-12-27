# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""A chat run names the Gateway Event that started it, so the sandbox clock and the event feed can find it (Q-40)."""

from __future__ import annotations

from datetime import timedelta

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.ai.channels.reset import clock
from huf.ai.channels.tests._support import make_gateway_conversation
from huf.ai.flow import engine
from huf.huf.doctype.flow_definition.test_flow_definition import _valid_definition


class TestGatewayRunEventLink(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.gw, _ = make_gateway_conversation("15550007777")
		self.flow_id = f"_test-run-event-{frappe.generate_hash(length=6)}"
		defn = _valid_definition(self.flow_id)
		defn["nodes"][0] = {"id": "start", "type": "trigger.whatsapp", "config": {"gateway": self.gw.name}, "next": "finish"}
		flow = frappe.get_doc({"doctype": "Flow Definition", "flow_id": self.flow_id, "flow_name": self.flow_id, "status": "Draft", "definition_json": frappe.as_json(defn)})
		flow.flags.ignore_validate = True
		flow.insert(ignore_permissions=True)
		frappe.db.set_value("Flow Definition", self.flow_id, "status", "Active")
		self.event = frappe.get_doc({"doctype": "Gateway Event", "gateway": self.gw.name, "idempotency_key": frappe.generate_hash(length=12), "hash": frappe.generate_hash(length=12), "sender_id": "15550007777"}).insert(ignore_permissions=True)

	def _payload(self):
		return {"gateway": self.gw.name, "provider": "WhatsApp", "kind": "message", "text": "hi", "message": "hi", "sender_id": "15550007777"}

	def test_create_flow_run_stores_the_event_and_the_clock_finds_the_run(self):
		run = engine.create_flow_run(self.flow_id, self._payload(), trigger_type="Gateway", gateway_event=self.event.name, ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Agent Flow Run", run.name, "gateway_event"), self.event.name)
		due = now_datetime() + timedelta(hours=3)
		frappe.db.set_value("Agent Flow Run", run.name, {"status": "Waiting Timer", "resume_at": due})
		moved = clock._shift_waiting_runs(self.gw.name, timedelta(hours=1))
		self.assertEqual([name for name, _at in moved], [run.name])
		self.assertEqual(frappe.utils.get_datetime(frappe.db.get_value("Agent Flow Run", run.name, "resume_at")), frappe.utils.get_datetime(add_to_date(due, hours=-1)))

	def test_a_run_not_started_by_an_event_has_none(self):
		run = engine.create_flow_run(self.flow_id, self._payload(), trigger_type="Gateway", ignore_permissions=True)
		self.assertFalse(frappe.db.get_value("Agent Flow Run", run.name, "gateway_event"))
