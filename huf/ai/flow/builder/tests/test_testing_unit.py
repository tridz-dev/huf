"""Pure unit tests for test-payload synthesis (T06-PR4). No database needed beyond the frappe test harness."""

import json
from types import SimpleNamespace as NS
from unittest import TestCase

from huf.ai.flow.builder import testing

FIELDS = [
	NS(fieldname="title", fieldtype="Data", options=None, reqd=1, hidden=0, read_only=0),
	NS(fieldname="qty", fieldtype="Int", options=None, reqd=0, hidden=0, read_only=0),
	NS(fieldname="amount", fieldtype="Currency", options=None, reqd=0, hidden=0, read_only=0),
	NS(fieldname="done", fieldtype="Check", options=None, reqd=0, hidden=0, read_only=0),
	NS(fieldname="due", fieldtype="Date", options=None, reqd=0, hidden=0, read_only=0),
	NS(fieldname="status", fieldtype="Select", options="Open\nClosed", reqd=0, hidden=0, read_only=0),
	NS(fieldname="owner_ref", fieldtype="Link", options="User", reqd=0, hidden=0, read_only=0),
	NS(fieldname="secret_pw", fieldtype="Password", options=None, reqd=0, hidden=0, read_only=0),
	NS(fieldname="hidden_f", fieldtype="Data", options=None, reqd=0, hidden=1, read_only=0),
	NS(fieldname="lines", fieldtype="Table", options="Row", reqd=0, hidden=0, read_only=0),
]


def graph(ttype, config=None, extra=None):
	node = {"id": "t1", "type": ttype, "config": config or {}}
	node.update(extra or {})
	return {"nodes": [node, {"id": "n2", "type": "output", "config": {}}]}


def fields_for(_doctype):
	return FIELDS


def links(_doctype, rng):
	return "Administrator"


class TestPayloadSynthesis(TestCase):
	def test_doc_event_deterministic_and_typed(self):
		g = graph("trigger.doc-event", {"doctype": "Task", "event": "after_insert"})
		a = testing.build_payloads(g, "F1", 3, fields_for, links)
		b = testing.build_payloads(g, "F1", 3, fields_for, links)
		self.assertEqual(a, b)
		self.assertEqual([s["name"] for s in a["scenarios"]], ["typical", "minimal", "edge"])
		typical = a["scenarios"][0]["payload"]
		self.assertIsInstance(typical["qty"], int)
		self.assertIsInstance(typical["amount"], float)
		self.assertIn(typical["done"], (0, 1))
		self.assertRegex(typical["due"], r"^\d{4}-\d{2}-\d{2}$")
		self.assertIn(typical["status"], ("Open", "Closed"))
		self.assertEqual(typical["owner_ref"], "Administrator")
		self.assertEqual(typical["lines"], [])
		self.assertEqual(typical["_trigger"]["doctype"], "Task")
		self.assertEqual(typical["_trigger"]["event"], "after_insert")

	def test_skips_password_hidden_and_minimal_keeps_required_only(self):
		g = graph("trigger.doc-event", {"doctype": "Task"})
		out = testing.build_payloads(g, "F1", 3, fields_for, links)["scenarios"]
		for s in out:
			self.assertNotIn("secret_pw", s["payload"])
			self.assertNotIn("hidden_f", s["payload"])
		minimal = out[1]["payload"]
		self.assertIn("title", minimal)
		self.assertNotIn("qty", minimal)
		self.assertEqual(out[2]["payload"]["qty"], 0)
		self.assertEqual(out[2]["payload"]["status"], "Closed")

	def test_different_flows_differ(self):
		g = graph("trigger.doc-event", {"doctype": "Task"})
		a = testing.build_payloads(g, "F1", 1, fields_for, links)["scenarios"][0]["payload"]
		b = testing.build_payloads(g, "F2", 1, fields_for, links)["scenarios"][0]["payload"]
		self.assertNotEqual(a, b)

	def test_link_with_no_readable_record_is_dropped(self):
		g = graph("trigger.doc-event", {"doctype": "Task"})
		p = testing.build_payloads(g, "F1", 1, fields_for, lambda d, r: None)["scenarios"][0]["payload"]
		self.assertNotIn("owner_ref", p)

	def test_schedule_payload(self):
		g = graph("trigger.schedule", {"cron": "0 9 * * *"})
		res = testing.build_payloads(g, "F1", 2)
		p = res["scenarios"][0]["payload"]
		self.assertEqual(p["cron"], "0 9 * * *")
		self.assertEqual(p["trigger_node"], "t1")
		self.assertIn("scheduled_for", p)
		self.assertNotEqual(res["scenarios"][0]["payload"], res["scenarios"][1]["payload"])

	def test_webhook_uses_redacted_sample(self):
		g = graph("trigger.webhook", {}, {"_sample": {"order": 5, "api_key": "abc123"}})
		typical = testing.build_payloads(g, "F1", 2)["scenarios"]
		self.assertEqual(typical[0]["payload"]["order"], 5)
		self.assertNotEqual(typical[0]["payload"]["api_key"], "abc123")
		self.assertEqual(typical[1]["payload"], {})

	def test_webhook_without_sample_and_no_trigger(self):
		self.assertEqual(
			testing.build_payloads(graph("trigger.webhook"), "F", 1)["scenarios"][0]["payload"], {}
		)
		res = testing.build_payloads({"nodes": [{"id": "a", "type": "output"}]}, "F", 1)
		self.assertIsNone(res["trigger_type"])

	def test_count_clamped(self):
		g = graph("trigger.schedule", {"cron": "* * * * *"})
		self.assertEqual(len(testing.build_payloads(g, "F", 99)["scenarios"]), testing.MAX_SCENARIOS)
		self.assertEqual(len(testing.build_payloads(g, "F", 0)["scenarios"]), testing.DEFAULT_SCENARIOS)
		self.assertEqual(len(testing.build_payloads(g, "F", -4)["scenarios"]), 1)

	def test_payload_is_json_serialisable(self):
		g = graph("trigger.doc-event", {"doctype": "Task"})
		json.dumps(testing.build_payloads(g, "F", 3, fields_for, links))
