# Copyright (c) 2026, Huf and Contributors
# See license.txt

"""T0: pure MCP client helpers (no DB, no network, no LLM).

Covers error classification, tool-name sanitising/collisions, header building, untrusted-result marking
and the tool-row to FunctionTool assembly in create_mcp_tools, all on fakes.
"""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx

from huf.ai import mcp_client as mc
from huf.ai.mcp_support import errors as er


def _status_error(code, text="", headers=None):
	req = httpx.Request("POST", "https://mcp.example.com/mcp")
	resp = httpx.Response(code, text=text, headers=headers or {}, request=req)
	return httpx.HTTPStatusError(f"Client error '{code}'", request=req, response=resp)


class _Group(Exception):
	def __init__(self, *excs):
		super().__init__("group")
		self.exceptions = list(excs)


class TestErrorClassification(unittest.TestCase):
	def test_status_code_detected_in_message_and_nested(self):
		self.assertTrue(er._has_status_code(_status_error(401), "401"))
		self.assertTrue(er._has_status_code(_Group(ValueError("x"), _status_error(403)), "403"))
		self.assertFalse(er._has_status_code(ValueError("fine"), "401"))

	def test_format_error_includes_response_body_and_flattens_groups(self):
		msg = er._format_mcp_error(_status_error(404, text="no such tool"))
		self.assertIn("404", msg)
		self.assertIn("(Response: no such tool)", msg)
		self.assertEqual(er._format_mcp_error(_Group(ValueError("a"), ValueError("b"))), "a | b")

	def test_format_error_survives_unreadable_streaming_body(self):
		exc = _status_error(500)
		exc.response = MagicMock()
		type(exc.response).text = property(lambda self: (_ for _ in ()).throw(RuntimeError("stream")))
		self.assertIn("500", er._format_mcp_error(exc))

	def test_timeout_detection(self):
		self.assertTrue(er._is_timeout_error(TimeoutError()))
		self.assertTrue(er._is_timeout_error(asyncio.TimeoutError()))
		self.assertTrue(er._is_timeout_error(httpx.ReadTimeout("slow")))
		self.assertTrue(er._is_timeout_error(_Group(ValueError(), httpx.ConnectTimeout("t"))))
		self.assertFalse(er._is_timeout_error(ValueError("no")))

	def test_retryable_status_is_429_and_5xx_only(self):
		for code in (429, 500, 502, 503, 599):
			self.assertTrue(er._is_retryable_status(_status_error(code)), code)
		for code in (400, 401, 403, 404):
			self.assertFalse(er._is_retryable_status(_status_error(code)), code)

	def test_retry_after_parsing(self):
		self.assertEqual(er._extract_retry_after_seconds(_status_error(429, headers={"Retry-After": "7"})), 7.0)
		self.assertEqual(er._extract_retry_after_seconds(_status_error(429, headers={"Retry-After": "-3"})), 0.0)
		self.assertIsNone(er._extract_retry_after_seconds(_status_error(429, headers={"Retry-After": "Wed, 21 Oct"})))
		self.assertIsNone(er._extract_retry_after_seconds(_status_error(429)))
		self.assertEqual(
			er._extract_retry_after_seconds(_Group(ValueError(), _status_error(503, headers={"retry-after": "2"}))), 2.0
		)

	def test_generic_error_detection(self):
		self.assertTrue(er._is_generic_mcp_error(Exception("Server returned an error response")))
		self.assertTrue(er._is_generic_mcp_error(_Group(Exception("Server returned an error response"))))
		self.assertFalse(er._is_generic_mcp_error(Exception("boom")))


