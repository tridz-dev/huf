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
