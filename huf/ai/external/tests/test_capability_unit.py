# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Bench-less unit tests for the published-capability MCP gateway (T07-PR11).

Run: python -m pytest huf/ai/external/tests/test_capability_unit.py
"""

import logging
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.external import audit
from huf.ai.external import capabilities as caps
from huf.ai.external import dispatch


def _rpc(method, rpc_id=1, **extra):
	return dispatch.handle_message(None, {"jsonrpc": "2.0", "id": rpc_id, "method": method, **extra})


class TestCapabilityUnit(unittest.TestCase):
	def test_strip_reserved_removes_identity_and_permission_keys(self):
		clean, stripped = caps.strip_reserved(
			{"q": 1, "user": "Administrator", "ignore_permissions": True, "run_id": "x", "__proto": 1}
		)
		self.assertEqual(clean, {"q": 1})
		self.assertEqual(stripped, ["__proto", "ignore_permissions", "run_id", "user"])

	def test_strip_reserved_rejects_non_object(self):
		with self.assertRaises(caps.CapabilityError) as cm:
			caps.strip_reserved(["a"])
		self.assertEqual(cm.exception.code, "invalid_arguments")
		self.assertEqual(caps.strip_reserved(None), ({}, []))

	def test_tool_registry_has_no_approval_tool(self):
		self.assertEqual(set(dispatch.TOOLS), {"huf_discover", "huf_invoke"})
		for tool in dispatch.list_tools():
			self.assertNotIn("approv", tool["name"])
			self.assertEqual(tool["inputSchema"]["type"], "object")

	def test_jsonrpc_envelope_errors(self):
		bad = dispatch.handle_message(None, {"method": "ping", "id": 1})
		self.assertEqual(bad["error"]["code"], dispatch.INVALID_REQUEST)
		self.assertEqual(_rpc("nope")["error"]["code"], dispatch.METHOD_NOT_FOUND)
		self.assertEqual(_rpc("ping"), {"jsonrpc": "2.0", "id": 1, "result": {}})
		unknown = _rpc("tools/call", 3, params={"name": "approve"})
		self.assertEqual(unknown["error"]["code"], dispatch.INVALID_PARAMS)
		with patch.dict(frappe.conf, {"huf_mcp_publish_skills": 0}):  # tools only, whatever the site sets
			init = _rpc("initialize", 4)
		self.assertEqual(init["result"]["capabilities"], {"tools": {"listChanged": False}})

	# ---- findings from the live run against the real endpoint
	def _call(self, name, arguments=None):
		return _rpc("tools/call", params={"name": name, "arguments": arguments})

	def test_unhashable_tool_name_is_invalid_params_not_a_crash(self):
		for bad in (["huf_invoke"], {"a": 1}, 5, None):
			self.assertEqual(self._call(bad)["error"]["code"], dispatch.INVALID_PARAMS)

	def test_tool_arguments_are_checked_against_the_declared_schema(self):
		cases = [
			("huf_discover", {"limit": "abc"}),
			("huf_discover", {"query": {"a": 1}}),
			("huf_discover", {"limit": 0}),
			("huf_discover", {"nope": 1}),
			("huf_invoke", {}),
			("huf_invoke", {"capability": "a" * 5000}),
			("huf_invoke", {"capability": {"a": 1}}),
			("huf_invoke", {"capability": "x", "arguments": "no"}),
			("huf_invoke", {"capability": "x", "idempotency_key": 5}),
		]
		for name, args in cases:
			result = self._call(name, args)["result"]
			self.assertTrue(result["isError"], (name, args))
			self.assertEqual(result["structuredContent"]["error"]["code"], "invalid_arguments", (name, args))

	def test_not_found_message_does_not_echo_a_long_key(self):
		self.assertLess(len(caps._not_found("a" * 5000).message), 120)

	def test_audit_lines_are_written_at_info_even_when_frappe_logs_at_error(self):
		"""Frappe's default level is WARNING/ERROR; every audit line is INFO and was being dropped."""
		seen = []

		class Capture(logging.Handler):
			def emit(self, record):
				seen.append(record.getMessage())

		logger = logging.getLogger("t07-audit-level-test")
		logger.handlers, logger.propagate = [Capture()], False
		logger.setLevel(logging.ERROR)
		with patch.object(frappe, "logger", return_value=logger):
			record = audit.emit("discover", None, count=1)
		self.assertEqual(record["event"], "discover")
		self.assertEqual(len(seen), 1)
		self.assertIn('"event": "discover"', seen[0])

	def test_agent_the_caller_may_not_run_is_not_readable_and_so_not_listed(self):
		doc = SimpleNamespace(target_type="Agent", target_name="A1")
		db = MagicMock()
		db.exists.return_value = True
		with (
			patch.object(frappe, "db", db),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "get_doc", return_value=SimpleNamespace(name="A1")),
			patch.object(frappe.local, "session", SimpleNamespace(user="u@example.com"), create=True),
			patch("huf.ai.agent.access.check_agent_access", return_value=False) as check,
		):
			self.assertFalse(caps._target_readable(doc))
			check.return_value = True
			self.assertTrue(caps._target_readable(doc))
