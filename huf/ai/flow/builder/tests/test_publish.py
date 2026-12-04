"""Approval-gated flow publishing (T06-PR5): fingerprint, diff, park -> approve -> publish, fail-closed paths.

Run with: bench --site <site> run-tests --module huf.ai.flow.builder.tests.test_publish
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import tool_confirmation as tc
from huf.ai.flow.builder import diff_fallback, publish, service
from huf.ai.gateways import tool_policy
from huf.ai.tools import _registry
from huf.ai.tools.hub import flow_builder

OPS = [
	{"op": "add_node", "type": "trigger.schedule", "id": "t1", "config": {"cron": "0 9 * * *"}},
	{"op": "set_trigger", "node_id": "t1"},
	{"op": "remove_node", "node_id": "empty_trigger"},
]


def _g(*ids, edges=()):
	nodes = [{"id": i, "type": "trigger.schedule", "config": {}} for i in ids]
	for a, b in edges:
		next(n for n in nodes if n["id"] == a)["next"] = b
	return {"nodes": nodes, "entry": ids[0] if ids else None}


class TestPublishPure(IntegrationTestCase):
	def test_fingerprint_stable_and_sensitive(self):
		a = _g("a", "b")
		self.assertEqual(publish.fingerprint(a), publish.fingerprint(json.loads(json.dumps(a))))
		self.assertEqual(publish.fingerprint({"x": 1, "y": 2}), publish.fingerprint({"y": 2, "x": 1}))
		self.assertNotEqual(publish.fingerprint(a), publish.fingerprint(_g("a")))
		self.assertEqual(len(publish.fingerprint(None)), 64)

	def test_diff_shape(self):
		d = diff_fallback.diff_flow(_g("a", "b", edges=[("a", "b")]), _g("a", "c", edges=[("a", "c")]))
		self.assertFalse(d["identical"])
		self.assertEqual([n["id"] for n in d["added"]], ["c"])
		self.assertEqual([n["id"] for n in d["removed"]], ["b"])
		self.assertEqual(d["edges"]["added"][0]["to"], "c")
		self.assertEqual(d["edges"]["removed"][0]["to"], "b")
		self.assertEqual(d["summary"]["edges_added"], 1)

	def test_diff_changed_and_identical_and_empty_before(self):
		a = _g("a")
		b = _g("a")
		b["nodes"][0]["config"] = {"cron": "1 1 * * *"}
		self.assertEqual(diff_fallback.diff_flow(a, b)["changed"][0]["id"], "a")
		self.assertTrue(diff_fallback.diff_flow(a, _g("a"))["identical"])
		self.assertEqual(len(diff_fallback.diff_flow({}, a)["added"]), 1)

	def test_tool_registered_fail_closed_flag(self):
		tool = next(t for t in _registry.ALL_INTEGRATION_TOOLS if t["tool_name"] == "publish_flow_draft")
		self.assertEqual(tool["requires_confirmation"], 1)
		self.assertTrue(frappe.get_attr(tool["function_path"]))
		self.assertTrue(frappe.get_attr(tool["confirmation_summary_path"]))
		preview = next(t for t in _registry.ALL_INTEGRATION_TOOLS if t["tool_name"] == "preview_flow_publish")
		self.assertFalse(preview.get("requires_confirmation"))

	def test_hub_instructions_carve_out(self):
		import os

		path = os.path.join(os.path.dirname(__file__), *[".."] * 4, "huf", "agents", "hub-orchestrator.json")
		text = json.load(open(path))["instructions"]
		self.assertIn("publish_flow_draft", text)
		self.assertIn("PUBLISHING FLOWS", text)


class TestPublishFlow(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []
		self._confs = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._confs:
			frappe.delete_doc(tc.DOCTYPE, name, force=True, ignore_permissions=True)
		for name in self._made:
			frappe.db.delete("Flow Version", {"flow": name})
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def _flow(self):
		res = service.create_flow_draft("T06-PR5 flow", ops=OPS, confirm=True)
		self.assertTrue(res["ok"], res)
		self._made.append(res["flow_id"])
		return res["flow_id"]

	def _approve(self, flow_id, fp, run=True):
		"""Park the call through the real gate, approve it, and (optionally) run the approved job."""
		out = json.loads(tool_policy.check_tool_call("publish_flow_draft", {"flow_id": flow_id, "fingerprint": fp}, None, True))
		self.assertEqual(out["type"], "confirmation_request", out)
		self._confs.append(out["id"])
		with patch.object(frappe, "enqueue"):
			tc.decide(out["id"], True)
		if run:
			tc.run_approved(out["id"], frappe.session.user)
		return out["id"]

	def test_preview_shape_and_read_only(self):
		fid = self._flow()
		before = frappe.db.get_value("Flow Definition", fid, "modified")
		out = flow_builder.preview_flow_publish(flow_id=fid)
		for k in ("diff", "validation", "sensitive", "fingerprint", "status", "publishable"):
			self.assertIn(k, out)
		self.assertEqual(len(out["diff"]["added"]), 1)
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "modified"), before)
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_preview_denied_for_plain_user(self):
		fid = self._flow()
		with patch.object(frappe, "get_roles", return_value=["Huf User"]):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.preview_flow_publish(flow_id=fid)
			with self.assertRaises(frappe.PermissionError):
				flow_builder.publish_flow_draft(flow_id=fid, fingerprint="x")

	def test_handler_without_approval_refused(self):
		fid = self._flow()
		fp = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		with self.assertRaises(frappe.PermissionError):
			flow_builder.publish_flow_draft(flow_id=fid, fingerprint=fp)
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_call_parks_instead_of_running(self):
		fid = self._flow()
		fp = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		cid = self._approve(fid, fp, run=False)
		self.assertEqual(frappe.db.get_value(tc.DOCTYPE, cid, "state"), "approved")
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_park_approve_publish(self):
		fid = self._flow()
		fp = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		cid = self._approve(fid, fp)
		row = frappe.db.get_value(tc.DOCTYPE, cid, ["state", "decision", "error"], as_dict=True)
		self.assertEqual(row.state, "executed", row)
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Active")
		self.assertTrue(frappe.db.exists("Flow Version", {"flow": fid}))

	def test_edit_after_approval_refused(self):
		fid = self._flow()
		fp = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		cid = self._approve(fid, fp, run=False)
		service.update_flow_draft(fid, [{"op": "update_node_config", "node_id": "t1", "config": {"cron": "5 5 * * *"}}], confirm=True)
		tc.run_approved(cid, "Administrator")
		self.assertEqual(frappe.db.get_value(tc.DOCTYPE, cid, "state"), "failed")
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_stale_fingerprint_refused_even_with_matching_approval(self):
		fid = self._flow()
		out = json.loads(tool_policy.check_tool_call("publish_flow_draft", {"flow_id": fid, "fingerprint": "0" * 64}, None, True))
		self.assertNotEqual(out.get("type"), "confirmation_request")  # refused at request time: no approval card
		self.assertIn("preview_flow_publish", out["error"])
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_approval_is_single_use(self):
		fid = self._flow()
		fp = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		self._approve(fid, fp)
		self.assertFalse(tc.has_executing_approval("publish_flow_draft", {"flow_id": fid, "fingerprint": fp}, "Administrator"))
		with self.assertRaises(frappe.PermissionError):
			flow_builder.publish_flow_draft(flow_id=fid, fingerprint=fp)

	def test_already_active_is_noop_and_archived_refused(self):
		fid = self._flow()
		fp = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		self._approve(fid, fp)
		with patch.object(tc, "has_executing_approval", return_value=True):
			out = flow_builder.publish_flow_draft(flow_id=fid, fingerprint=fp)
			self.assertTrue(out["noop"])
			frappe.db.set_value("Flow Definition", fid, "status", "Archived")
			with self.assertRaises(frappe.ValidationError):
				flow_builder.publish_flow_draft(flow_id=fid, fingerprint=fp)

	def test_sensitive_capability_rechecked_in_handler(self):
		fid = self._flow()
		fp = flow_builder.preview_flow_publish(flow_id=fid)["fingerprint"]
		with patch.object(tc, "has_executing_approval", return_value=True), patch(
			"huf.ai.flow.publish_guard.check_can_publish", side_effect=frappe.PermissionError("no")
		):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.publish_flow_draft(flow_id=fid, fingerprint=fp)
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_missing_flow(self):
		with self.assertRaises(frappe.DoesNotExistError):
			flow_builder.preview_flow_publish(flow_id="no-such-flow-t06pr5")

	def test_synced_tool_row_requires_confirmation(self):
		self.assertTrue(frappe.db.exists("Agent Tool Function", "publish_flow_draft"))
		self.assertEqual(frappe.db.get_value("Agent Tool Function", "publish_flow_draft", "requires_confirmation"), 1)


class TestRenderEnvelope(IntegrationTestCase):
	def test_with_render_is_non_breaking_and_kinds_match_frontend(self):
		out = flow_builder._with_render({"ok": True, "diff": {"identical": True}, "validation": {"ok": True}}, "flow_diff", "F1")
		self.assertTrue(out["ok"])
		self.assertEqual(out["render"]["kind"], "flow_diff")
		self.assertEqual(out["render"]["data"]["flow_id"], "F1")
		self.assertEqual(out["render"]["data"]["diff"], {"identical": True})
		val = flow_builder._with_render({"ok": False, "errors": []}, "flow_validation", "F1")
		self.assertEqual(val["render"]["data"]["errors"], [])
		self.assertNotIn("render", val["render"]["data"])
		self.assertEqual(flow_builder._with_render("x", "flow_diff", "F1"), "x")
