# Copyright (c) 2026, Huf and Contributors
# See license.txt

"""T1: the MCP client against a local fake MCP server (stdlib http, scripted JSON-RPC, no LLM, no internet).

The server binds 127.0.0.1 on an ephemeral port, starts in setUpClass (ready event) and is shut down in
tearDownClass. It speaks streamable-HTTP JSON-RPC 2.0 with JSON replies. Covers tool sync (list_tools to the
OpenAI shape incl. annotations), tools/call success, isError, JSON-RPC error, 429 retry, 5xx on a side-effecting
tool (no retry), timeout (no retry), 401 + OAuth refresh and 401 with no sign-in.
Run: python -m pytest huf/ai/tests/test_mcp_server_fake_e2e.py  (needs frappe + mcp importable, no site)
"""

import asyncio
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai import mcp_client as mc

TOOLS = [
	{
		"name": "echo",
		"description": "Echo text",
		"inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
		"annotations": {"readOnlyHint": True},
	},
	{
		"name": "write_thing",
		"description": "Mutates",
		"inputSchema": {"type": "object", "properties": {}},
		"annotations": {"destructiveHint": True},
	},
	{"name": "bare", "description": None, "inputSchema": {"type": "object"}},
]


class _State:
	def __init__(self):
		self.reset()

	def reset(self):
		self.token = None  # required bearer value, or None for open
		self.fail_plan = {}  # tool name -> list of HTTP statuses to answer first
		self.tools = list(TOOLS)
		self.sleep_for = {}  # tool name -> seconds to stall
		self.calls = []  # (method, tool name or None)
		self.auth_seen = []


STATE = _State()