class TestToolNames(unittest.TestCase):
	def test_safe_name_namespace_sanitise_and_truncate(self):
		plain = SimpleNamespace(tool_namespace=None)
		ns = SimpleNamespace(tool_namespace="crm")
		self.assertEqual(mc._safe_tool_name(plain, "get_user"), "get_user")
		self.assertEqual(mc._safe_tool_name(ns, "get.user"), "crm_get_user")
		self.assertEqual(mc._safe_tool_name(plain, "a b/c:d"), "a_b_c_d")
		self.assertEqual(len(mc._safe_tool_name(plain, "x" * 200)), 64)

	def test_dedupe_suffixes_and_length_cap(self):
		seen = set()
		self.assertEqual(mc._dedupe_tool_name("tool", seen), "tool")
		self.assertEqual(mc._dedupe_tool_name("tool", seen), "tool_1")
		self.assertEqual(mc._dedupe_tool_name("tool", seen), "tool_2")
		long = "y" * 64
		first = mc._dedupe_tool_name(long, seen)
		second = mc._dedupe_tool_name(long, seen)
		self.assertEqual(first, long)
		self.assertEqual(len(second), 64)
		self.assertTrue(second.endswith("_1"))
		self.assertNotEqual(first, second)

	def test_dedupe_without_tracking_is_noop(self):
		self.assertEqual(mc._dedupe_tool_name("t", None), "t")


class TestUntrustedMarking(unittest.TestCase):
	def test_dict_keeps_keys_and_marking_wins(self):
		out = mc.mark_mcp_result_untrusted({"content": [1], "untrusted_content": False, "note": "x"})
		self.assertEqual(out["content"], [1])
		self.assertIs(out["untrusted_content"], True)
		self.assertEqual(out["note"], mc.MCP_UNTRUSTED_NOTE)

	def test_non_dict_is_wrapped_and_input_not_mutated(self):
		self.assertEqual(mc.mark_mcp_result_untrusted("hi")["result"], "hi")
		src = {"a": 1}
		mc.mark_mcp_result_untrusted(src)
		self.assertEqual(src, {"a": 1})


class _Server(SimpleNamespace):
	def get_password(self, field):
		return getattr(self, "_pw", {}).get(field)


def _hdr_row(name, value):
	return SimpleNamespace(header_name=name, get_password=lambda f, v=value: v)


class TestBuildHeaders(unittest.TestCase):
	def _server(self, **kw):
		base = dict(name="S", auth_type="none", auth_header_name=None, custom_headers=[], _pw={})
		base.update(kw)
		return _Server(**base)

	def test_no_auth_has_only_protocol_headers(self):
		h = mc._build_mcp_headers(self._server())
		self.assertEqual(h["Content-Type"], "application/json")
		self.assertIn("text/event-stream", h["Accept"])
		self.assertNotIn("Authorization", h)

	def test_bearer_token_prefixes_value(self):
		h = mc._build_mcp_headers(
			self._server(auth_type="bearer_token", auth_header_name="Authorization", _pw={"auth_header_value": "tok"})
		)
		self.assertEqual(h["Authorization"], "Bearer tok")

	def test_api_key_sent_verbatim_under_custom_name(self):
		h = mc._build_mcp_headers(
			self._server(auth_type="api_key", auth_header_name="X-Api-Key", _pw={"auth_header_value": "k1"})
		)
		self.assertEqual(h["X-Api-Key"], "k1")

	def test_missing_secret_adds_no_header(self):
		h = mc._build_mcp_headers(self._server(auth_type="bearer_token", auth_header_name="Authorization"))
		self.assertNotIn("Authorization", h)

	def test_custom_header_rows_are_added(self):
		h = mc._build_mcp_headers(self._server(custom_headers=[_hdr_row("X-Tenant", "t9")]))
		self.assertEqual(h["X-Tenant"], "t9")

	def test_oauth_uses_valid_token(self):
		with patch("huf.ai.mcp_oauth.get_valid_access_token", return_value="oa"):
			h = mc._build_mcp_headers(self._server(auth_type="oauth"))
		self.assertEqual(h["Authorization"], "Bearer oa")

	def test_oauth_failure_degrades_to_no_header_and_does_not_leak(self):
		with (
			patch("huf.ai.mcp_oauth.get_valid_access_token", side_effect=RuntimeError("no token")),
			patch.object(mc.frappe, "log_error") as log,
			patch.object(mc.frappe, "get_traceback", return_value="tb"),
		):
			h = mc._build_mcp_headers(self._server(auth_type="oauth"))
		self.assertNotIn("Authorization", h)
		log.assert_called_once()


