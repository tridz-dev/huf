"""Approve-and-resume for gated tools on ordinary (non-managed) MCP servers (RFS-085).

Mirrors ``huf.ai.remote_site.approval`` and reuses ``huf.ai.tool_confirmation``: a call to a tool marked
Requires Approval, made inside an agent run, is parked as an ``Agent Tool Confirmation`` whose ``tool`` is
``mcp_tool:<tool>`` and whose stored arguments are the exact call (server, tool, arguments, a fingerprint of
the server config). Approval is single use and expiring like any confirmation. On approve the stored call is
re-checked (agent still links the server, user may still use the agent, server enabled, fingerprint unchanged)
and run through ``execute_mcp_tool(..., approved=True)``.

Callers with no chat user (flow engine, ``call_mcp_tool_sync``) never park and never auto-approve.
"""

import json
from types import SimpleNamespace

import frappe

from huf.ai.remote_site import policy

PREFIX = "mcp_tool:"


def approval_tool_name(tool_name):
	return f"{PREFIX}{tool_name}"


def is_approval(tool):
	return str(tool or "").startswith(PREFIX)


def _password(doc, fieldname):
	try:
		return doc.get_password(fieldname, raise_exception=False) or ""
	except Exception:
		return ""


def server_fingerprint(server):
	"""Digest of what the call goes to and as whom; any change voids a pending approval. Secrets only as digests."""
	import hashlib

	headers = [
		[getattr(h, "header_name", ""), policy.secret_digest(_password(h, "header_value"))]
		for h in (server.get("custom_headers") or [])
	]
	blob = json.dumps(
		[
			str(server.name),
			str(getattr(server, "server_url", "") or ""),
			str(getattr(server, "transport_type", "") or ""),
			str(getattr(server, "auth_type", "") or ""),
			str(getattr(server, "auth_header_name", "") or ""),
			policy.secret_digest(_password(server, "auth_header_value"), _password(server, "oauth_access_token")),
			headers,
			bool(getattr(server, "enabled", 1)),
		],
		separators=(",", ":"),
	)
	return hashlib.sha256(blob.encode()).hexdigest()


def bound_call(server, tool_name, arguments, fingerprint):
	return {
		"server": server,
		"tool": tool_name,
		"arguments": arguments if isinstance(arguments, dict) else {},
		"server_config": fingerprint,
	}


def card(bound):
	args = (bound or {}).get("arguments") or {}
	return {
		"action": f"{bound.get('tool')} on MCP server {bound.get('server')}",
		"recipient_count": None,
		"template": None,
		"channel": "MCP server",
		"sample": policy.approval_arguments_text(args),
	}


def _agent_links_server(agent_doc, server_name):
	return any(getattr(r, "mcp_server", None) == server_name for r in (agent_doc.get("agent_mcp_server") or []))


def park_call(agent_doc, mcp_server, tool_name, arguments, run_ctx, tool_call_id=None):
	"""Park one gated call for approval; returns the JSON tool result for the model."""
	from huf.ai import tool_confirmation

	if not _agent_links_server(agent_doc, mcp_server.name):
		return json.dumps({"success": False, "error": "This agent is not linked to this MCP server."})
	too_big = policy.check_approval_size(arguments)
	if too_big:
		return json.dumps({"success": False, "error": too_big})
	bound = bound_call(mcp_server.name, tool_name, arguments, server_fingerprint(mcp_server))
	try:
		request = tool_confirmation.park(
			approval_tool_name(tool_name),
			bound,
			run_ctx.get("agent_run_id"),
			run_ctx.get("conversation_id"),
			agent_doc.name,
			tool_call_id,
		)
	except Exception:
		frappe.log_error(title="mcp tool approval park failed")
		return json.dumps(
			{"success": False, "error": f"{tool_name} needs approval and could not be requested. It was not run."}
		)
	return json.dumps(request, default=str)


def recheck(doc, user, stored=None):
	"""Approve-time and run-time re-check; raises ``RoleDenied`` when the stored call may no longer run."""
	from huf.ai.agent.access import check_agent_access
	from huf.ai.tool_confirmation import RoleDenied

	stored = stored if stored is not None else json.loads(doc.raw_args or "{}")
	if not isinstance(stored, dict) or not stored.get("server") or not stored.get("tool"):
		raise RoleDenied("The stored approval is not an MCP tool call.")
	if not doc.agent or not frappe.db.exists("Agent", doc.agent):
		raise RoleDenied(f"agent '{doc.agent}' no longer exists")
	agent_doc = frappe.get_doc("Agent", doc.agent)
	if not check_agent_access(agent_doc, user):
		raise RoleDenied(f"user '{user}' may no longer use agent '{doc.agent}'")
	if not _agent_links_server(agent_doc, stored["server"]):
		raise RoleDenied("The agent no longer uses this MCP server.")
	if not frappe.db.exists("MCP Server", stored["server"]):
		raise RoleDenied("The MCP server no longer exists.")
	server = frappe.get_doc("MCP Server", stored["server"])
	if getattr(server, "managed_by_credential", None):
		raise RoleDenied("Managed remote-site servers use their own approval.")
	if not getattr(server, "enabled", 1):
		raise RoleDenied("The MCP server is disabled.")
	if server_fingerprint(server) != stored.get("server_config"):
		raise RoleDenied("The MCP server configuration changed after the approval was requested. Ask again.")
	return agent_doc, stored


def execute(doc, args):
	"""Run the approved stored call once; returns an object with ``success`` and ``as_dict()``."""
	from huf.ai.mcp_client import execute_mcp_tool, mark_mcp_result_untrusted
	from huf.ai.tools.support.sync import _run_coroutine_sync

	agent_doc, stored = recheck(doc, doc.user, args)

	async def _run_rechecked():
		recheck(doc, doc.user, args)  # recompute immediately before the call
		return await execute_mcp_tool(
			stored["server"], stored["tool"], stored.get("arguments") or {}, approved=True, agent=agent_doc
		)

	result = _run_coroutine_sync(_run_rechecked())
	failed = isinstance(result, dict) and bool(
		result.get("error") or result.get("success") is False or result.get("isError")
	)
	payload = mark_mcp_result_untrusted(result)
	error = (payload.get("error") if isinstance(payload, dict) else "") or ""
	return SimpleNamespace(success=not failed, error=str(error)[:500], as_dict=lambda: payload)