class _Handler(BaseHTTPRequestHandler):
	protocol_version = "HTTP/1.1"

	def log_message(self, *a):  # keep test output clean
		pass

	def _send(self, status, body=None, extra=None):
		raw = json.dumps(body).encode() if body is not None else b""
		self.send_response(status)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(raw)))
		for k, v in (extra or {}).items():
			self.send_header(k, v)
		self.end_headers()
		self.wfile.write(raw)

	def do_GET(self):
		self._send(405)

	def do_DELETE(self):
		self._send(200)

	def do_POST(self):
		length = int(self.headers.get("Content-Length") or 0)
		try:
			msg = json.loads(self.rfile.read(length) or b"{}")
		except ValueError:
			return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
		auth = self.headers.get("Authorization")
		STATE.auth_seen.append(auth)
		if STATE.token and auth != f"Bearer {STATE.token}":
			return self._send(401, {"error": "unauthorized"}, {"WWW-Authenticate": "Bearer"})

		method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
		name = params.get("name") if method == "tools/call" else None
		STATE.calls.append((method, name))
		if mid is None:  # notification
			return self._send(202)
		if method == "initialize":
			return self._send(200, {"jsonrpc": "2.0", "id": mid, "result": {
				"protocolVersion": params.get("protocolVersion"),
				"capabilities": {"tools": {}},
				"serverInfo": {"name": "fake", "version": "0"},
			}}, {"Mcp-Session-Id": "s1"})
		if method == "tools/list":
			return self._send(200, {"jsonrpc": "2.0", "id": mid, "result": {"tools": STATE.tools}})
		if method == "tools/call":
			plan = STATE.fail_plan.get(name) or []
			if plan:
				status = plan.pop(0)
				return self._send(status, {"error": "scripted"}, {"Retry-After": "0"})
			if STATE.sleep_for.get(name):
				time.sleep(STATE.sleep_for[name])
			if name == "rpcerr":
				return self._send(200, {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "bad args"}})
			if name == "iserr":
				return self._send(200, {"jsonrpc": "2.0", "id": mid, "result": {
					"content": [{"type": "text", "text": "nope"}], "isError": True}})
			text = (params.get("arguments") or {}).get("text", "")
			return self._send(200, {"jsonrpc": "2.0", "id": mid, "result": {
				"content": [{"type": "text", "text": f"echo:{text}"}], "isError": False}})
		return self._send(200, {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found"}})


class _FakeServerBase(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls._env = {k: os.environ.get(k) for k in ("NO_PROXY", "no_proxy")}
		os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
		cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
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
		for k, v in cls._env.items():
			if v is None:
				os.environ.pop(k, None)
			else:
				os.environ[k] = v

	def setUp(self):
		STATE.reset()
		p = patch.object(mc, "_MCP_RETRY_BASE_DELAY_SECONDS", 0.01)
		p.start()
		self.addCleanup(p.stop)
		for target, kw in (
			(mc.frappe, {"log_error": None}),
			(mc.frappe, {"get_traceback": ""}),
		):
			for attr, ret in kw.items():
				p = patch.object(target, attr, return_value=ret)
				p.start()
				self.addCleanup(p.stop)

	def server(self, **kw):
		base = dict(
			name="FAKE", server_name="Fake", server_url=self.url, transport_type="http", timeout_seconds=5,
			auth_type="none", auth_header_name=None, custom_headers=[], tool_namespace=None,
			get_password=lambda f: None,
		)
		base.update(kw)
		return SimpleNamespace(**base)

	def call(self, tool, args=None, server=None, approval=False, read_only=True, approved=False):
		with (
			patch.object(mc, "_tool_requires_approval", return_value=approval),
			patch.object(mc, "_is_tool_read_only", return_value=read_only),
		):
			return asyncio.run(mc._execute_mcp_tool_via_sdk(server or self.server(), tool, args or {}, approved=approved))


class TestSyncAndCall(_FakeServerBase):
	def test_sync_converts_tools_with_annotations_and_empty_description(self):
		tools = mc._sync_tools_via_mcp_sdk(self.server())
		by = {t["function"]["name"]: t for t in tools}
		self.assertEqual(set(by), {"echo", "write_thing", "bare"})
		self.assertTrue(all(t["type"] == "function" for t in tools))
		self.assertEqual(by["echo"]["function"]["parameters"]["required"], ["text"])
		self.assertIs(by["echo"]["annotations"]["readOnlyHint"], True)
		self.assertIs(by["write_thing"]["annotations"]["destructiveHint"], True)
		self.assertEqual(by["bare"]["function"]["description"], "")
		methods = [m for m, _ in STATE.calls]
		self.assertEqual(methods[:3], ["initialize", "notifications/initialized", "tools/list"])

	def test_sync_of_empty_tool_list(self):
		STATE.tools = []
		self.assertEqual(mc._sync_tools_via_mcp_sdk(self.server()), [])

	def test_call_tool_success_returns_content_payload(self):
		out = self.call("echo", {"text": "hi"})
		self.assertEqual(out["content"][0]["text"], "echo:hi")
		self.assertFalse(out["isError"])

	def test_iserror_result_is_passed_through_not_raised(self):
		out = self.call("iserr")
		self.assertTrue(out["isError"])

	def test_jsonrpc_error_becomes_error_dict(self):
		out = self.call("rpcerr")
		self.assertIs(out["success"], False)
		self.assertIn("bad args", out["error"])

	def test_approval_gate_never_reaches_server(self):
		out = self.call("echo", {"text": "x"}, approval=True)
		self.assertTrue(out["approval_required"])
		self.assertEqual(STATE.calls, [])
		ok = self.call("echo", {"text": "x"}, approval=True, approved=True)
		self.assertEqual(ok["content"][0]["text"], "echo:x")

	def test_custom_and_bearer_headers_reach_server(self):
		srv = self.server(
			auth_type="bearer_token", auth_header_name="Authorization",
			get_password=lambda f: "sekret",
		)
		STATE.token = "sekret"
		self.assertEqual(self.call("echo", {"text": "a"}, server=srv)["content"][0]["text"], "echo:a")
		self.assertIn("Bearer sekret", STATE.auth_seen)


class TestRetryAndTimeout(_FakeServerBase):
	def count(self, tool):
		return sum(1 for m, n in STATE.calls if m == "tools/call" and n == tool)

	def test_read_only_call_retries_429_then_succeeds(self):
		STATE.fail_plan["echo"] = [429, 429]
		out = self.call("echo", {"text": "r"})
		self.assertEqual(out["content"][0]["text"], "echo:r")
		self.assertEqual(self.count("echo"), 3)

	def test_read_only_call_retries_5xx_then_succeeds(self):
		STATE.fail_plan["echo"] = [503]
		out = self.call("echo", {"text": "r"})
		self.assertEqual(out["content"][0]["text"], "echo:r")

	def test_side_effecting_call_retries_429_but_not_5xx(self):
		STATE.fail_plan["write_thing"] = [429]
		out = self.call("write_thing", read_only=False)
		# mcp<2 sees the 429 and retries once (success). mcp>=2 hides the status, so a side-effecting
		# call is conservatively not retried (error). Either way it is never sent more than twice.
		self.assertIn(self.count("write_thing"), (1, 2))
		if self.count("write_thing") == 2:
			self.assertFalse(out.get("isError"))
		else:
			self.assertIs(out["success"], False)

		STATE.calls.clear()
		STATE.fail_plan["write_thing"] = [500]
		out = self.call("write_thing", read_only=False)
		self.assertIs(out["success"], False)
		self.assertEqual(self.count("write_thing"), 1)

	def test_persistent_429_gives_up_with_error_after_bounded_attempts(self):
		STATE.fail_plan["echo"] = [429] * 20
		out = self.call("echo")
		self.assertIs(out["success"], False)
		# mcp>=2 hides the 429 status (generic error path, 3 attempts); mcp<2 uses the full 5.
		self.assertIn(self.count("echo"), (mc._MCP_GENERIC_RETRY_MAX_ATTEMPTS, mc._MCP_RETRY_MAX_ATTEMPTS))

	def test_timeout_on_side_effecting_call_is_not_retried(self):
		STATE.sleep_for["write_thing"] = 3
		start = time.monotonic()
		out = self.call("write_thing", server=self.server(timeout_seconds=0.5), read_only=False)
		self.assertIs(out["success"], False)
		self.assertEqual(self.count("write_thing"), 1)
		self.assertLess(time.monotonic() - start, 3)


class TestOAuth401(_FakeServerBase):
	def setUp(self):
		super().setUp()
		# mcp>=2 reports a 401 as a bare error, so the client probes the endpoint through the SSRF-safe
		# requester; the fake server is on loopback, which that requester only reaches in dev opt-in mode.
		p = patch("huf.ai.outbound.ssrf.private_hosts_enabled", return_value=True)
		p.start()
		self.addCleanup(p.stop)

	def test_401_triggers_refresh_then_retry_succeeds(self):
		STATE.token = "good"
		state = {"token": "stale", "refreshed": 0}

		def refresh(name):
			state["refreshed"] += 1
			state["token"] = "good"

		with (
			patch("huf.ai.mcp_oauth.get_valid_access_token", side_effect=lambda n: state["token"]),
			patch("huf.ai.mcp_oauth.refresh_oauth_token", side_effect=refresh),
		):
			out = self.call("echo", {"text": "o"}, server=self.server(auth_type="oauth"))
		self.assertEqual(out["content"][0]["text"], "echo:o")
		self.assertEqual(state["refreshed"], 1)
		self.assertIn("Bearer stale", STATE.auth_seen)
		self.assertIn("Bearer good", STATE.auth_seen)

	def test_401_without_any_token_says_sign_in_required_and_never_refreshes(self):
		STATE.token = "good"
		with (
			patch("huf.ai.mcp_oauth.get_valid_access_token", side_effect=RuntimeError("not connected")),
			patch("huf.ai.mcp_oauth.refresh_oauth_token") as refresh,
		):
			out = self.call("echo", server=self.server(auth_type="oauth"))
		self.assertIs(out["success"], False)
		self.assertIn("OAuth sign-in required", out["error"])
		refresh.assert_not_called()

	def test_failed_refresh_reports_reconnect(self):
		STATE.token = "good"
		with (
			patch("huf.ai.mcp_oauth.get_valid_access_token", return_value="stale"),
			patch("huf.ai.mcp_oauth.refresh_oauth_token", side_effect=RuntimeError("revoked")),
		):
			out = self.call("echo", server=self.server(auth_type="oauth"))
		self.assertIn("Reconnect", out["error"])

	def test_non_oauth_401_is_a_plain_error_without_refresh(self):
		STATE.token = "good"
		with patch("huf.ai.mcp_oauth.refresh_oauth_token") as refresh:
			out = self.call("echo", server=self.server(auth_type="none"))
		self.assertIs(out["success"], False)
		refresh.assert_not_called()


if __name__ == "__main__":
	unittest.main()
