# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Bench-less unit tests for the published-capability MCP gateway (T07-PR11).

Run: python -m pytest huf/ai/external/tests/test_capability_unit.py
"""

import unittest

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
		init = _rpc("initialize", 4)
		self.assertEqual(init["result"]["capabilities"], {"tools": {"listChanged": False}})
