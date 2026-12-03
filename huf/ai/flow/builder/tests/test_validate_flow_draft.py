"""Integration tests for the unified draft validation report (T06-PR3). Needs a bench site.

Run with: bench --site <site> run-tests --module huf.ai.flow.builder.tests.test_validate_flow_draft
"""

import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.builder import patch, service
from huf.ai.flow.builder.report import GENERIC_PREFLIGHT_MESSAGE as GENERIC
from huf.ai.tools.hub import flow_builder


def _draft_with_unreachable_step():
	"""A Draft whose second step is never connected to the trigger, so it is unreachable."""
	created = service.create_flow_draft(
		"T06-PR3 validate fixture",
		ops=[
			{"op": "add_node", "type": "trigger.schedule", "id": "t1", "config": {"cron": "0 9 * * *"}},
			{"op": "set_trigger", "node_id": "t1"},
			{"op": "add_node", "type": "trigger.schedule", "id": "orphan", "config": {"cron": "0 9 * * *"}},
		],
		confirm=True,
	)
	return created


class TestValidateFlowDraft(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_report_has_the_documented_shape_in_both_modes(self):
		created = _draft_with_unreachable_step()
		self.assertTrue(created.get("ok"), created)
		for mode in ("draft", "publish"):
			out = flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode=mode)
			self.assertEqual(out["mode"], mode)
			for key in ("ok", "errors", "issues", "warnings", "sensitive", "permission_gaps", "preflight", "suggested_fixes"):
				self.assertIn(key, out)

	def test_unreachable_step_gets_a_remove_fix_that_clears_it(self):
		created = _draft_with_unreachable_step()
		out = flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode="publish")
		orphan = [f for f in out["suggested_fixes"] if f["node_id"] == "orphan"]
		self.assertEqual(orphan[0]["code"], "UNREACHABLE_NODE")
		self.assertEqual(orphan[0]["fix"], {"op": "remove_node", "node_id": "orphan"})
		applied = service.update_flow_draft(created["flow_id"], [orphan[0]["fix"]], confirm=True)
		self.assertTrue(applied.get("applied"), applied)
		after = flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode="publish")
		self.assertFalse([i for i in after["issues"] if i["node_id"] == "orphan"])

	def test_validator_issue_is_not_repeated_as_generic_preflight(self):
		created = _draft_with_unreachable_step()
		out = flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode="publish")
		generic = [p for p in out["preflight"] if p["message"] == GENERIC]
		self.assertEqual(generic, [])
		codes = [(p["node_id"], p["code"]) for p in out["preflight"]]
		issue_keys = {(i["node_id"], i["code"]) for i in out["issues"]}
		self.assertFalse(set(codes) & issue_keys)

	def test_unknown_mode_is_refused(self):
		created = _draft_with_unreachable_step()
		with self.assertRaises(frappe.ValidationError):
			flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode="live")

	def test_missing_flow_gives_not_found(self):
		with self.assertRaises(frappe.DoesNotExistError):
			flow_builder.validate_flow_draft(flow_id="no-such-flow-t06pr3", mode="draft")

	def test_user_without_builder_role_is_denied(self):
		created = _draft_with_unreachable_step()
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode="draft")

	def test_report_writes_nothing(self):
		created = _draft_with_unreachable_step()
		before = frappe.db.get_value("Flow Definition", created["flow_id"], "definition_json")
		flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode="publish")
		after = frappe.db.get_value("Flow Definition", created["flow_id"], "definition_json")
		self.assertEqual(before, after)

	def test_existing_draft_patch_tool_is_unchanged(self):
		# Back-compat: the patch preview path keeps its shape with the report feature present.
		created = _draft_with_unreachable_step()
		preview = service.update_flow_draft(
			created["flow_id"], [{"op": "remove_node", "node_id": "orphan"}], confirm=False
		)
		self.assertTrue(preview.get("ok"))
		self.assertFalse(preview.get("applied"))


class TestPermissionPreflight(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_missing_agent_is_reported_as_not_accessible_without_leaking_existence(self):
		created = service.create_flow_draft(
			"T06-PR3 agent fixture",
			ops=[
				{"op": "add_node", "type": "trigger.schedule", "id": "t1", "config": {"cron": "0 9 * * *"}},
				{"op": "set_trigger", "node_id": "t1"},
				{"op": "add_node", "type": "agent.run", "id": "ask", "config": {"agent": "no-such-agent-t06pr3"}},
				{"op": "connect", "from": "t1", "to": "ask"},
			],
			confirm=True,
		)
		self.assertTrue(created.get("ok"), created)
		out = flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode="publish")
		gaps = [g for g in out["permission_gaps"] if g["node_id"] == "ask"]
		self.assertEqual(len(gaps), 1, out["permission_gaps"])
		self.assertEqual(gaps[0]["code"], "AGENT_NOT_ACCESSIBLE")
		self.assertNotIn("no-such-agent-t06pr3", gaps[0]["message"])
		self.assertEqual(
			gaps[0]["fix"], {"op": "update_node_config", "node_id": "ask", "config": {"agent": None}}
		)
		self.assertFalse(out["ok"])
		draft = flow_builder.validate_flow_draft(flow_id=created["flow_id"], mode="draft")
		self.assertEqual(draft["permission_gaps"], [])
		self.assertTrue([w for w in draft["warnings"] if w["code"] == "AGENT_NOT_ACCESSIBLE"])


class TestPermissionGapRows(IntegrationTestCase):
	"""Direct checks of ``permission_gaps`` on hand-built graphs (no flow save needed)."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_unknown_doctype_trigger_is_not_accessible(self):
		graph = {"nodes": [{"id": "t", "type": "trigger.doc-event", "config": {"doctype": "No Such DT T06"}}]}
		rows = flow_builder.permission_gaps(frappe._dict(owner="Administrator"), graph)
		self.assertEqual([r["code"] for r in rows], ["DOCTYPE_NOT_ACCESSIBLE"])
		self.assertEqual(rows[0]["field"], "config.doctype")
		self.assertIsNone(rows[0]["fix"])

	def test_unknown_tool_is_reported(self):
		graph = {"nodes": [{"id": "c", "type": "tool.call", "config": {"tool_id": "no-such-tool-t06"}}]}
		rows = flow_builder.permission_gaps(frappe._dict(owner="Administrator"), graph)
		self.assertEqual([r["code"] for r in rows], ["TOOL_NOT_FOUND"])

	def test_malformed_nodes_are_skipped(self):
		graph = {"nodes": ["x", {"id": "a", "type": "agent.run", "config": "bad"}]}
		self.assertEqual(flow_builder.permission_gaps(frappe._dict(owner="Administrator"), graph), [])
