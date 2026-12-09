"""Approve-and-resume for gated writes on managed remote-site servers (RFS-082).

Reuses ``huf.ai.tool_confirmation``: a gated write is parked as an ``Agent Tool Confirmation`` row whose
``tool`` is ``remote_site:<tool>`` and whose stored arguments are the exact call (server, tool, arguments,
credential, binding fingerprint), hashed as a whole. Deciding follows the normal single-use, expiring flow;
on approve the stored call is re-checked against the binding as it is now and run through
``execute_mcp_tool(..., approved=True)``, i.e. the usual policy path with the read-back (RFS-061).
``call_method`` is never parked and never resumable.
"""

import json
from types import SimpleNamespace

import frappe

from huf.ai.remote_site import binding, policy

is_remote_row = policy.is_remote_approval


def park_call(agent_doc, server_name, tool_name, arguments, run_ctx, tool_call_id=None):
	"""Park one gated write for approval; returns the JSON tool result for the model."""
	from huf.ai import tool_confirmation

	refusal = binding.check_call(agent_doc, server_name, tool_name, approved=True, arguments=arguments)
	if refusal:
		return json.dumps({"success": False, "error": refusal})
	too_big = policy.check_approval_size(arguments)
	if too_big:
		return json.dumps({"success": False, "error": too_big})
	credential, fingerprint = binding.current_binding_fingerprint(agent_doc, server_name)
	if not fingerprint:
		return json.dumps({"success": False, "error": "This agent has no valid binding to this remote site."})
	bound = policy.bound_call(server_name, tool_name, arguments, credential, fingerprint)
	try:
		request = tool_confirmation.park(
			policy.approval_tool_name(tool_name),
			bound,
			run_ctx.get("agent_run_id"),
			run_ctx.get("conversation_id"),
			agent_doc.name,
			tool_call_id,
		)
	except Exception:
		frappe.log_error(title="remote site approval park failed")
		return json.dumps(
			{"success": False, "error": f"{tool_name} needs approval and could not be requested. It was not run."}
		)
	return json.dumps(request, default=str)


def card(bound):
	return policy.approval_card(bound)


def _load_agent(doc):
	if not doc.agent or not frappe.db.exists("Agent", doc.agent):
		return None
	return frappe.get_doc("Agent", doc.agent)


def recheck(doc, user, stored=None):
	"""Approve-time and run-time re-check; raises ``RoleDenied`` when the stored call may no longer run."""
	from huf.ai.agent.access import check_agent_access
	from huf.ai.tool_confirmation import RoleDenied

	stored = stored if stored is not None else json.loads(doc.raw_args or "{}")
	agent_doc = _load_agent(doc)
	if agent_doc is None:
		raise RoleDenied(f"agent '{doc.agent}' no longer exists")
	if not check_agent_access(agent_doc, user):
		raise RoleDenied(f"user '{user}' may no longer use agent '{doc.agent}'")
	credential, fingerprint = binding.current_binding_fingerprint(agent_doc, stored.get("server"))
	bind_error = None
	if fingerprint is not None and not binding.server_allowed_for_agent(agent_doc, stored.get("server")):
		bind_error = "The credential behind this remote site can no longer be used by this agent."
	problem = policy.check_resume(stored, fingerprint, credential, bind_error)
	if problem:
		raise RoleDenied(problem)
	return agent_doc, stored


def execute(doc, args):
	"""Run the approved stored call once; returns an object with ``success`` and ``as_dict()``."""
	from huf.ai.mcp_client import execute_mcp_tool, mark_mcp_result_untrusted
	from huf.ai.tools.support.sync import _run_coroutine_sync

	agent_doc, stored = recheck(doc, doc.user, args)

	async def _run_rechecked():
		# Recompute the binding fingerprint immediately before the call (closes the check-to-run gap).
		recheck(doc, doc.user, args)
		return await execute_mcp_tool(
			stored["server"], stored["tool"], stored.get("arguments") or {}, approved=True, agent=agent_doc
		)

	result = _run_coroutine_sync(_run_rechecked())
	text = result.get("error") if isinstance(result, dict) else None
	if not (isinstance(result, dict) and result.get("error_code")):
		mapped = policy.map_remote_error(
			text or (str(result) if isinstance(result, dict) and result.get("isError") else None)
		)
		result = mapped or result
	failed = isinstance(result, dict) and bool(
		result.get("error") or result.get("success") is False or result.get("isError")
	)
	payload = mark_mcp_result_untrusted(result)
	return SimpleNamespace(
		success=not failed,
		error=(payload.get("error") if isinstance(payload, dict) else "") or "",
		as_dict=lambda: payload,
	)
