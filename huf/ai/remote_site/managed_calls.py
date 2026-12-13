"""Managed remote-site wiring for huf.ai.mcp_client: tool loading, approval gating, call refusals and errors.

mcp_client calls these helpers; anything that must stay patchable there (``execute_mcp_tool``,
``_execute_mcp_tool_via_sdk``, ``_is_tool_read_only``, ...) is looked up on the mcp_client module at call time.
"""

from __future__ import annotations

import json



def _mc():
	from huf.ai import mcp_client

	return mcp_client


def is_managed(mcp_server) -> bool:
	return bool(getattr(mcp_server, "managed_by_credential", None))


# --- tool loading --------------------------------------------------------------------------------------------


def managed_binding(agent_doc, mcp_server):
	"""(binding, server_ok): a managed server only loads through a valid binding (RFS-054)."""
	if not is_managed(mcp_server):
		return None, True
	from huf.ai.remote_site import binding as remote_binding

	if not remote_binding.server_allowed_for_agent(agent_doc, mcp_server.name):
		return None, False
	binding = remote_binding.get_binding(agent_doc, mcp_server.name)
	return binding, binding is not None


def force_approval_for(binding, tool_name):
	"""None hides the tool; otherwise whether the binding policy forces an approval for it."""
	if binding is None:
		return False
	from huf.ai.remote_site import policy

	if not policy.filter_tools_for_binding([tool_name], binding.tool_mode):
		return None
	if policy.is_call_method(tool_name):
		return None  # never runs directly (RFS-077): run_report is the managed path
	return policy.requires_approval(tool_name, None, bool(binding.require_write_approval))


def report_tool(mcp_server, agent_doc, seen_names):
	"""run_report is Huf-managed and independent of the call_method row: Report Builder runs through
	list_documents, and code reports are gated at run time by allow_code_reports."""
	from huf.ai.remote_site import policy

	return _mc()._create_mcp_function_tool(mcp_server, policy.run_report_tool_def(), seen_names, agent_doc=agent_doc)


def managed_description(mcp_server, tool_name, description):
	if is_managed(mcp_server) and tool_name in ("create_document", "update_document"):
		return f"{description} Call get_doctype_schema first to learn the mandatory fields and Link fields.".strip()
	return description


# --- one tool call -------------------------------------------------------------------------------------------


async def run_tool_call(mcp_server, agent_doc, force_approval, tool_name, args, ctx) -> str:
	"""Approval gating, execution and result shaping for one model tool call; returns the JSON string."""
	mc = _mc()
	early, draft_granted = await _gate_call(mcp_server, agent_doc, tool_name, args, ctx, force_approval)
	if early is not None:
		return early
	result = await mc.execute_mcp_tool(
		server_name=mcp_server.name, tool_name=tool_name, arguments=args, approved=draft_granted, agent=agent_doc
	)
	if is_managed(mcp_server):
		from huf.ai.remote_site.policy import map_remote_error

		text = result.get("error") if isinstance(result, dict) else None
		mapped = None
		if not (isinstance(result, dict) and result.get("error_code")):
			mapped = map_remote_error(
				text or (str(result) if isinstance(result, dict) and result.get("isError") else None)
			)
		if mapped:
			result = mapped
	return json.dumps(mc.mark_mcp_result_untrusted(result), default=str)


async def _gate_call(mcp_server, agent_doc, tool_name, args, ctx, force_approval):
	"""(early_result, draft_granted): early_result is a finished tool reply (parked, rejected, refused)."""
	from huf.ai.tools.support.run_context import _frappe_run_context_dict

	managed, server_name, draft_granted = is_managed(mcp_server), mcp_server.name, False
	if managed and force_approval and agent_doc is not None:
		from huf.ai.remote_site import approval as remote_approval

		# Try-panel "Approve and run": the grant covers exactly this call, once (RFS-105).
		draft_granted = remote_approval.consume_draft_grant(
			agent_doc, server_name, tool_name, args, _frappe_run_context_dict(ctx)
		)
		if not draft_granted:
			# Gated write on a managed remote site: park it as a real approval (RFS-082).
			# RFS-087: a doomed create/update goes back to the model; no confirmation is created.
			rejected, note = await remote_approval.prevalidate_call(agent_doc, server_name, tool_name, args)
			if rejected is not None:
				return rejected, False
			return remote_approval.park_call(
				agent_doc, server_name, tool_name, args,
				_frappe_run_context_dict(ctx), getattr(ctx, "tool_call_id", None), note=note,
			), False
	elif not managed and agent_doc is not None and _mc()._tool_requires_approval(server_name, tool_name):
		# Gated tool on an ordinary MCP server inside an agent run: park it as a real approval (RFS-085).
		from huf.ai.remote_site import tool_approval

		return tool_approval.park_call(
			agent_doc, mcp_server, tool_name, args,
			_frappe_run_context_dict(ctx), getattr(ctx, "tool_call_id", None),
		), False
	if force_approval and not draft_granted:
		# Binding policy: writes and call_method need a human approval (T4.3).
		return json.dumps({
			"success": False,
			"approval_required": True,
			"error": _mc().MCP_APPROVAL_REQUIRED_MESSAGE.format(tool=tool_name, server=server_name),
		}), False
	return None, draft_granted


