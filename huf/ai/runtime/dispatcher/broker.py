"""Runner protocol: privileged tool-call broker."""

from __future__ import annotations

import json

import frappe

from huf.ai.runtime import runners

from .core import (
	MAX_RESULT_BYTES,
	ProtocolError,
	SERVER_CONTEXT_KEYS,
	_audit,
	_get_json,
	_k,
	_set_json,
	check_lease,
)
from .events import (
	_parse,
)


# --------------------------------------------------------------------------
# Privileged-op broker: tool calls
# --------------------------------------------------------------------------


def _agent_tool(agent: str, tool_name: str) -> dict | None:
	"""The agent's own tool row by ``tool_name`` (re-read every call), or None."""
	tool_ids = frappe.get_all("Agent Tool", filters={"parent": agent, "parenttype": "Agent"}, pluck="tool")
	if not tool_ids:
		return None
	rows = frappe.get_all(
		"Agent Tool Function",
		filters={"name": ["in", tool_ids], "tool_name": tool_name},
		fields=["name", "tool_name", "requires_confirmation", "types"],
		limit_page_length=1,
	)
	return rows[0] if rows else None


def _call_id_ok(call_id) -> bool:
	return isinstance(call_id, str) and 0 < len(call_id) <= 128


def request_tool(ctx: runners.AuthContext, run_id: str, lease_token: str, call) -> dict:
	"""Execute one tool call for the run through ``invoke_tool`` as the run's owner.

	Identity (user, agent, run, conversation) is derived server-side; payload values for
	them are dropped. Idempotent per ``call_id``. Tools that require confirmation return
	``approval_required`` until a human decides (``decide_tool_call``); the runner re-polls.
	"""
	row = check_lease(ctx, run_id, lease_token)
	call = _parse(call, "call")
	if not isinstance(call, dict):
		raise ProtocolError("call must be an object")
	tool_name, call_id, args = call.get("tool_name"), call.get("call_id"), call.get("args") or {}
	if not isinstance(tool_name, str) or not _call_id_ok(call_id) or not isinstance(args, dict):
		raise ProtocolError("call needs tool_name, call_id and object args")
	if len(json.dumps(args, default=str).encode()) > MAX_RESULT_BYTES:
		raise ProtocolError("args too large")
	result_key = _k("tool", run_id, call_id)
	prior = _get_json(result_key)
	if prior is not None:
		return {**prior, "replayed": True}
	tool = _agent_tool(row.agent, tool_name)
	if not tool:
		_audit("tool_denied", ctx, run_id, tool=tool_name, call_id=call_id)
		return {"status": "denied", "error": f"Tool '{tool_name}' is not enabled for this agent"}
	if tool.requires_confirmation:
		decision = _get_json(_k("approval", run_id, call_id))
		if decision is None:
			_set_json(
				_k("approval", run_id, call_id),
				{"state": "pending", "tool": tool_name, "args": args},
				nx=True,
			)
			_audit("tool_approval_required", ctx, run_id, tool=tool_name, call_id=call_id)
			return {"status": "approval_required", "call_id": call_id}
		if decision.get("state") == "pending":
			return {"status": "approval_required", "call_id": call_id}
		if decision.get("state") != "approved":
			out = {"status": "denied", "error": "Tool call was rejected by a reviewer"}
			_set_json(result_key, out)
			return out
		args = decision.get("args") or args  # execute exactly what the reviewer saw
	clean = {k: v for k, v in args.items() if k not in SERVER_CONTEXT_KEYS}
	out = _invoke_as_run_owner(row, tool_name, call_id, clean)
	_set_json(result_key, out)
	_audit("tool", ctx, run_id, tool=tool_name, call_id=call_id, status=out["status"])
	return out


def _invoke_as_run_owner(row, tool_name: str, call_id: str, args: dict) -> dict:
	from huf.ai.tools.invocation import RunContext, invoke_tool_sync

	user = row.owner or "Guest"
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		ctx = RunContext(
			conversation_id=row.conversation,
			agent_run_id=row.name,
			agent_name=row.agent,
			call_id=call_id,
			user=user,
		)
		res = invoke_tool_sync(tool_name, args, ctx=ctx, telemetry=True)
	finally:
		frappe.set_user(previous)
	if res.denied:
		return {"status": "denied", "error": res.error}
	if not res.success:
		return {"status": "error", "error": res.error}
	return {"status": "ok", "result": json.loads(json.dumps(res.result, default=str))}


def _assert_can_decide(run_id: str) -> None:
	user = frappe.session.user
	if user == "Guest":
		raise frappe.PermissionError("Not permitted")
	if user == "Administrator" or "System Manager" in frappe.get_roles(user):
		return
	if frappe.db.get_value("Agent Run", run_id, "owner") != user:
		raise frappe.PermissionError("Not permitted")


def decide_tool_call(run_id: str, call_id: str, approve: bool) -> dict:
	"""Human decision on a pending runner tool call (run owner or System Manager)."""
	_assert_can_decide(run_id)
	key = _k("approval", run_id, call_id)
	cur = _get_json(key)
	if not cur or cur.get("state") != "pending":
		frappe.throw("No pending tool call", frappe.DoesNotExistError)
	cur.update({"state": "approved" if approve else "rejected", "by": frappe.session.user})
	_set_json(key, cur)
	return {"run_id": run_id, "call_id": call_id, "state": cur["state"]}
