"""Live-bench integration tests for the v1 read-only catalogue endpoints.

Run on a bench:
    bench --site <site> run-tests --module huf.api.v1.endpoints.catalogue.tests.test_catalogue_integration
"""

import json
import uuid

import frappe
from frappe.tests import IntegrationTestCase

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints.catalogue import api
from huf.api.v1.errors import AuthorizationError, NotFoundError, ValidationError
from huf.huf.doctype.flow_definition.test_flow_definition import _ensure_saving_flag, _valid_definition
from huf.testing import factories as f

SECRET = "sk-SUPER-SECRET-VALUE"  # noqa: S105
TAG = uuid.uuid4().hex[:8]


def _ctx(user, scopes=None):
	return RequestContext(
		user=user,
		auth_mode=AuthMode.API_KEY if scopes is not None else AuthMode.SESSION,
		credential_scopes=scopes,
	)


def _call(fn, user, *args, scopes=None, **form):
	frappe.set_user(user)
	frappe.local.form_dict = frappe._dict(form)
	try:
		return fn(_ctx(user, scopes), *args)
	finally:
		frappe.set_user("Administrator")


class TestCatalogueApi(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		_ensure_saving_flag()
		cls.huf_user = f.make_user(roles=("Huf User",)).name
		cls.outsider = f.make_user(roles=()).name
		cls.provider = f.make_ai_provider(
			api_key=SECRET, api_base_url="https://u:pw@api.example.com/v1?key=LEAK"
		)
		cls.mcp = f.make_mcp_server(
			server_url="https://mcp.example.com/sse?token=LEAK",
			auth_type="custom_header",
			auth_header_name="X-Key",
			auth_header_value=SECRET,
		)
		cls.tool = f.make_agent_tool_function()
		cls.flow = frappe.get_doc(
			{
				"doctype": "Flow Definition",
				"flow_id": f"t07pr4-flow-{TAG}",
				"flow_name": f"T07 PR4 Flow {TAG}",
				"definition_json": json.dumps(_valid_definition(f"t07pr4-flow-{TAG}")),
				"status": "Draft",
			}
		).insert(ignore_permissions=True)
		cls.procedure = frappe.get_doc(
			{
				"doctype": "Agent Procedure",
				"procedure_id": f"t07pr4-proc-{TAG}",
				"procedure_name": f"T07 PR4 Proc {TAG}",
				"definition_json": json.dumps({"steps": []}),
				"input_schema": json.dumps({"type": "object"}),
			}
		).insert(ignore_permissions=True)
		cls.skill = frappe.get_doc(
			{
				"doctype": "Skill",
				"title": f"T07 PR4 Skill {TAG}",
				"status": "Active",
				"source_type": "Local",
				"instructions": SECRET,
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for dt, name in [
			("AI Provider", cls.provider.name),
			("MCP Server", cls.mcp.name),
			("Agent Tool Function", cls.tool.name),
			("Flow Definition", cls.flow.name),
			("Agent Procedure", cls.procedure.name),
			("Skill", cls.skill.name),
			("User", cls.huf_user),
			("User", cls.outsider),
		]:
			try:
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
			except Exception:  # noqa: BLE001 -- best-effort cleanup (e.g. Contact deadlocks)
				frappe.db.rollback()
		frappe.db.commit()
		super().tearDownClass()

	# -- happy paths -----------------------------------------------------------

	def test_list_and_get_each_resource(self):
		cases = [
			(api.handle_list_tools, api.handle_get_tool, self.tool.name),
			(api.handle_list_mcp_servers, api.handle_get_mcp_server, self.mcp.name),
			(api.handle_list_providers, api.handle_get_provider, self.provider.name),
			(api.handle_list_flows, api.handle_get_flow, self.flow.name),
			(api.handle_list_procedures, api.handle_get_procedure, self.procedure.name),
			(api.handle_list_skills, api.handle_get_skill, self.skill.name),
		]
		for lister, getter, name in cases:
			page = _call(lister, "Administrator", limit="100", q=name)
			self.assertIn(name, [i["id"] for i in page["items"]], lister.__name__)
			self.assertEqual(_call(getter, "Administrator", name)["id"], name)

	def test_gateways_list_works(self):
		page = _call(api.handle_list_gateways, "Administrator")
		self.assertIn("items", page)

	def test_pagination_has_more_and_cursor(self):
		first = _call(api.handle_list_providers, "Administrator", limit="1")
		self.assertEqual(len(first["items"]), 1)
		if first["has_more"]:
			self.assertEqual(first["next_cursor"], "1")
			second = _call(api.handle_list_providers, "Administrator", limit="1", offset=first["next_cursor"])
			self.assertNotEqual(first["items"][0]["id"], second["items"][0]["id"])

	def test_search_and_filter(self):
		found = _call(api.handle_list_flows, "Administrator", q=f"T07 PR4 Flow {TAG}")
		self.assertEqual([i["id"] for i in found["items"]], [self.flow.name])
		none = _call(api.handle_list_flows, "Administrator", q=f"T07 PR4 Flow {TAG}", status="Published")
		self.assertEqual(none["items"], [])

	def test_invalid_paging_is_validation_error(self):
		with self.assertRaises(ValidationError):
			_call(api.handle_list_flows, "Administrator", limit="abc")

	# -- secrets / allow-lists ---------------------------------------------------

	def test_provider_has_api_key_only(self):
		data = _call(api.handle_get_provider, "Administrator", self.provider.name)
		self.assertTrue(data["has_api_key"])
		blob = json.dumps(data)
		self.assertNotIn(SECRET, blob)
		self.assertNotIn("LEAK", blob)
		self.assertNotIn("pw@", blob)

	def test_mcp_server_masks_credentials_and_url_query(self):
		data = _call(api.handle_get_mcp_server, "Administrator", self.mcp.name)
		self.assertTrue(data["has_credentials"])
		blob = json.dumps(data)
		self.assertNotIn(SECRET, blob)
		self.assertNotIn("LEAK", blob)
		self.assertEqual(data["server_url"], "https://mcp.example.com/sse")

	def test_flow_and_skill_do_not_leak_definition_or_instructions(self):
		blob = json.dumps(_call(api.handle_get_flow, "Administrator", self.flow.name))
		self.assertNotIn("test-webhook-secret", blob)
		blob += json.dumps(_call(api.handle_get_skill, "Administrator", self.skill.name))
		self.assertNotIn(SECRET, blob)
		self.assertNotIn("definition_json", blob)

	def test_procedure_detail_exposes_input_schema(self):
		data = _call(api.handle_get_procedure, "Administrator", self.procedure.name)
		stored = frappe.db.get_value("Agent Procedure", self.procedure.name, "input_schema")
		self.assertEqual(data["input_schema"], json.loads(stored) if stored else None)
		self.assertIn("output_schema", data)

	# -- permission denial -------------------------------------------------------

	def test_user_without_role_gets_not_found_on_get(self):
		with self.assertRaises(NotFoundError):
			_call(api.handle_get_flow, self.outsider, self.flow.name)

	def test_user_without_role_sees_empty_or_denied_list(self):
		try:
			page = _call(api.handle_list_flows, self.outsider)
		except frappe.PermissionError:
			return
		self.assertEqual(page["items"], [])

	def test_skill_requires_system_manager(self):
		# Skill read is System Manager only: a Huf User must not see it, even with a full-scope key.
		with self.assertRaises(NotFoundError):
			_call(api.handle_get_skill, self.huf_user, self.skill.name)

	def test_missing_and_forbidden_are_indistinguishable(self):
		with self.assertRaises(NotFoundError) as missing:
			_call(api.handle_get_skill, self.huf_user, "no-such-skill")
		with self.assertRaises(NotFoundError) as forbidden:
			_call(api.handle_get_skill, self.huf_user, self.skill.name)
		self.assertEqual(type(missing.exception), type(forbidden.exception))

	def test_huf_user_can_read_tools(self):
		self.assertEqual(_call(api.handle_get_tool, self.huf_user, self.tool.name)["id"], self.tool.name)

	# -- credential scopes ---------------------------------------------------------

	def test_api_key_without_scope_is_denied(self):
		with self.assertRaises(AuthorizationError):
			_call(api.handle_list_flows, "Administrator", scopes=["agents:read"])
		with self.assertRaises(AuthorizationError):
			_call(api.handle_get_provider, "Administrator", self.provider.name, scopes=["tools:read"])
		with self.assertRaises(AuthorizationError):
			_call(api.handle_health, "Administrator", scopes=["flows:read"])

	def test_api_key_with_matching_scope_allowed(self):
		page = _call(api.handle_list_flows, "Administrator", scopes=["flows:read"])
		self.assertIn("items", page)

	# -- monitoring ------------------------------------------------------------------

	def test_monitoring_health_shape(self):
		data = _call(api.handle_health, "Administrator", window_hours="48")
		counts = data["runs"]
		# The window can also include older runs with blank or legacy statuses.
		self.assertLessEqual({"queued", "running", "completed", "failed"}, counts.keys())
		self.assertEqual(data["total_runs"], sum(counts.values()))
		expected_rate = round(counts["failed"] / data["total_runs"], 4) if data["total_runs"] else 0.0
		self.assertEqual(data["failure_rate"], expected_rate)
		self.assertEqual(data["window_hours"], 48)

	def test_monitoring_rejects_bad_window(self):
		with self.assertRaises(ValidationError):
			_call(api.handle_health, "Administrator", window_hours="0")
		with self.assertRaises(ValidationError):
			_call(api.handle_failed_runs, "Administrator", window_hours="zzz")

	def test_failed_runs_lists_failures_only_and_truncates(self):
		agent = f.make_agent()
		run = frappe.get_doc(
			{
				"doctype": "Agent Run",
				"agent": agent.name,
				"status": "Failed",
				"error_code": "boom",
				"error_message": "x" * 2000,
			}
		).insert(ignore_permissions=True)
		ok = frappe.get_doc({"doctype": "Agent Run", "agent": agent.name, "status": "Success"}).insert(
			ignore_permissions=True
		)
		try:
			page = _call(api.handle_failed_runs, "Administrator", agent_id=agent.name)
			ids = [i["id"] for i in page["items"]]
			self.assertIn(run.name, ids)
			self.assertNotIn(ok.name, ids)
			item = next(i for i in page["items"] if i["id"] == run.name)
			self.assertEqual(item["status"], "failed")
			self.assertEqual(len(item["error_message"]), 500)
		finally:
			frappe.delete_doc("Agent Run", run.name, force=True, ignore_permissions=True)
			frappe.delete_doc("Agent Run", ok.name, force=True, ignore_permissions=True)
			frappe.delete_doc("Agent", agent.name, force=True, ignore_permissions=True)

	def test_failed_runs_hidden_from_non_owner(self):
		agent = f.make_agent()
		run = frappe.get_doc({"doctype": "Agent Run", "agent": agent.name, "status": "Failed"}).insert(
			ignore_permissions=True
		)
		try:
			try:
				page = _call(api.handle_failed_runs, self.huf_user, agent_id=agent.name)
			except AuthorizationError:
				return
			self.assertNotIn(run.name, [i["id"] for i in page["items"]])
		finally:
			frappe.delete_doc("Agent Run", run.name, force=True, ignore_permissions=True)
			frappe.delete_doc("Agent", agent.name, force=True, ignore_permissions=True)

	# -- regression: pre-existing routes still resolve ----------------------------------

	def test_existing_routes_unchanged(self):
		from huf.api.v1 import registry

		for path, op in [("agents", "listAgents"), ("runs/r1", "getRun"), ("me", "me"), ("ping", "ping")]:
			self.assertEqual(registry.match(path, "GET")[0].operation_id, op)
