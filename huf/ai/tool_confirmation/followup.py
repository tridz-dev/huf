"""Record a confirmation outcome in the conversation so the model sees it on the next turn."""

from __future__ import annotations

import json

import frappe
from frappe.utils import cint


def _next_index(conversation: str) -> int:
	# Lock the conversation row (a derived-table FOR UPDATE does not lock) so concurrent appenders serialise.
	frappe.db.get_value("Agent Conversation", conversation, "name", for_update=True)
	row = frappe.db.sql(
		"select max(conversation_index) from `tabAgent Message` where conversation=%s", conversation
	)
	return cint(row[0][0] if row and row[0] else 0) + 1


_OUTCOME_NOTE = {
	"executed": "The user approved and the action was executed. Do not run it again.",
	"denied": "The user denied this action. It was NOT executed. Do not retry it or run an equivalent action.",
	"failed": "The user approved but the action FAILED and may not have completed. Do not retry automatically; "
	"report the failure to the user and let them decide.",
}


def _append_followup(doc, state: str, result):
	"""Record the outcome so the model sees it on the next turn and does not re-call the tool.

	With the original ``tool_call_id`` the outcome is stored as the tool result for THAT call (valid history).
	Without one it is a system note, which the history builder keeps (an id-less tool row would be dropped
	by repair_message_sequence as an orphan)."""
	try:  # the chat's tool-call row follows the decision (Awaiting Approval -> Completed/Failed)
		from huf.ai.run_control import resolve_parked_tool_call

		resolve_parked_tool_call(doc, state)
	except Exception:
		frappe.log_error(title="tool_confirmation: tool call row update failed")
	if not doc.conversation or not frappe.db.exists("Agent Conversation", doc.conversation):
		return
	payload = {
		"type": "confirmation_result",
		"id": doc.name,
		"tool": doc.tool,
		"state": state,
		"result": result,
		"message": _OUTCOME_NOTE.get(state, f"Confirmation {state}."),
		**({"reason": doc.reason} if getattr(doc, "reason", None) else {}),
	}
	call_id = getattr(doc, "tool_call_id", None)
	row = {
		"doctype": "Agent Message",
		"conversation": doc.conversation,
		"conversation_index": _next_index(doc.conversation),
		"is_agent_message": 1,
	}
	if call_id:
		row.update(content=json.dumps(payload, default=str), kind="Tool Result", role="tool", tool_call_id=call_id)
	else:
		row.update(
			content=f"[Confirmation {state}: tool '{doc.tool}'] {payload['message']} "
			+ json.dumps({k: payload[k] for k in ("id", "state", "result")}, default=str),
			kind="Message",
			role="system",
		)
	frappe.get_doc(row).insert(ignore_permissions=True)
	_append_visible_reply(doc, state, payload)


_ACTION_LEN, _ERROR_LEN = 200, 300


def _plain(value, limit: int) -> str:
	"""Text for the chat: control characters dropped, whitespace collapsed, capped at ``limit``."""
	text = "".join(" " if ch.isspace() else ch for ch in str(value or "") if ch.isprintable() or ch.isspace())
	return " ".join(text.split())[:limit]


def denied_tool_for_run(run) -> str | None:
	"""The tool of a call of ``run`` that the user denied, if any (the run must then not end as a plain Success)."""
	if not run:
		return None
	try:
		tool = frappe.db.get_value("Agent Tool Confirmation", {"agent_run": run, "state": "denied"}, "tool")
		return tool if isinstance(tool, str) and tool else None
	except Exception:
		return None


def _visible_text(doc, state, payload) -> str:
	try:
		action = (json.loads(doc.summary or "{}") or {}).get("action")
	except (ValueError, TypeError, AttributeError):
		action = None
	action = _plain(action, _ACTION_LEN) if action else None
	what = f"The action ({action})" if action else f"The action ({_plain(doc.tool, _ACTION_LEN)})"
	if state == "executed":
		return f"{what} was approved and has been done."
	if state == "denied":
		return f"{what} was denied. It was not run."
	error = ""
	result = payload.get("result")
	if isinstance(result, dict):
		error = _plain(result.get("error"), _ERROR_LEN)
	return f"{what} was approved but failed." + (f" {error}" if error else "") + " Please check and try again if needed."


def _append_visible_reply(doc, state, payload):
	"""A plain assistant message in the chat, so the earlier "pending approval, please confirm" text is
	followed by the outcome (RFS-110). Chat conversations only; never for expiry/cancel."""
	if state not in ("executed", "denied", "failed"):
		return
	try:
		frappe.get_doc(
			{
				"doctype": "Agent Message",
				"conversation": doc.conversation,
				"conversation_index": _next_index(doc.conversation),
				"is_agent_message": 1,
				"kind": "Message",
				"role": "agent",
				"content": _visible_text(doc, state, payload),
				"agent": getattr(doc, "agent", None) or None,
				"agent_run": getattr(doc, "agent_run", None) or None,
				"status": "Completed",
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title="tool_confirmation: visible follow-up failed")


def _mark_run_denied(doc):
	"""A denied call was not executed: the run that parked it no longer ends as a plain Success (RFS-132)."""
	run = getattr(doc, "agent_run", None)
	if not run:
		return
	try:
		if frappe.db.get_value("Agent Run", run, "status") != "Success":
			return
		frappe.db.set_value(
			"Agent Run",
			run,
			{
				"status": "Failed",
				"error_code": "approval_denied",
				"error_message": f"Approval denied: '{doc.tool}' was not executed.",
			},
			update_modified=True,
		)
	except Exception:
		frappe.log_error(title="tool_confirmation: marking run denied failed")


def denied_outcome(run_name, status, fields):
	"""A run that had a call denied while it was still running must not end as a plain Success."""
	if status == "Success" and (denied_tool := denied_tool_for_run(run_name)):
		fields = {
			**fields,
			"error_code": "approval_denied",
			"error_message": f"Approval denied: '{denied_tool}' was not executed.",
		}
		return "Failed", fields
	return status, fields
