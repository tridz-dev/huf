"""Bench integration tests: a flow as an agent tool (T05-PR6).

bench --site <site> run-tests --app huf --module huf.ai.flow.tool_exposure.tests.test_flow_as_tool_binding
"""

import copy
import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow import api as flow_api
from huf.ai.flow.tool_exposure import api as exposure_api
from huf.ai.flow.tool_exposure.flow_binding import get_bound_flows_for_agent, invoke_bound_flow
from huf.ai.graph.procedure_binding import get_bound_procedures_for_agent
from huf.testing.factories import make_user

GRAPH = {
	"schema_version": "1.0.0",
	"profile": "flow",
	"fingerprint": "0" * 64,
	"entry": ["t"],
	"nodes": [
		{"id": "t", "type": "trigger.webhook", "config": {"method": "POST", "secret": "unit-test-secret-0123456789abcdefghij"}, "next": "e"},
		{"id": "e", "type": "output", "config": {"value": {"$from": "t.q"}}},
	],
	"contract": {
		"input_schema": {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
		"output_schema": {"type": "object"},
		"applies_when": [],
		"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
		"limits": {
			"max_nodes": 200, "max_rows": 10000, "max_output_bytes": 1000000, "max_parallel_calls": 4,
			"max_foreach_iterations": 1000, "max_external_calls": 200, "max_writes": 100,
			"max_wall_time_ms": 300000, "fail_closed": True,
		},
	},
}


class TestFlowAsToolBinding(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		if getattr(frappe.flags, "currently_saving", None) is None:
			frappe.flags.currently_saving = []
		self.flow_id = f"_test-tool-{frappe.generate_hash(length=8)}"
		self.doc = frappe.get_doc(
			{"doctype": "Flow Definition", "flow_id": self.flow_id, "flow_name": "Tool flow", "status": "Draft",
			 "definition_json": json.dumps(GRAPH)}
		).insert(ignore_permissions=True)
		self.agent = self._agent()
		self.bindings = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for b in self.bindings:
			frappe.delete_doc("Agent Procedure Binding", b, force=1, ignore_permissions=True)
		frappe.delete_doc("Agent", self.agent, force=1, ignore_permissions=True)
		frappe.delete_doc("Flow Definition", self.doc.name, force=1, ignore_permissions=True)
		frappe.db.commit()

	def _agent(self):
		from huf.testing.factories import make_agent

		return make_agent().name

	def _bind(self, **kw):
		d = frappe.get_doc({"doctype": "Agent Procedure Binding", "agent": self.agent, "target_type": "Flow", "flow": self.flow_id, "enabled": 1, **kw})
		d.insert(ignore_permissions=True)
		self.bindings.append(d.name)
		return d

	def _expose(self, **kw):
		flow_api.publish_flow(self.flow_id)
		return exposure_api.set_flow_tool_exposure(self.flow_id, expose_as_tool=1, **kw)

	def test_draft_flow_cannot_be_exposed_and_reasons_are_shown(self):
		info = exposure_api.get_flow_tool_exposure(self.flow_id)
		self.assertFalse(info["eligible"])
		with self.assertRaises(frappe.ValidationError):
			exposure_api.set_flow_tool_exposure(self.flow_id, expose_as_tool=1)

	def test_bind_requires_opt_in(self):
		flow_api.publish_flow(self.flow_id)
		with self.assertRaises(frappe.ValidationError):
			self._bind()

	def test_expose_bind_and_invoke(self):
		res = self._expose(tool_name="lookup", tool_description="Look it up")
		self.assertTrue(res["eligible"])
		b = self._bind()
		self.assertEqual(b.flow_version, 1)
		self.assertEqual(b.procedure_id, self.flow_id)
		bound = get_bound_flows_for_agent(self.agent)
		self.assertEqual([x.tool_name for x in bound], ["flow__lookup"])
		self.assertEqual(get_bound_procedures_for_agent(self.agent), [])  # flows never leak into procedures
		out = invoke_bound_flow(bound[0], {"q": "hi"})
		self.assertTrue(out["ok"], out)
		self.assertEqual(out["status"], "Success")

	def test_invalid_input_refused(self):
		self._expose()
		self._bind()
		out = invoke_bound_flow(get_bound_flows_for_agent(self.agent)[0], {})
		self.assertEqual(out["status"], "invalid_input")

	def test_changed_flow_is_refused_not_run_on_current(self):
		self._expose()
		self._bind()
		bound = get_bound_flows_for_agent(self.agent)[0]
		g = copy.deepcopy(GRAPH)
		g["nodes"][1]["config"]["value"] = "changed"
		frappe.db.set_value("Flow Definition", self.doc.name, "definition_json", json.dumps(g))
		out = invoke_bound_flow(bound, {"q": "x"})
		self.assertEqual(out["status"], "version_mismatch")

	def test_unexposed_after_bind_is_refused(self):
		self._expose()
		self._bind()
		bound = get_bound_flows_for_agent(self.agent)[0]
		exposure_api.set_flow_tool_exposure(self.flow_id, expose_as_tool=0)
		self.assertEqual(get_bound_flows_for_agent(self.agent), [])
		self.assertEqual(invoke_bound_flow(bound, {"q": "x"})["status"], "not_exposed")

	def test_requires_approval(self):
		self._expose(tool_requires_approval=1)
		self._bind()
		bound = get_bound_flows_for_agent(self.agent)[0]
		self.assertEqual(invoke_bound_flow(bound, {"q": "x"})["status"], "approval_required")
		self.assertTrue(invoke_bound_flow(bound, {"q": "x"}, approved=True)["ok"])

	def test_caller_without_flows_capability_is_denied_at_call_time(self):
		self._expose()
		self._bind()
		bound = get_bound_flows_for_agent(self.agent)[0]
		user = make_user(f"nocap-{frappe.generate_hash(length=6)}@example.com", roles=[])
		frappe.set_user(user.name)
		out = invoke_bound_flow(bound, {"q": "x"})
		self.assertEqual(out["status"], "permission_denied")

	def test_non_writer_cannot_change_exposure(self):
		flow_api.publish_flow(self.flow_id)
		user = make_user(f"nowrite-{frappe.generate_hash(length=6)}@example.com", roles=[])
		frappe.set_user(user.name)
		with self.assertRaises(frappe.PermissionError):
			exposure_api.set_flow_tool_exposure(self.flow_id, expose_as_tool=1)

	def test_bad_tool_name_refused(self):
		flow_api.publish_flow(self.flow_id)
		with self.assertRaises(frappe.ValidationError):
			exposure_api.set_flow_tool_exposure(self.flow_id, expose_as_tool=1, tool_name="bad name")

	def test_backfill_patch_is_idempotent_and_default_is_procedure(self):
		from huf.patches.v1.backfill_agent_procedure_binding_target_type import execute

		self._expose()
		b = self._bind()
		execute()
		execute()
		self.assertEqual(frappe.db.get_value("Agent Procedure Binding", b.name, "target_type"), "Flow")

	def test_lazy_discovery_lists_and_loads_bound_flow(self):
		from huf.ai.tools import lazy_discovery

		self._expose()
		self._bind()
		tool = get_bound_flows_for_agent(self.agent)[0].tool_name
		kw = {"agent_name": self.agent}
		groups = json.loads(lazy_discovery.handle_list_tool_groups(**kw))
		self.assertIn(lazy_discovery.FLOW_GROUP_NAME, [g["service"] for g in groups])
		described = json.loads(lazy_discovery.handle_describe_tool_group(lazy_discovery.FLOW_GROUP_NAME, **kw))
		self.assertEqual([d["tool_name"] for d in described], [tool])
		loaded = json.loads(lazy_discovery.handle_load_tools([tool, "flow__nope"], **kw))
		self.assertEqual([a["tool_name"] for a in loaded["accepted"]], [tool])
		self.assertEqual(loaded["rejected"], ["flow__nope"])
