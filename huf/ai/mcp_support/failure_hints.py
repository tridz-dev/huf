# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Say why a skills request failed in words an admin can act on.

The two MCP SDKs report HTTP failures differently. mcp<2 raises ``httpx.HTTPStatusError`` with the
status in ``response``. mcp>=2 folds most failures into a status-less ``MCPError`` ("Server returned
an error response"), and a JSON-RPC error body (for example Frappe's 403) comes back as just its
message. So this module reads the status from the exception when it is there and, when it is not,
repeats one bare ``initialize`` against the same URL with the same headers to learn it.

Frappe's MCP endpoint (``/api/v2/mcp``, v16.64+) has several gates; each one maps to a hint:

* 401: no or wrong credentials (API key, secret, or OAuth token).
* 403: the user holds neither ``System User`` nor a role in System Settings "Additional MCP Roles".
* 404: ``enable_mcp`` is off in System Settings, or the path is wrong.
* 405 / 406 / 415: not the MCP endpoint, or a header the server does not accept.
* 400 with JSON-RPC ``-32022``: the client sent an ``MCP-Protocol-Version`` the server does not know.
"""

from __future__ import annotations

import asyncio
from typing import Any

from huf.ai.mcp_support.errors import _is_generic_mcp_error

PROBE_TIMEOUT_SECONDS = 10
HTTP_BAD_REQUEST = 400
UNSUPPORTED_VERSION = -32022
HEADER_MISMATCH = -32020

_HINTS = {
	401: (
		"The server rejected the credentials (HTTP 401). Check the API key and secret, or the token, "
		"on the MCP Server record. A Frappe OAuth token is also refused with 401 when its user may "
		"not use MCP."
	),
	403: (
		"The server refused this user (HTTP 403). On a Frappe site the user needs the System User role "
		"or a role listed under System Settings > Additional MCP Roles; for an OAuth token the user "
		"must also hold one of the OAuth client's allowed roles."
	),
	404: (
		"The server has no MCP endpoint at this URL (HTTP 404). On a Frappe site, turn on Enable MCP "
		"in System Settings and use the path /api/v2/mcp."
	),
	405: "The URL does not accept the MCP request (HTTP 405). Check that it is the server's MCP endpoint.",
	406: "The server does not accept this client's Accept header (HTTP 406).",
	415: "The server wants a JSON request body (HTTP 415); this URL may not be an MCP endpoint.",
}


def _walk(exc: BaseException | None, seen: set[int] | None = None):
	"""``exc``, its sub-exceptions (groups) and its cause/context chain."""
	seen = seen if seen is not None else set()
	if exc is None or id(exc) in seen:
		return
	seen.add(id(exc))
	yield exc
	for sub in getattr(exc, "exceptions", ()) or ():
		yield from _walk(sub, seen)
	yield from _walk(exc.__cause__, seen)
	yield from _walk(exc.__context__, seen)


def _status_of(exc: BaseException) -> int | None:
	for item in _walk(exc):
		status = getattr(getattr(item, "response", None), "status_code", None)
		if isinstance(status, int) and not isinstance(status, bool):
			return status
	return None


def _rpc_error_of(exc: BaseException) -> tuple[int | None, str, Any]:
	"""(code, message, data) of a JSON-RPC error carried by an SDK exception, if any."""
	for item in _walk(exc):
		error = getattr(item, "error", None)  # mcp<2: McpError.error is an ErrorData
		code = getattr(error, "code", None) if error is not None else getattr(item, "code", None)
		if isinstance(code, int) and not isinstance(code, bool):
			message = getattr(error, "message", None) or str(item)
			return (
				code,
				str(message),
				getattr(error, "data", None) if error is not None else getattr(item, "data", None),
			)
	return None, "", None


def _version_hint(code: int, message: str, data: Any) -> str:
	if code == UNSUPPORTED_VERSION:
		supported = data.get("supported") if isinstance(data, dict) else None
		extra = f" It supports: {', '.join(map(str, supported))}." if isinstance(supported, list) else ""
		return (
			f"The server does not support the MCP protocol version this client sends (error {code}).{extra} "
			"Update the mcp package that Huf uses, or ask the server's administrator."
		)
	return f"The server rejected the protocol headers this client sends (error {code}: {message})."


def _probe(
	server_doc, headers: dict, protocol_version: str | None = None
) -> tuple[int, int | None, str, Any]:
	"""One bare ``initialize`` to the same URL: (HTTP status, JSON-RPC code, message, error data).

	``protocol_version`` is sent as the ``MCP-Protocol-Version`` header when given.
	"""
	import requests

	if protocol_version:
		headers = {**headers, "MCP-Protocol-Version": protocol_version}
	response = requests.post(
		server_doc.server_url,
		headers=headers,
		json={
			"jsonrpc": "2.0",
			"id": 1,
			"method": "initialize",
			"params": {
				"protocolVersion": "2025-11-25",
				"capabilities": {},
				"clientInfo": {"name": "huf-probe", "version": "1"},
			},
		},
		timeout=PROBE_TIMEOUT_SECONDS,
		allow_redirects=False,
	)
	code, message, data = None, "", None
	try:
		body = response.json()
		error = body.get("error") if isinstance(body, dict) else None
		if isinstance(error, dict):
			code, message, data = error.get("code"), str(error.get("message") or ""), error.get("data")
	except ValueError:
		pass
	return response.status_code, code, message, data


def _with_server_text(hint: str, server_text: str) -> str:
	return f"{hint} The server said: {server_text[:200]}" if server_text else hint


def describe_rpc_error(exc: BaseException) -> str | None:
	"""A readable sentence for a protocol-version error carried by ``exc`` (``-32022``, ``-32020``)."""
	code, message, data = _rpc_error_of(exc)
	if code in (UNSUPPORTED_VERSION, HEADER_MISMATCH):
		return _version_hint(code, message, data)
	return None


async def _probe_status(
	server_doc, status: int | None, server_text: str
) -> tuple[int | None, str, str | None]:
	"""(status, server text, version hint) after the probes this failure calls for.

	The first probe runs only when the SDK did not report a status. A 400 then gets a second one with a
	protocol version nobody supports: a server that negotiates by header (Frappe v16.64+) answers
	``-32022`` and lists what it supports, which mcp<2 hides inside the 400.
	"""
	from huf.ai.mcp_client import _build_mcp_headers

	headers = _build_mcp_headers(server_doc)
	if status is None:
		status, _code, probed_text, _data = await asyncio.to_thread(_probe, server_doc, headers)
		server_text = server_text or probed_text
	if status == HTTP_BAD_REQUEST:
		_status, code, message, data = await asyncio.to_thread(_probe, server_doc, headers, "1999-01-01")
		if code == UNSUPPORTED_VERSION:
			return status, server_text, _version_hint(code, message, data)
	return status, server_text, None


async def explain_failure(server_doc, exc: BaseException) -> str | None:
	"""A readable sentence for ``exc``, or None when it is not a failure this module knows."""
	if hint := describe_rpc_error(exc):
		return hint
	_code, message, _data = _rpc_error_of(exc)
	if _is_generic_mcp_error(exc):  # mcp>=2's stand-in for "an HTTP error": it says nothing
		message = ""

	status = _status_of(exc)
	can_probe = str(getattr(server_doc, "transport_type", "http") or "http").lower() != "sse"
	if can_probe and (status is None or status == HTTP_BAD_REQUEST):
		try:
			status, message, version_hint = await _probe_status(server_doc, status, message)
		except Exception:  # noqa: BLE001 - the probes are a nicety; keep the original error
			return None
		if version_hint:
			return version_hint
	hint = _HINTS.get(status or 0)
	return _with_server_text(hint, message) if hint else None
