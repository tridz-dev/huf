"""Regenerate / Retry: re-run a conversation's last user message without storing it again.

The chat UI's Retry and Regenerate used to send the previous user text as a brand-new turn, so the
conversation held the prompt twice and the model saw it twice. With ``regenerate`` the send paths
(REST ``send_message_to_conversation`` and SSE ``/huf/stream``) instead:

1. check the caller owns the conversation and nothing is running in it,
2. take the last user message as the prompt,
3. mark everything after it (the superseded assistant reply, tool rows, error rows) as hidden from
   the model (``context_policy = exclude``) and from the transcript (``visibility = audit_only``),
4. run the prompt with ``skip_user_message`` so no new user Agent Message is inserted.

Rows are kept for audit, never deleted.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import frappe
from frappe import _

SUPERSEDED_CONTEXT_POLICY = "exclude"
SUPERSEDED_VISIBILITY = "audit_only"
_ACTIVE_RUN_STATUSES = ("Started", "Queued")
_ACTIVE_MESSAGE_STATUSES = ("Started", "Queued")


@dataclass
class RegenerateTurn:
	conversation: str
	user_message: str
	prompt: str
	superseded: list[str] = field(default_factory=list)


def is_truthy(value) -> bool:
	if isinstance(value, str):
		return value.strip().lower() in ("1", "true", "yes", "on")
	return bool(value)


def _is_superseded(row) -> bool:
	return row.get("visibility") == SUPERSEDED_VISIBILITY and row.get("context_policy") == SUPERSEDED_CONTEXT_POLICY


def prepare_regenerate(conversation: str, user: str | None = None) -> RegenerateTurn:
	"""Validate a regenerate request and work out the turn to re-run. Writes nothing."""
	user = user or frappe.session.user
	owner = frappe.db.get_value("Agent Conversation", conversation, "owner")
	if not owner:
		frappe.throw(_("Conversation not found: {0}").format(conversation), frappe.DoesNotExistError)
	if user != "Administrator" and owner != user:
		frappe.throw(_("You do not have permission to regenerate in this conversation."), frappe.PermissionError)

	if frappe.db.exists("Agent Run", {"conversation": conversation, "status": ("in", _ACTIVE_RUN_STATUSES)}):
		frappe.throw(_("This conversation is still running. Wait for it to finish or stop it first."))

	rows = frappe.get_all(
		"Agent Message",
		filters={"conversation": conversation},
		fields=["name", "role", "kind", "content", "status", "context_policy", "visibility"],
		order_by="conversation_index desc",
		limit=200,
	)

	trailing: list[str] = []
	last_user = None
	for row in rows:
		if _is_superseded(row):
			continue
		if row.get("role") == "user" and (row.get("kind") or "Message") == "Message" and (row.get("content") or "").strip():
			last_user = row
			break
		if row.get("status") in _ACTIVE_MESSAGE_STATUSES:
			frappe.throw(_("This conversation is still running. Wait for it to finish or stop it first."))
		trailing.append(row["name"])

	if not last_user or last_user["content"].startswith("[SILENT_TRIGGER]"):
		frappe.throw(_("There is no user message to regenerate."))

	return RegenerateTurn(
		conversation=conversation,
		user_message=last_user["name"],
		prompt=last_user["content"],
		superseded=trailing,
	)


def apply_regenerate(turn: RegenerateTurn) -> None:
	"""Hide the superseded reply and free the user message so the new run adopts it."""
	for name in turn.superseded:
		frappe.db.set_value(
			"Agent Message",
			name,
			{"context_policy": SUPERSEDED_CONTEXT_POLICY, "visibility": SUPERSEDED_VISIBILITY},
			update_modified=False,
		)
	# Unlinking lets the new run claim the message (see _link_preexisting_user_message).
	frappe.db.set_value("Agent Message", turn.user_message, "agent_run", None, update_modified=False)