# --- execute_mcp_tool ----------------------------------------------------------------------------------------


def denied(agent, server_name) -> dict:
	"""Reply for a server the user cannot read: a rejected managed credential says so, else plain denial."""
	from huf.ai.remote_site import binding as remote_binding

	if text := remote_binding.bad_key_message_for(agent, server_name):
		return {"error": text, "success": False}
	return {"error": f"Permission denied: You do not have access to MCP Server {server_name}", "success": False}


def managed_refusal(mcp_server, agent, tool_name, approved, arguments):
	"""Refusal dict for a managed call that is disabled, unbound or needs approval; None when it may run."""
	if not is_managed(mcp_server):
		return None
	from huf.ai.remote_site import binding as remote_binding

	if not getattr(mcp_server, "enabled", 1):
		return {"error": "This remote site server is disabled.", "success": False}
	refusal = remote_binding.check_call(
		agent, mcp_server.name, tool_name, _mc()._is_tool_read_only(mcp_server.name, tool_name), approved,
		arguments=arguments if isinstance(arguments, dict) else None,
	)
	if refusal:
		return {"error": refusal, "success": False, "approval_required": "approval" in refusal}
	return None


async def execute_managed(mcp_server, tool_name, agent, arguments, approved):
	"""The SDK call, with the managed variants: run_report, and the update_document read-back check."""
	mc = _mc()
	managed = is_managed(mcp_server)
	if managed and tool_name == "run_report":
		return await mc._run_managed_report(mcp_server, agent, arguments)
	result = await mc._execute_mcp_tool_via_sdk(mcp_server, tool_name, arguments, approved=approved)
	failed = isinstance(result, dict) and (result.get("error") or result.get("success") is False)
	if managed and tool_name == "update_document" and not failed:
		from huf.ai.remote_site.managed_reports import _check_silent_noop

		result = await _check_silent_noop(mcp_server, arguments, result)
	return result


# --- sessions and connection tests ---------------------------------------------------------------------------


def raise_if_bad_key(error, mcp_server) -> None:
	"""mcp>=2 hides the HTTP status: ask the remote directly, so a rejected key reads as plain bad_key."""
	managed = getattr(mcp_server, "managed_by_credential", None)
	mc = _mc()
	if managed and (
		mc._has_status_code(error, "401") or mc._has_status_code(error, "403") or mc._is_generic_mcp_error(error)
	):
		from huf.ai.remote_site import binding as remote_binding

		if text := remote_binding.reject_if_bad_key(managed):
			raise Exception(text)


def refuse_sse(mcp_server, transport_type) -> None:
	if is_managed(mcp_server) and transport_type == "sse":
		# The SSE client builds its own httpx client and cannot be DNS-pinned (RFS-055).
		raise ValueError("Remote Frappe sites must use the HTTP transport, not SSE")


def http_client(mcp_server, url, httpx_impl, headers, timeout_sec):
	"""The streamable-HTTP client: DNS-pinned for a managed server, plain otherwise."""
	if not is_managed(mcp_server):
		return httpx_impl.AsyncClient(headers=headers, timeout=httpx_impl.Timeout(timeout_sec, read=timeout_sec))
	from huf.ai.outbound.pinned_httpx import build_pinned_async_client

	return build_pinned_async_client(
		url, httpx_impl, headers=headers, timeout=timeout_sec, verify=_mc()._remote_site_verify(mcp_server),
	)


def require_test_access(server_name) -> None:
	frappe = _mc().frappe
	if not frappe.has_permission("MCP Server", "read", server_name):
		frappe.throw("You are not allowed to test this server.", frappe.PermissionError)


def connection_refusal(mcp_server):
	if not mcp_server.enabled:
		return {"success": False, "error": "This MCP server is disabled."}
	if managed := getattr(mcp_server, "managed_by_credential", None):
		from huf.ai.remote_site import binding

		if refusal := binding.managed_credential_refusal(managed):
			return {"success": False, "error": refusal}
	return None
