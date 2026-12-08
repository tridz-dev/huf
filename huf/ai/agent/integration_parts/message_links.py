"""Helpers that relate persisted user messages to the current run.

Moved out of ``huf.ai.agent.integration`` unchanged; that module re-exports these names.
"""

import frappe


def _history_without_pending_user_turn(history, skip_user_message: bool):
	"""When the user message was already persisted (e.g. file prepare), drop it from history.

	The current ``prompt`` carries the full agent turn (including OCR context).
	"""
	if skip_user_message and history and history[-1].get("role") == "user":
		return history[:-1]
	return history


def _link_preexisting_user_message(conversation_name: str, run_name: str):
	"""Link an existing unlinked user message in a conversation to the newly created Agent Run."""
	if not conversation_name or not run_name:
		return
	msg_name = frappe.db.get_value(
		"Agent Message",
		{"conversation": conversation_name, "role": "user", "agent_run": ("is", "not set")},
		"name",
		order_by="conversation_index desc",
	)
	if not msg_name:
		unlinked = frappe.get_all(
			"Agent Message",
			filters={"conversation": conversation_name, "role": "user"},
			fields=["name", "agent_run"],
			order_by="conversation_index desc",
			limit=5,
		)
		for m in unlinked:
			if not m.get("agent_run"):
				msg_name = m.name
				break
	if msg_name:
		frappe.db.set_value("Agent Message", msg_name, "agent_run", run_name, update_modified=False)