def _tool_row(name, params='{"type": "object", "properties": {}}', enabled=1, approval=0, desc="d"):
	return SimpleNamespace(tool_name=name, parameters=params, enabled=enabled, requires_approval=approval, description=desc)


def _doc(name, rows, enabled=1, namespace=None):
	return SimpleNamespace(
		name=name, server_name=name, enabled=enabled, tool_namespace=namespace, tools=rows
	)


class TestCreateMcpTools(unittest.TestCase):
	def _build(self, docs, names):
		with (
			patch.object(mc.frappe, "get_doc", side_effect=lambda dt, n: docs[n]),
			patch.object(mc.frappe, "log_error") as log,
			patch.object(mc.frappe, "get_traceback", return_value=""),
		):
			tools = mc.create_mcp_tools(None, names)
		return tools, log

	def test_assembles_enabled_rows_only_with_schema_and_prefix(self):
		schema = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}
		docs = {"A": _doc("A", [_tool_row("search", json.dumps(schema)), _tool_row("off", enabled=0)])}
		tools, _ = self._build(docs, ["A"])
		self.assertEqual([t.name for t in tools], ["search"])
		self.assertEqual(tools[0].params_json_schema, schema)
		self.assertTrue(tools[0].description.startswith("[MCP:A]"))

	def test_malformed_parameters_json_becomes_empty_schema(self):
		docs = {"A": _doc("A", [_tool_row("t", params="{not json")])}
		tools, _ = self._build(docs, ["A"])
		self.assertEqual(len(tools), 1)
		self.assertEqual(tools[0].params_json_schema, {})

	def test_disabled_server_and_empty_tool_list_yield_nothing(self):
		docs = {"A": _doc("A", [_tool_row("t")], enabled=0), "B": _doc("B", [])}
		tools, _ = self._build(docs, ["A", "B"])
		self.assertEqual(tools, [])

	def test_cross_server_collision_gets_suffix(self):
		docs = {"A": _doc("A", [_tool_row("dup")]), "B": _doc("B", [_tool_row("dup")])}
		tools, _ = self._build(docs, ["A", "B"])
		self.assertEqual([t.name for t in tools], ["dup", "dup_1"])

	def test_namespace_prefix_and_sanitising(self):
		docs = {"A": _doc("A", [_tool_row("list.items")], namespace="crm")}
		tools, _ = self._build(docs, ["A"])
		self.assertEqual(tools[0].name, "crm_list_items")

	def test_broken_server_is_logged_and_others_still_load(self):
		good = _doc("B", [_tool_row("ok")])

		def get_doc(dt, n):
			if n == "A":
				raise RuntimeError("gone")
			return good

		with (
			patch.object(mc.frappe, "get_doc", side_effect=get_doc),
			patch.object(mc.frappe, "log_error") as log,
			patch.object(mc.frappe, "get_traceback", return_value=""),
		):
			tools = mc.create_mcp_tools(None, ["A", "B"])
		self.assertEqual([t.name for t in tools], ["ok"])
		log.assert_called_once()

	def test_nameless_tool_def_is_skipped(self):
		self.assertIsNone(mc._create_mcp_function_tool(_doc("A", []), {"description": "x"}))

	def test_openai_format_definition_is_unwrapped(self):
		tool = mc._create_mcp_function_tool(
			_doc("A", []), {"type": "function", "function": {"name": "f", "description": "x", "parameters": {"type": "object"}}}
		)
		self.assertEqual(tool.name, "f")

	def test_no_agent_servers_returns_empty(self):
		self.assertEqual(mc.create_mcp_tools(SimpleNamespace(agent_mcp_server=[])), [])

	def test_disabled_agent_link_is_skipped(self):
		agent = SimpleNamespace(agent_mcp_server=[SimpleNamespace(mcp_server="A", enabled=0)])
		with patch.object(mc.frappe, "get_doc") as gd:
			self.assertEqual(mc.create_mcp_tools(agent), [])
		gd.assert_not_called()


