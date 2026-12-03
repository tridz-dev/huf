# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""
Tests for T06-PR2: create / patch / fork Draft flows from the Hub.

Covers the builder gate and kill-switch on the write handlers, preview without writes, atomic rejection,
version bump, Active / Archived / app-owned refusal, fork, owner_app untouched, permission envelope recomputed,
forbidden fields, tool existence, and tool registration.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_write
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.app_seeding.hub_orchestrator import BUILDER_TOOL_NAMES
from huf.ai.flow.builder import service
from huf.ai.tools import _registry
from huf.ai.tools.hub import flow_builder

WRITE_TOOLS = ("create_flow_draft", "update_flow_draft", "fork_flow_to_draft")


def _stored(flow_id):
	return json.loads(frappe.db.get_value("Flow Definition", flow_id, "definition_json"))


class TestFlowBuilderWrite(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._made:
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def _create(self, name="T06 flow", ops=None):
		res = flow_builder.create_flow_draft(name=name, ops=ops, confirm=True)
		self.assertTrue(res["ok"], res)
		self._made.append(res["flow_id"])
		return res["flow_id"]

	# ---- registration -------------------------------------------------
	def test_tools_registered_and_attached(self):
		names = {t["tool_name"] for t in _registry.FLOW_BUILDER_WRITE_TOOLS}
		self.assertEqual(names, set(WRITE_TOOLS))
		for name in WRITE_TOOLS:
			self.assertIn(name, BUILDER_TOOL_NAMES)
			self.assertTrue(frappe.get_attr(next(t for t in _registry.FLOW_BUILDER_WRITE_TOOLS if t["tool_name"] == name)["function_path"]))

	# ---- gate ---------------------------------------------------------
	def test_plain_user_refused(self):
		with patch.object(frappe, "get_roles", return_value=["Huf User"]):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.create_flow_draft(name="x")
			with self.assertRaises(frappe.PermissionError):
				flow_builder.update_flow_draft(flow_id="x", ops=[])
			with self.assertRaises(frappe.PermissionError):
				flow_builder.fork_flow_to_draft(flow_id="x")

	def test_kill_switch(self):
		with patch.object(frappe, "conf", {"huf_hub_flow_builder_enabled": 0}):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.create_flow_draft(name="x")

	def test_no_write_permission_refused(self):
		fid = self._create()
		real = frappe.has_permission

		def deny_write(doctype=None, ptype=None, *a, **kw):
			if doctype == "Flow Definition" and ptype == "write":
				return False
			return real(doctype, ptype, *a, **kw)

		with patch("frappe.has_permission", side_effect=deny_write):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.update_flow_draft(flow_id=fid, ops=[{"op": "move", "node_id": "empty_trigger", "x": 1, "y": 1}], confirm=True)

	# ---- create / update ---------------------------------------------
	def test_create_draft_and_preview(self):
		preview = flow_builder.create_flow_draft(name="T06 preview", confirm=False)
		self.assertTrue(preview["ok"])
		self.assertFalse(preview["applied"])
		self.assertFalse(frappe.db.exists("Flow Definition", {"flow_name": "T06 preview"}))
		fid = self._create("T06 created")
		doc = frappe.get_doc("Flow Definition", fid)
		self.assertEqual(doc.status, "Draft")
		self.assertEqual(_stored(fid)["entry"], "empty_trigger")

	def test_ops_as_json_strings_are_accepted(self):
		op = {"op": "add_node", "type": "output", "id": "end", "config": {"value": "ok"}}
		as_items = flow_builder.create_flow_draft(name="T06 str items", ops=[json.dumps(op)], confirm=False)
		self.assertTrue(as_items["ok"], as_items)
		as_whole = flow_builder.create_flow_draft(name="T06 str list", ops=json.dumps([op]), confirm=False)
		self.assertTrue(as_whole["ok"], as_whole)
		bad = flow_builder.create_flow_draft(name="T06 bad", ops=["{nope"], confirm=False)
		self.assertFalse(bad["ok"])
		self.assertEqual(bad["error"]["code"], "INVALID_OP")

	def test_build_flow_in_few_calls_and_version_increments(self):
		fid = self._create()
		v0 = frappe.db.get_value("Flow Definition", fid, "version")
		ops = [
			{"op": "add_node", "type": "trigger.schedule", "id": "t", "config": {}},
			{"op": "set_trigger", "node_id": "t"},
			{"op": "remove_node", "node_id": "empty_trigger"},
			{"op": "add_node", "type": "output", "id": "o", "config": {"value": "done"}},
			{"op": "connect", "from": "t", "to": "o"},
		]
		preview = flow_builder.update_flow_draft(flow_id=fid, ops=ops)
		self.assertTrue(preview["ok"] and not preview["applied"])
		self.assertEqual(_stored(fid)["entry"], "empty_trigger")  # preview wrote nothing
		res = flow_builder.update_flow_draft(flow_id=fid, ops=ops, confirm=True)
		self.assertTrue(res["applied"], res)
		stored = _stored(fid)
		self.assertEqual(stored["entry"], "t")
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "version"), v0 + 1)
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Draft")

	def test_confirm_string_false_does_not_write(self):
		fid = self._create()
		flow_builder.update_flow_draft(flow_id=fid, ops=[{"op": "move", "node_id": "empty_trigger", "x": 5, "y": 5}], confirm="false")
		self.assertNotEqual(_stored(fid)["nodes"][0]["_position"], {"x": 5, "y": 5})

	def test_failed_patch_is_atomic(self):
		fid = self._create()
		before = _stored(fid)
		res = flow_builder.update_flow_draft(
			flow_id=fid,
			ops=[{"op": "add_node", "type": "output", "id": "o", "config": {}}, {"op": "remove_node", "node_id": "ghost"}],
			confirm=True,
		)
		self.assertFalse(res["ok"])
		self.assertEqual(res["error"]["code"], "NODE_NOT_FOUND")
		self.assertEqual(_stored(fid), before)

	def test_forbidden_fields_refused_end_to_end(self):
		fid = self._create()
		for op in (
			{"op": "add_node", "type": "trigger.webhook", "config": {"method": "POST", "secret": "s" * 40}},
			{"op": "add_node", "type": "code.run", "config": {}},
		):
			res = flow_builder.update_flow_draft(flow_id=fid, ops=[op], confirm=True)
			self.assertFalse(res["ok"])

	def test_unknown_tool_refused(self):
		fid = self._create()
		res = flow_builder.update_flow_draft(
			flow_id=fid,
			ops=[{"op": "add_node", "type": "tool.call", "config": {"tool_id": "no_such_tool_xyz", "input": {}}}],
			confirm=True,
		)
		self.assertFalse(res["ok"])
		self.assertEqual(res["error"]["code"], "TOOL_NOT_FOUND")

	def test_envelope_recomputed_not_model_supplied(self):
		fid = self._create()
		res = flow_builder.update_flow_draft(
			flow_id=fid,
			ops=[
				{"op": "add_node", "type": "doc.get", "id": "g", "config": {"doctype": "ToDo"}},
				{"op": "update_node_config", "node_id": "g", "config": {}},
			],
			confirm=True,
		)
		self.assertTrue(res["applied"], res)
		envelope = _stored(fid)["contract"]["permission_envelope"]
		self.assertEqual(envelope["read"], [{"doctype": "ToDo"}])

	# ---- status / ownership ------------------------------------------
	def test_active_flow_refused_and_unchanged(self):
		fid = self._create()
		frappe.db.set_value("Flow Definition", fid, "status", "Active")
		before = _stored(fid)
		res = flow_builder.update_flow_draft(flow_id=fid, ops=[{"op": "move", "node_id": "empty_trigger", "x": 1, "y": 1}], confirm=True)
		self.assertFalse(res["ok"])
		self.assertEqual(res["error"]["code"], "FLOW_ACTIVE")
		self.assertEqual(_stored(fid), before)

	def test_archived_patch_refused_fork_allowed(self):
		fid = self._create()
		frappe.db.set_value("Flow Definition", fid, "status", "Archived")
		res = flow_builder.update_flow_draft(flow_id=fid, ops=[{"op": "move", "node_id": "empty_trigger", "x": 1, "y": 1}], confirm=True)
		self.assertEqual(res["error"]["code"], "FLOW_NOT_DRAFT")
		fork = flow_builder.fork_flow_to_draft(flow_id=fid)
		self.assertTrue(fork["ok"], fork)
		self._made.append(fork["flow_id"])
		self.assertEqual(frappe.db.get_value("Flow Definition", fork["flow_id"], "status"), "Draft")

	def test_fork_active_gives_unique_named_draft_and_leaves_source(self):
		fid = self._create("T06 source")
		frappe.db.set_value("Flow Definition", fid, "status", "Active")
		fork = flow_builder.fork_flow_to_draft(flow_id=fid)
		self._made.append(fork["flow_id"])
		self.assertNotEqual(fork["flow_id"], fid)
		self.assertEqual(fork["flow_name"], "T06 source (copy)")
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "status"), "Active")
		# the fork is patchable
		res = flow_builder.update_flow_draft(flow_id=fork["flow_id"], ops=[{"op": "move", "node_id": "empty_trigger", "x": 3, "y": 4}], confirm=True)
		self.assertTrue(res["applied"], res)

	def test_app_owned_refused_and_owner_unchanged(self):
		fid = self._create()
		frappe.db.set_value("Flow Definition", fid, "owner_app", "some_app")
		res = flow_builder.update_flow_draft(flow_id=fid, ops=[{"op": "move", "node_id": "empty_trigger", "x": 1, "y": 1}], confirm=True)
		self.assertEqual(res["error"]["code"], "APP_OWNED")
		fork = flow_builder.fork_flow_to_draft(flow_id=fid)
		self.assertEqual(fork["error"]["code"], "APP_OWNED")
		self.assertEqual(frappe.db.get_value("Flow Definition", fid, "owner_app"), "some_app")

	def test_owner_app_never_bypassed(self):
		fid = self._create()
		doc = frappe.get_doc("Flow Definition", fid)
		self.assertFalse(doc.get("owner_app"))
		flow_builder.update_flow_draft(flow_id=fid, ops=[{"op": "move", "node_id": "empty_trigger", "x": 1, "y": 1}], confirm=True)
		self.assertFalse(frappe.db.get_value("Flow Definition", fid, "owner_app"))
		self.assertEqual(service.BYPASS_FIELDS, ["definition_json"])

	def test_missing_flow(self):
		with self.assertRaises(frappe.DoesNotExistError):
			flow_builder.update_flow_draft(flow_id="nope-flow", ops=[{"op": "move"}])
		with self.assertRaises(frappe.DoesNotExistError):
			flow_builder.fork_flow_to_draft(flow_id="nope-flow")

	def test_huf_manager_non_admin_can_patch_permlevel_field(self):
		"""A Huf Manager (not System Manager) has no permlevel 1 rights; the scoped bypass must still save."""
		email = "t06-manager@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "T06", "send_welcome_email": 0,
				 "roles": [{"role": "Huf Manager"}]}
			).insert(ignore_permissions=True)
		fid = self._create()
		frappe.set_user(email)
		res = flow_builder.update_flow_draft(
			flow_id=fid, ops=[{"op": "move", "node_id": "empty_trigger", "x": 7, "y": 8}], confirm=True
		)
		frappe.set_user("Administrator")
		self.assertTrue(res.get("applied"), res)
		self.assertEqual(_stored(fid)["nodes"][0]["_position"], {"x": 7, "y": 8})
