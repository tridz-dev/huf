# Copyright (c) 2026, Huf and Contributors
# See license.txt

"""T1: MCP tool sync defaults and tool-list assembly on a real DB, against the local fake MCP server (no LLM).

Draft-override plumbing itself is covered by test_agent_draft_overrides_k3; this file asserts only what the
model would be handed: the assembled FunctionTool list for synced MCP Server Tool rows, including an
unsaved (draft) Agent MCP row, and the approval defaults written by sync.

Run: bench --site <site> run-tests --module huf.ai.tests.test_mcp_tool_assembly_db
"""

import threading
import unittest
from http.server import ThreadingHTTPServer

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import mcp_client as mc
from huf.ai.agent import agent_form_api
from huf.ai.tests import test_mcp_server_fake_e2e as fake
from huf.testing.factories import make_agent, make_mcp_server


class TestMcpToolAssemblyDb(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), fake._Handler)
		cls.httpd.daemon_threads = True
		ready = threading.Event()

		def run():
			ready.set()
			cls.httpd.serve_forever(poll_interval=0.05)

		cls.thread = threading.Thread(target=run, daemon=True)
		cls.thread.start()
		assert ready.wait(5)
		cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}/mcp"

	@classmethod
	def tearDownClass(cls):
		cls.httpd.shutdown()
		cls.httpd.server_close()
		cls.thread.join(5)
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		fake.STATE.reset()
		self.mcp = make_mcp_server(server_url=self.url, auth_type="none", timeout_seconds=5)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _sync(self):
		out = mc.sync_mcp_server_tools(self.mcp.name)
		self.assertTrue(out["success"], out)
		return out, frappe.get_doc("MCP Server", self.mcp.name)

	def test_sync_defaults_requires_approval_for_non_read_only_only(self):
		out, doc = self._sync()
		rows = {r.tool_name: r for r in doc.tools}
		self.assertEqual(set(rows), {"echo", "write_thing", "bare"})
		self.assertEqual(rows["echo"].requires_approval, 0)
		self.assertEqual(rows["echo"].read_only_hint, 1)
		self.assertEqual(rows["write_thing"].requires_approval, 1)
		self.assertEqual(rows["write_thing"].destructive_hint, 1)
		self.assertEqual(rows["bare"].requires_approval, 1)  # no annotations: not read-only
		self.assertEqual(sorted(out["requires_approval"]), ["bare", "write_thing"])
		self.assertEqual(out["tool_count"], 3)

	def test_resync_keeps_admin_approval_choice_and_drops_removed_tools(self):
		_, doc = self._sync()
		for r in doc.tools:
			if r.tool_name == "write_thing":
				r.requires_approval = 0
				r.enabled = 0
		doc.save(ignore_permissions=True)
		fake.STATE.tools = [t for t in fake.TOOLS if t["name"] != "bare"]
		_, doc = self._sync()
		rows = {r.tool_name: r for r in doc.tools}
		self.assertEqual(set(rows), {"echo", "write_thing"})
		self.assertEqual(rows["write_thing"].requires_approval, 0)
		self.assertEqual(rows["write_thing"].enabled, 0)

	def test_assembly_lists_only_enabled_synced_tools(self):
		_, doc = self._sync()
		for r in doc.tools:
			if r.tool_name == "bare":
				r.enabled = 0
		doc.save(ignore_permissions=True)
		agent = make_agent()
		agent.append("agent_mcp_server", {"mcp_server": self.mcp.name, "enabled": 1})
		names = sorted(t.name for t in mc.create_mcp_tools(agent))
		self.assertEqual(names, ["echo", "write_thing"])

	def test_unsaved_draft_mcp_row_reaches_assembly_and_saved_agent_stays_clean(self):
		self._sync()
		agent = make_agent()
		cleaned = agent_form_api._clean_overrides({"agent_mcp_server": [{"mcp_server": self.mcp.name}]})
		agent_form_api._validate_draft_overrides(cleaned)
		draft = agent_form_api.apply_draft_overrides(frappe.get_doc("Agent", agent.name), cleaned)
		self.assertEqual(sorted(t.name for t in mc.create_mcp_tools(draft)), ["bare", "echo", "write_thing"])
		self.assertEqual(frappe.get_doc("Agent", agent.name).agent_mcp_server, [])
		self.assertEqual(mc.create_mcp_tools(frappe.get_doc("Agent", agent.name)), [])

	def test_disabled_agent_link_and_disabled_server_contribute_nothing(self):
		self._sync()
		agent = make_agent()
		agent.append("agent_mcp_server", {"mcp_server": self.mcp.name, "enabled": 0})
		self.assertEqual(mc.create_mcp_tools(agent), [])
		agent.agent_mcp_server[0].enabled = 1
		frappe.db.set_value("MCP Server", self.mcp.name, "enabled", 0)
		self.assertEqual(mc.create_mcp_tools(agent), [])

	def test_sync_failure_returns_error_and_leaves_rows_untouched(self):
		_, doc = self._sync()
		before = sorted(r.tool_name for r in doc.tools)
		frappe.db.set_value("MCP Server", self.mcp.name, "server_url", "http://127.0.0.1:1/mcp")
		out = mc.sync_mcp_server_tools(self.mcp.name)
		self.assertFalse(out["success"])
		self.assertTrue(out["error"])
		after = sorted(r.tool_name for r in frappe.get_doc("MCP Server", self.mcp.name).tools)
		self.assertEqual(before, after)


if __name__ == "__main__":
	unittest.main()
