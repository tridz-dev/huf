"""One call into an operator-configured stdio MCP server. Servers come only from the runner's
own config (``--mcp-config``); a server name in the request can never name a command."""

from __future__ import annotations

import json
import subprocess

from .schema import MAX_OUTPUT_BYTES, OpError

TIMEOUT_S = 30


def _rpc(i, method, params=None):
	m = {"jsonrpc": "2.0", "id": i, "method": method}
	if params is not None:
		m["params"] = params
	return json.dumps(m) + "\n"


def call(ex, params):
	name, tool = params.get("server"), params.get("tool")
	cfg = ex.mcp_servers.get(name) if isinstance(name, str) else None
	if not cfg:
		raise OpError("unknown_server", "MCP server is not configured on this runner")
	if not isinstance(tool, str) or not tool:
		raise OpError("invalid_params", "tool required")
	args = params.get("arguments") or {}
	if not isinstance(args, dict):
		raise OpError("invalid_params", "arguments must be an object")
	payload = (
		_rpc(
			1,
			"initialize",
			{
				"protocolVersion": "2024-11-05",
				"capabilities": {},
				"clientInfo": {"name": "huf-runner", "version": "1"},
			},
		)
		+ json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
		+ "\n"
		+ _rpc(2, "tools/call", {"name": tool, "arguments": args})
	)
	try:
		proc = subprocess.run(  # noqa: S603
			[cfg["command"], *cfg.get("args", [])],
			input=payload.encode(),
			capture_output=True,
			timeout=TIMEOUT_S,
			cwd=ex.ws.root,
			env={"PATH": cfg.get("path", "/usr/bin:/bin"), **(cfg.get("env") or {})},
		)
	except FileNotFoundError:
		raise OpError("not_found", "MCP server command not found") from None
	except subprocess.TimeoutExpired:
		raise OpError("timeout", f"MCP call exceeded {TIMEOUT_S}s") from None
	for line in proc.stdout.decode("utf-8", "replace").splitlines():
		try:
			msg = json.loads(line)
		except ValueError:
			continue
		if msg.get("id") == 2:
			if "error" in msg:
				raise OpError("mcp_error", str(msg["error"].get("message", "error"))[:500])
			text = json.dumps(msg.get("result"))
			return msg.get("result") if len(text) <= MAX_OUTPUT_BYTES else {"truncated": True}
	raise OpError("no_response", "MCP server produced no response")
