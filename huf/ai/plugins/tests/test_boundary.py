"""Restricted trust boundary for declarative plugins (T08-PR11). Needs a bench site.

bench --site SITE run-tests --app huf --module huf.ai.plugins.tests.test_boundary
"""

import json
import unittest
from unittest import mock

import frappe

from huf.ai.app_seeding import loaders
from huf.ai.plugins import boundary as b
from huf.ai.tools import http_operation as ho

PID = "com.acme.bndtest"
TAG = b.TOOL_TAG_PREFIX + PID
TOOL = "bnd_test_tool"
USER = "bnd-test-user@example.com"


def manifest(**kw):
	m = {"manifest_version": 1, "id": PID, "type": "integration_package", "name": "Bnd", "version": "1.0.0",
		 "capabilities_required": {"network_origins": ["https://api.example.com"]}}
	m.update(kw)
	return m


def tool_data(**kw):
	d = {
		"tool_name": TOOL, "description": "t", "tool_type": "Miscellaneous", "types": "HTTP Operation",
		"http_method": "GET", "http_path_template": "/items", "base_url": "https://api.example.com",
		"http_operation_def": json.dumps({"input_schema": {"type": "object", "properties": {}}}),
		"source_app": TAG, "source_file": "x.json",
	}
	d.update(kw)
	return d


class TestStaticBoundary(unittest.TestCase):
	"""Pure validation; no records."""

	def test_trust_levels(self):
		self.assertEqual(b.trust_level_for("app", "huf"), b.TRUST_CORE)
		self.assertEqual(b.trust_level_for("app", "acme"), b.TRUST_APP)
		for src in ("upload", "catalogue", "git", None):
			self.assertEqual(b.trust_level_for(src), b.TRUST_DECLARATIVE)

	def test_function_path_rejected_anywhere(self):
		for m in (
			manifest(hooks={"on_install": ["acme.x.run"]}, provides={"tools": [{"function_path": "os.system"}]}),
			{"a": [{"b": {"function_path": "x.y"}}]},
		):
			self.assertTrue(any("function_path" in v for v in b.manifest_violations(m)))
		with self.assertRaises(b.BoundaryViolation):
			b.enforce_manifest(manifest(provides={"tools": [{"function_path": "x.y"}]}), "upload")

	def test_forbidden_tool_types(self):
		for t in ("App Provided", "Custom Function", "Code Execution", "Run Agent", "SSH", "Docker"):
			self.assertTrue(b.tool_data_violations({"types": t}), t)
		self.assertEqual(b.tool_data_violations({"types": "HTTP Operation"}), [])

	def test_local_mcp_and_frappe_app_rejected(self):
		self.assertTrue(b.tool_data_violations({"mcp_server": "x", "command": "/bin/sh"}))
		self.assertTrue(b.tool_data_violations({"server_url": "x", "transport_type": "stdio"}))
		self.assertFalse(b.tool_data_violations({"server_url": "https://m", "transport_type": "http"}))
		self.assertTrue(b.manifest_violations(manifest(type="frappe_app")))

	def test_trusted_app_not_restricted(self):
		m = manifest(type="frappe_app", hooks={"x": ["acme.mod.fn"]})
		self.assertEqual(b.enforce_manifest(m, "app", "acme"), b.TRUST_APP)

	def test_harden_write_tool_forces_confirmation(self):
		out = b.harden_tool_data(tool_data(http_method="POST", requires_confirmation=0, allowed_for_guest=1),
								 b.TRUST_DECLARATIVE)
		self.assertEqual((out["requires_confirmation"], out["allowed_for_guest"], out["is_outbound"]), (1, 0, 1))
		self.assertNotIn("requires_confirmation", b.harden_tool_data(tool_data(), b.TRUST_DECLARATIVE))
		self.assertEqual(b.harden_tool_data({"types": "POST"}, b.TRUST_APP), {"types": "POST"})
		with self.assertRaises(b.BoundaryViolation):
			b.harden_tool_data({"types": "Code Execution"}, b.TRUST_DECLARATIVE)

	def test_origin_matching(self):
		ok = ["https://api.example.com"]
		self.assertTrue(b.origin_allowed("https://api.example.com/v1/x", ok))
		self.assertTrue(b.origin_allowed("https://API.example.com:443/x", ok))
		for bad in ("https://evil.com/x", "http://api.example.com/x", "https://api.example.com:8443/",
					"https://api.example.com.evil.com/", "ftp://api.example.com/"):
			self.assertFalse(b.origin_allowed(bad, ok), bad)
		self.assertFalse(b.origin_allowed("https://api.example.com/", None))

	def test_skill_tool_references(self):
		with mock.patch.object(b, "core_tool_allowlist", return_value={"get_weather"}):
			issues, mcp = b.skill_violations(
				{"skill_tools": [{"tool": "own"}, {"tool": "get_weather"}, {"tool": "delete_everything"}],
				 "skill_mcp_servers": [{"mcp_server": "m1"}]}, ["own"])
		self.assertEqual(len(issues), 1)
		self.assertIn("delete_everything", issues[0])
		self.assertTrue(mcp)


