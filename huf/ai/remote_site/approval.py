"""Approve-and-resume for gated writes on managed remote-site servers (RFS-082).

Reuses ``huf.ai.tool_confirmation``: a gated write is parked as an ``Agent Tool Confirmation`` row whose
``tool`` is ``remote_site:<tool>`` and whose stored arguments are the exact call (server, tool, arguments,
credential, binding fingerprint), hashed as a whole. Deciding follows the normal single-use, expiring flow;
on approve the stored call is re-checked against the binding as it is now and run through
``execute_mcp_tool(..., approved=True)``, i.e. the usual policy path with the read-back (RFS-061).
``call_method`` is never parked and never resumable.
"""

import json
import re
from types import SimpleNamespace

import frappe

from huf.ai.remote_site import binding, policy

is_remote_row = policy.is_remote_approval


async def prevalidate_call(agent_doc, server_name, tool_name, arguments):
	"""RFS-087: JSON tool error for a doomed create/update (no confirmation row), else ``(None, note)``."""
	from huf.ai.remote_site import prevalidate

	if tool_name not in prevalidate.GATED_TOOLS:
		return None, None
	_, fingerprint = binding.current_binding_fingerprint(agent_doc, server_name)
	row = binding.get_binding(agent_doc, server_name)
	error, note = await prevalidate.prevalidate(
		agent_doc, server_name, tool_name, arguments, fingerprint,
		allowed_doctypes=getattr(row, "allowed_doctypes", "") or "",
	)
	if error:
		return json.dumps({"success": False, "error_code": "remote_prevalidation_failed", "error": error}), None
	return None, note


def park_call(agent_doc, server_name, tool_name, arguments, run_ctx, tool_call_id=None, note=None):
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
	if note and isinstance(request, dict):
		request = {**request, "prevalidation_note": note}
	return json.dumps(request, default=str)


def consume_draft_grant(agent_doc, server_name, tool_name, arguments, run_ctx):
	"""True (once) when the Try panel approved exactly this remote call for this draft run (grant bound to the
	same payload a parked row stores, so a changed argument or binding is not covered)."""
	from huf.ai import draft_approvals

	credential, fingerprint = binding.current_binding_fingerprint(agent_doc, server_name)
	if not fingerprint:
		return False
	bound = policy.bound_call(server_name, tool_name, arguments, credential, fingerprint)
	return draft_approvals.consume(
		policy.approval_tool_name(tool_name), bound, (run_ctx or {}).get("agent_run_id")
	)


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


_SECRET_RE = re.compile(r"(?i)(api[_-]?key|secret|token|password|authorization)(\s*[:=]\s*|\s+)\S+")


def remote_error_message(result, limit=None):
	"""``ExcType: first line`` of a remote failure, secrets masked and truncated (RFS-086); "" if none."""
	from huf.ai.tool_confirmation import ERROR_CAP

	limit = limit or ERROR_CAP
	if not isinstance(result, dict):
		return ""
	if isinstance(result.get("error"), str) and result["error"].strip():
		text, exc = result["error"], result.get("exc_type")
	else:
		text, exc = "", result.get("exc_type")
		for part in result.get("content") or []:
			if isinstance(part, dict) and part.get("type") == "text":
				text = part.get("text") or ""
				break
		try:
			parsed = json.loads(text)
		except ValueError:
			parsed = None
		if isinstance(parsed, dict):
			exc = exc or parsed.get("exc_type")
			text = str(parsed.get("message") or parsed.get("error") or parsed.get("exception") or text)
		if not (result.get("isError") or exc):
			return ""
	first = next((ln.strip() for ln in str(text).splitlines() if ln.strip()), "")
	if exc and not first.startswith(str(exc)):
		first = f"{exc}: {first}" if first else str(exc)
	return _SECRET_RE.sub(r"\1=***", first)[:limit]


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
	error = (payload.get("error") if isinstance(payload, dict) else "") or ""
	if not error and (failed or (isinstance(result, dict) and result.get("exc_type"))):
		error = remote_error_message(result)
	return SimpleNamespace(
		success=not failed,
		error=error,
		as_dict=lambda: payload,
	)
