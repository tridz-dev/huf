# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""MCP (JSON-RPC 2.0 over HTTP) dispatch for published capabilities (T07-PR11).

Served at ``POST /huf/api/v1/mcp`` through the v1 route registry, so it shares the v1
principal resolution (``X-Huf-Api-Key`` or ``X-Huf-Authorization: Bearer <oauth token>``),
the per-key rate limit and the user switch. Browser-session requests are refused: an MCP
client is always a credential, which is also what the capability client list matches.

Methods: ``initialize``, ``ping``, ``tools/list``, ``tools/call`` and notifications (no reply), plus the
SEP-2640 skills methods in ``skill_methods`` when ``huf_mcp_publish_skills`` is on.
Two groups of tools, each behind its own site flag: ``TOOLS`` below (published capabilities,
``huf_mcp_published_capabilities``) and ``pages.tools.TOOLS`` (page authoring, ``huf_mcp_page_authoring``).
A tool whose group is off is not listed and answers as unknown. No tool of either group decides an approval.
"""

from __future__ import annotations

import json

import frappe

from huf.ai.external import audit, skill_methods
from huf.ai.external.capabilities import CapabilityError, discover
from huf.ai.external.invoke import invoke
from huf.ai.external.limits import count_call
from huf.ai.external.pages import gate as page_gate
from huf.ai.external.pages import tools as page_tools
from huf.ai.skills.publishing.catalog import skills_enabled

PROTOCOL_VERSION = skill_methods.DEFAULT_VERSION
SERVER_INFO = {"name": "huf", "version": "1"}
MAX_REQUEST_BYTES = 256 * 1024

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602
UNAUTHORIZED = -32001


def _tool_discover(context, params: dict) -> dict:
	items = discover(context, query=params.get("query"), limit=params.get("limit") or 100)
	audit.emit("discover", context, count=len(items))
	return {"capabilities": items}


def _tool_invoke(context, params: dict) -> dict:
	return invoke(
		context,
		params.get("capability"),
		params.get("arguments"),
		approval_id=params.get("approval_id"),
		idempotency_key=params.get("idempotency_key"),
	)


TOOLS = {
	"huf_discover": {
		"handler": _tool_discover,
		"description": "List the Huf capabilities (procedures, flows, agents, knowledge search) "
		"published to you, with their input and output schemas.",
		"inputSchema": {
			"type": "object",
			"properties": {
				"query": {"type": "string", "maxLength": 200},
				"limit": {"type": "integer", "minimum": 1, "maximum": 100},
			},
			"additionalProperties": False,
		},
	},
	"huf_invoke": {
		"handler": _tool_invoke,
		"description": "Run one published Huf capability. If it needs approval you get an approval_id; "
		"a person approves it in Huf, then call again with the same arguments and that approval_id.",
		"inputSchema": {
			"type": "object",
			"properties": {
				"capability": {"type": "string", "maxLength": 64},
				"arguments": {"type": "object"},
				"approval_id": {"type": "string", "maxLength": 140},
				"idempotency_key": {"type": "string", "maxLength": 128},
			},
			"required": ["capability"],
			"additionalProperties": False,
		},
	},
}


def capabilities_on() -> bool:
	return bool(frappe.conf.get("huf_mcp_published_capabilities"))


def _capability_tools() -> dict:
	# The transport refuses tools/* when both groups are off, so only the page group can switch this one off.
	return TOOLS if capabilities_on() or not page_gate.enabled() else {}


def list_tools() -> list[dict]:
	"""The tools of every group that is on. The page guide comes first: clients read the list in order."""
	listed = page_tools.list_tools() if page_gate.enabled() else []
	return listed + [
		{"name": n, "description": t["description"], "inputSchema": t["inputSchema"]}
		for n, t in _capability_tools().items()
	]


def _result(rpc_id, result) -> dict:
	return {"jsonrpc": "2.0", "id": rpc_id, "result": result}


def _error(rpc_id, code: int, message: str) -> dict:
	return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}}


def _tool_result(data: dict, is_error: bool = False) -> dict:
	return {
		"content": [{"type": "text", "text": json.dumps(data, default=str)}],
		"structuredContent": data,
		"isError": is_error,
	}


def _check_tool_arguments(tool: dict, arguments: dict) -> str | None:
	"""First schema violation of the tool's declared ``inputSchema``, or None."""
	from jsonschema import Draft202012Validator

	first = next(Draft202012Validator(tool["inputSchema"]).iter_errors(arguments), None)
	if first is None:
		return None
	where = "/".join(str(p) for p in first.path) or "(root)"
	return f"tool arguments failed schema validation at {where}: {first.message}"[:300]