class TestBoundaryIntegration(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._conf = dict(frappe.conf)
		frappe.conf[ho.FLAG] = 1
		self.cleanup()

	def tearDown(self):
		self.cleanup()
		frappe.conf.clear()
		frappe.conf.update(self._conf)
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def cleanup(self):
		if frappe.db.exists(b.PLUGIN, PID):
			frappe.delete_doc(b.PLUGIN, PID, force=True, ignore_permissions=True)
		if frappe.db.exists("Agent Tool Function", TOOL):
			frappe.delete_doc("Agent Tool Function", TOOL, force=True, ignore_permissions=True)

	def make_plugin(self, source="upload", status="Pending Approval", granted=None):
		doc = frappe.get_doc({
			"doctype": b.PLUGIN, "plugin_id": PID, "plugin_type": "integration_package", "version": "1.0.0",
			"source": source, "status": status, "manifest": json.dumps(manifest()),
			"granted_capabilities": json.dumps(granted or {}),
		})
		doc.insert(ignore_permissions=True)
		return doc

	def seed_tool(self, **kw):
		return loaders.upsert_tool(tool_data(**kw), TAG, "x.json")

	def test_trust_level_derived_and_not_promotable(self):
		doc = self.make_plugin()
		self.assertEqual(doc.trust_level, b.TRUST_DECLARATIVE)
		doc.trust_level = b.TRUST_APP
		with self.assertRaises(b.BoundaryViolation):
			doc.save(ignore_permissions=True)

	def test_existing_app_plugin_gets_trusted_level(self):
		self.assertEqual(self.make_plugin(source="app", status="Installed").trust_level, b.TRUST_APP)

	def test_grants_pending_until_each_approved(self):
		self.make_plugin()
		self.assertEqual(b.pending_grants(frappe.get_doc(b.PLUGIN, PID)), {"network_origins": ["https://api.example.com"]})
		with self.assertRaises(b.BoundaryViolation):
			b.approve_grants(PID, {"network_origins": ["https://evil.com"]})
		res = b.approve_grants(PID, {"network_origins": ["https://api.example.com"]})
		self.assertEqual(res["status"], "Installed")
		self.assertEqual(res["pending"], {})

	def test_approve_requires_system_manager(self):
		self.make_plugin()
		if not frappe.db.exists("User", USER):
			frappe.get_doc({"doctype": "User", "email": USER, "first_name": "Bnd", "send_welcome_email": 0}).insert(
				ignore_permissions=True)
		frappe.set_user(USER)
		with self.assertRaises(frappe.PermissionError):
			b.approve_grants(PID)

	def test_mcp_rows_need_approval(self):
		self.make_plugin(status="Installed", granted={"network_origins": ["https://api.example.com"]})
		pending = b.request_mcp_approval(PID, ["mcp-one"])
		self.assertEqual(pending, {b.MCP_GRANT: ["mcp-one"]})
		self.assertEqual(frappe.db.get_value(b.PLUGIN, PID, "status"), "Pending Approval")
		self.assertEqual(b.approve_grants(PID)["status"], "Installed")

	def test_seeded_write_tool_forced_to_confirmation(self):
		self.make_plugin()
		ok, info = self.seed_tool(http_method="POST", requires_confirmation=0)
		self.assertTrue(ok, info)
		self.assertEqual(frappe.db.get_value("Agent Tool Function", TOOL, "requires_confirmation"), 1)

	def test_seeded_function_path_rejected(self):
		self.make_plugin()
		ok, info = self.seed_tool(types="Custom Function", function_path="frappe.ping")
		self.assertFalse(ok)
		self.assertIn("function_path", info)
		self.assertFalse(frappe.db.exists("Agent Tool Function", TOOL))

	def test_update_cannot_drop_confirmation(self):
		self.make_plugin()
		self.assertTrue(self.seed_tool(http_method="POST")[0])
		ok, info = self.seed_tool(http_method="GET", requires_confirmation=0)
		self.assertFalse(ok)
		self.assertIn("requires_confirmation", info)
		self.assertEqual(frappe.db.get_value("Agent Tool Function", TOOL, "requires_confirmation"), 1)

	def test_trusted_app_update_keeps_warning_behaviour(self):
		self.make_plugin(source="app", status="Installed")
		self.assertTrue(self.seed_tool(requires_confirmation=1)[0])
		ok, info = self.seed_tool(requires_confirmation=0)
		self.assertTrue(ok)
		self.assertTrue(info and info.get("warnings"))

	def _invoke(self):
		with mock.patch("huf.ai.http_handler._run_http_request",
						return_value={"success": True, "status_code": 200, "data": {"ok": 1}}) as run:
			return ho.invoke_http_operation(TOOL), run

	def test_runtime_origin_blocked_until_approved(self):
		self.make_plugin()
		self.assertTrue(self.seed_tool()[0])
		res, run = self._invoke()
		self.assertTrue(res.get("denied"))
		run.assert_not_called()
		b.approve_grants(PID)
		res, run = self._invoke()
		self.assertTrue(res["success"], res)
		run.assert_called_once()

	def test_runtime_edit_of_base_url_cannot_widen(self):
		self.make_plugin(status="Installed", granted={"network_origins": ["https://api.example.com"]})
		self.assertTrue(self.seed_tool()[0])
		frappe.db.set_value("Agent Tool Function", TOOL, "base_url", "https://evil.example.org")
		res, run = self._invoke()
		self.assertTrue(res.get("denied"))
		self.assertIn("outside", res["error"])
		run.assert_not_called()

	def test_redirect_to_unapproved_origin_blocked(self):
		self.make_plugin(status="Installed", granted={"network_origins": ["https://api.example.com"]})
		self.assertTrue(self.seed_tool()[0])
		from huf.ai import http_handler as hh

		redirect = mock.Mock(status_code=302, headers={"Location": "https://evil.example.org/x"})
		with mock.patch.object(hh, "resolve_public_ips", return_value=(["93.184.216.34"], None)), \
			mock.patch.object(hh, "_send", return_value=redirect) as send:
			res = hh._run_http_request("GET", "https://api.example.com/items", tool_name=TOOL)
		self.assertFalse(res["success"])
		self.assertIn("Redirect blocked", res["error"])
		self.assertEqual(send.call_count, 1)

	def test_missing_plugin_denies(self):
		self.make_plugin(status="Installed", granted={"network_origins": ["https://api.example.com"]})
		self.assertTrue(self.seed_tool()[0])
		frappe.delete_doc(b.PLUGIN, PID, force=True, ignore_permissions=True)
		res, run = self._invoke()
		self.assertTrue(res.get("denied"))
		run.assert_not_called()

	def test_untrusted_source_flag(self):
		self.make_plugin()
		self.assertTrue(b.is_untrusted_source(TAG))
		self.assertFalse(b.is_untrusted_source("acme"))

	def test_unknown_type_not_coerced_to_app_provided(self):
		self.make_plugin()
		ok, info = self.seed_tool(types="Totally Unknown")
		self.assertFalse(ok)
		self.assertIn("not allowed", info)
		self.assertFalse(frappe.db.exists("Agent Tool Function", TOOL))