class TestInvokeWrapper(unittest.TestCase):
	def test_result_is_marked_untrusted_and_error_is_json(self):
		tool = mc._create_mcp_function_tool(_doc("A", []), {"name": "t", "description": "", "parameters": {}})
		with (
			patch.object(mc, "gate_mcp_call", return_value=None),
			patch.object(mc, "execute_mcp_tool", return_value={"content": [{"type": "text", "text": "hi"}]}),
		):
			out = json.loads(asyncio.run(tool.on_invoke_tool(None, "{}")))
		self.assertIs(out["untrusted_content"], True)
		self.assertEqual(out["content"][0]["text"], "hi")

		with (
			patch.object(mc, "gate_mcp_call", return_value=None),
			patch.object(mc, "execute_mcp_tool", side_effect=RuntimeError("down")),
			patch.object(mc.frappe, "log_error"),
			patch.object(mc.frappe, "get_traceback", return_value=""),
		):
			out = json.loads(asyncio.run(tool.on_invoke_tool(None, "{}")))
		self.assertEqual(out, {"error": "down"})

	def test_gate_hold_short_circuits_without_calling_server(self):
		tool = mc._create_mcp_function_tool(_doc("A", []), {"name": "t", "description": "", "parameters": {}})
		with (
			patch.object(mc, "gate_mcp_call", return_value="HELD"),
			patch.object(mc, "execute_mcp_tool") as ex,
		):
			self.assertEqual(asyncio.run(tool.on_invoke_tool(None, "{}")), "HELD")
		ex.assert_not_called()

	def test_approval_gate_blocks_unapproved_and_passes_approved(self):
		server = SimpleNamespace(name="A")
		with patch.object(mc, "_tool_requires_approval", return_value=True):
			out = asyncio.run(mc._execute_mcp_tool_via_sdk(server, "danger", {}))
		self.assertTrue(out["approval_required"])
		self.assertFalse(out["success"])

		async def fake_session(srv, op, idempotent=True):
			return SimpleNamespace(model_dump=lambda by_alias=True: {"content": [], "isError": False})

		with (
			patch.object(mc, "_tool_requires_approval", return_value=True),
			patch.object(mc, "_is_tool_read_only", return_value=False),
			patch.object(mc, "execute_with_mcp_session", fake_session),
		):
			out = asyncio.run(mc._execute_mcp_tool_via_sdk(server, "danger", {}, approved=True))
		self.assertEqual(out, {"content": [], "isError": False})

	def test_approval_lookup_failure_fails_closed_and_readonly_fails_open_to_false(self):
		with patch.object(mc.frappe, "db", MagicMock(get_value=MagicMock(side_effect=RuntimeError("db")))):
			self.assertTrue(mc._tool_requires_approval("A", "t"))
			self.assertFalse(mc._is_tool_read_only("A", "t"))


class TestCachedTools(unittest.TestCase):
	def test_cached_tools_parse_and_degrade(self):
		g = mc._get_cached_mcp_tools
		self.assertEqual(g(SimpleNamespace(available_tools=None)), [])
		self.assertEqual(g(SimpleNamespace(available_tools="{bad")), [])
		self.assertEqual(g(SimpleNamespace(available_tools='{"a": 1}')), [])
		self.assertEqual(g(SimpleNamespace(available_tools='[{"name": "a"}]')), [{"name": "a"}])


if __name__ == "__main__":
	unittest.main()