def call_tool(context, params: dict) -> dict:
	name = params.get("name")
	known = isinstance(name, str)  # a list or dict name is unhashable
	is_page_tool = known and name in page_tools.TOOLS and page_gate.enabled()
	tool = _capability_tools().get(name) if known else None
	if tool is None and not is_page_tool:
		raise LookupError(str(name)[:64])
	arguments = params.get("arguments") or {}
	try:
		# Every call counts, before anything else is checked or loaded (refused ones included).
		count_call(context)
	except CapabilityError as err:
		capability = arguments.get("capability") if isinstance(arguments, dict) else None
		audit.emit("deny", context, capability=str(capability or "")[:140] or None, code=err.code)
		return _tool_result({"error": {"code": err.code, "message": err.message}}, True)
	if is_page_tool:
		return page_tools.call(context, name, arguments)
	if not isinstance(arguments, dict):
		return _tool_result(
			{"error": {"code": "invalid_arguments", "message": "arguments must be an object"}}, True
		)
	problem = _check_tool_arguments(tool, arguments)
	if problem:
		return _tool_result({"error": {"code": "invalid_arguments", "message": problem}}, True)
	try:
		return _tool_result(tool["handler"](context, arguments))
	except CapabilityError as err:
		return _tool_result({"error": {"code": err.code, "message": err.message}}, True)


def handle_message(context, message) -> dict | None:
	"""One JSON-RPC message -> response dict (None for a notification)."""
	if (
		not isinstance(message, dict)
		or message.get("jsonrpc") != "2.0"
		or not isinstance(message.get("method"), str)
	):
		return _error(None, INVALID_REQUEST, "Invalid JSON-RPC request.")
	rpc_id, method = message.get("id"), message["method"]
	params = message.get("params") or {}
	if "id" not in message:
		return None
	if not isinstance(params, dict):
		return _error(rpc_id, INVALID_PARAMS, "params must be an object.")
	if method == "initialize":
		tools_on = capabilities_on() or page_gate.enabled()
		return _result(
			rpc_id,
			{
				"protocolVersion": skill_methods.negotiate_version(params.get("protocolVersion")),
				"capabilities": skill_methods.capabilities(tools_on or not skills_enabled()),
				"serverInfo": SERVER_INFO,
				**({"instructions": page_tools.INSTRUCTIONS} if page_gate.enabled() else {}),
			},
		)
	if method in skill_methods.METHODS:
		return skill_methods.reply(context, rpc_id, method, params)
	if method == "ping":
		return _result(rpc_id, {})
	if method == "tools/list":
		return _result(rpc_id, {"tools": list_tools()})
	if method == "tools/call":
		try:
			return _result(rpc_id, call_tool(context, params))
		except LookupError:
			return _error(rpc_id, INVALID_PARAMS, "Unknown tool.")
	return _error(rpc_id, METHOD_NOT_FOUND, "Method not found.")


def _read_body():
	request = getattr(frappe, "request", None)
	raw = request.get_data(cache=True) if request else b""  # an unbound request proxy is falsy
	if raw and len(raw) > MAX_REQUEST_BYTES:
		return None, _error(None, INVALID_REQUEST, f"Request body exceeds {MAX_REQUEST_BYTES} bytes.")
	if raw:
		try:
			return json.loads(raw), None
		except (ValueError, RecursionError):
			# RecursionError: absurdly deep nesting. A parse error, not a server error.
			return None, _error(None, PARSE_ERROR, "Body is not valid JSON.")
	form = dict(frappe.local.form_dict or {})
	form.pop("cmd", None)
	return form, None


def _audit_skill_refusal(context, method, reason: str) -> None:
	"""A skills or resources request refused before dispatch (no session, no ``mcp:read``)."""
	if isinstance(method, str) and method in skill_methods.METHODS:
		audit.emit("deny", context, method=method, code=UNAUTHORIZED, reason=reason)


def handle_mcp_request(context) -> dict:
	"""v1 route handler for ``POST /mcp`` (raw JSON-RPC response, no v1 envelope)."""
	from werkzeug.wrappers import Response

	request = getattr(frappe, "request", None)
	http_method = getattr(request, "method", None) if request else None  # an unbound request proxy is falsy
	if isinstance(http_method, str) and http_method.upper() != "POST":
		# Streamable HTTP: a client may probe with GET for an event stream, and 405 tells it there is none.
		return Response(status=405, headers={"Allow": "POST"})
	mode = getattr(context.auth_mode, "value", context.auth_mode)
	message, error = _read_body()
	method = message.get("method") if isinstance(message, dict) else None
	if error is None and mode not in ("api_key", "oauth"):
		error = _error(
			None,
			UNAUTHORIZED,
			"Use an API key (X-Huf-Api-Key) or OAuth token; browser sessions are not accepted.",
		)
		_audit_skill_refusal(context, method, "session_refused")
	scopes = context.credential_scopes
	if error is None and scopes is not None and "mcp:read" not in scopes:
		error = _error(None, UNAUTHORIZED, "This credential lacks the 'mcp:read' scope.")
		_audit_skill_refusal(context, method, "scope_missing")
	tools_on = capabilities_on() or page_gate.enabled()
	if error is None and not (tools_on or skills_enabled()):
		error = _error(None, METHOD_NOT_FOUND, "Published capabilities are not enabled on this site.")
	if error is None and not tools_on and method in ("tools/list", "tools/call"):
		error = _error(
			message.get("id"), METHOD_NOT_FOUND, "Published capabilities are not enabled on this site."
		)
	if error is not None:
		return error
	if isinstance(message, list):
		return _error(None, INVALID_REQUEST, "Batch requests are not supported.")
	reply = handle_message(context, message)
	if reply is None:
		return Response(status=202)
	return reply
