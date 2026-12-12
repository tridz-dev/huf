"""Iteration 4: publish request bound to the current draft, immediate fingerprint rejection, copy messaging.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_iteration4
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import tool_confirmation as tc
from huf.ai.flow.builder import service
from huf.ai.gateways import tool_policy
from huf.ai.tools.hub import flow_builder

OPS = [
	{
		"op": "add_node",
		"type": "trigger.schedule",
		"id": "t1",
		"config": {"cron": "0 9 * * *", "time_zone": "Asia/Kolkata"},
	},
	{"op": "set_trigger", "node_id": "t1"},
	{"op": "remove_node", "node_id": "empty_trigger"},
]


class TestIteration4(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made, self._confs = [], []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._confs:
			frappe.delete_doc(tc.DOCTYPE, name, force=True, ignore_permissions=True)
		for name in self._made:
			frappe.db.delete("Flow Version", {"flow": name})
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def _flow(self, name="Iter4 flow"):
		res = service.create_flow_draft(name, ops=OPS, confirm=True)
		self.assertTrue(res["ok"], res)
		self._made.append(res["flow_id"])
		return res["flow_id"]

	def _request(self, args):
		return json.loads(tool_policy.check_tool_call("publish_flow_draft", args, None, True))

	def _park(self, args):
		out = self._request(args)
		if out.get("id"):
			self._confs.append(out["id"])
		return out

	def test_made_up_fingerprint_rejected_without_card(self):
		fid = self._flow()
		real = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		count = frappe.db.count(tc.DOCTYPE)
		out = self._park({"flow_id": fid, "fingerprint": "mnntm5v0k8"})
		self.assertNotEqual(out.get("type"), "confirmation_request")
		self.assertTrue(out.get("denied"))
		self.assertIn(real, out["error"])
		self.assertIn("preview_flow_publish", out["error"])
		self.assertEqual(frappe.db.count(tc.DOCTYPE), count)

	def test_fingerprint_optional_and_bound_to_current(self):
		fid = self._flow()
		real = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		out = self._park({"flow_id": fid})
		self.assertEqual(out["type"], "confirmation_request", out)
		doc = frappe.get_doc(tc.DOCTYPE, out["id"])
		self.assertEqual(json.loads(doc.raw_args)["fingerprint"], real)

	def test_card_shows_name_trigger_and_effect(self):
		fid = self._flow("Morning digest")
		out = self._park({"flow_id": fid})
		card = out["summary"]
		self.assertIn("Morning digest", card["action"])
		self.assertIn("daily at 09:00 Asia/Kolkata", card["sample"])
		self.assertIn("Active", card["sample"])

	def test_change_after_request_fails_with_plain_words(self):
		fid = self._flow()
		out = self._park({"flow_id": fid})
		service.update_flow_draft(
			fid, [{"op": "add_node", "type": "output", "id": "late", "config": {}}], confirm=True
		)
		with patch.object(frappe, "enqueue"):
			tc.decide(out["id"], True)
		tc.run_approved(out["id"], frappe.session.user)
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")
		doc = frappe.get_doc(tc.DOCTYPE, out["id"])
		text = str(doc.error or "") + str(doc.result or "")
		self.assertIn("changed after the approval was requested", text)
		self.assertIn("late", text)

	def test_unchanged_draft_publishes_after_approval(self):
		fid = self._flow()
		out = self._park({"flow_id": fid})
		with patch.object(frappe, "enqueue"):
			tc.decide(out["id"], True)
		tc.run_approved(out["id"], frappe.session.user)
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Active")

	def test_fork_message_names_original_trigger(self):
		fid = self._flow("Digest")
		frappe.db.set_value("Flow Definition", fid, "status", "Active")
		res = flow_builder.fork_flow_to_draft(flow_id=fid)
		self._made.append(res["flow_id"])
		self.assertIn("Original still runs: daily at 09:00 Asia/Kolkata", res["user_message"])
		self.assertEqual(res["original_trigger"], "daily at 09:00 Asia/Kolkata")
		upd = flow_builder.update_flow_draft(
			flow_id=res["flow_id"],
			ops=[{"op": "add_node", "type": "output", "id": "x", "config": {}}],
			confirm=True,
		)
		self.assertIn("Original still runs: daily at 09:00 Asia/Kolkata", upd["user_message"])

	def test_forward_next_through_the_tool_with_string_ops(self):
		from huf.ai.flow.listing.tools import list_flow_tools

		tool = {"tool_id": list_flow_tools()[0]["name"], "input": {}}
		ops = json.dumps(
			[
				{"op": "add_node", "type": "tool.call", "id": "a", "config": tool, "next": "finish"},
				{"op": "add_node", "type": "tool.call", "id": "finish", "config": dict(tool)},
			]
		)
		res = flow_builder.create_flow_draft(name="Fwd", ops=ops, confirm=True)
		self.assertTrue(res["ok"], res)
		self._made.append(res["flow_id"])
