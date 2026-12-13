"""Idempotent thumbs feedback on an agent answer.

One feedback row exists per (user, agent run). A repeat submit (a reload, a double click, a
changed vote) updates the stored row instead of inserting a duplicate.
"""

import frappe
from frappe import _

from huf.ai.api_support import require_permission

VALID_FEEDBACK = ("Thumbs Up", "Thumbs Down")


def _resolve_run(agent_message: str | None, agent_run: str | None) -> str | None:
	if agent_run:
		return agent_run
	if agent_message:
		return frappe.db.get_value("Agent Message", agent_message, "agent_run") or None
	return None


def _find_existing(user: str, agent_run: str | None, agent_message: str | None) -> str | None:
	"""Name of this user's feedback row for the run (or the message when it has no run)."""
	if agent_run:
		filters = {"owner": user, "agent_run": agent_run}
	elif agent_message:
		filters = {"owner": user, "agent_message": agent_message}
	else:
		return None
	return frappe.db.get_value("Agent Run Feedback", filters, "name", order_by="creation asc")


@frappe.whitelist(methods=["POST"])
def submit_run_feedback(
	agent: str,
	feedback: str,
	comments: str | None = None,
	conversation: str | None = None,  # accepted for client compatibility; not stored
	agent_message: str | None = None,
	agent_run: str | None = None,
) -> dict:
	"""Create or update the caller's feedback for an answer. Returns ``{name, feedback, created}``."""
	if feedback not in VALID_FEEDBACK:
		frappe.throw(_("Invalid feedback value."), frappe.ValidationError)

	require_permission(frappe.has_permission("Agent Run Feedback", "create"), "Not permitted to send feedback")
	user = frappe.session.user
	run = _resolve_run(agent_message, agent_run)
	existing = _find_existing(user, run, agent_message)

	if existing:
		# The row is the caller's own (matched on owner), so a Huf User, who has create but
		# not write on this doctype, may still change their own vote.
		doc = frappe.get_doc("Agent Run Feedback", existing)
		doc.feedback = feedback
		if comments is not None:
			doc.comments = comments
		doc.flags.ignore_permissions = True
		doc.save()
		return {"name": doc.name, "feedback": doc.feedback, "created": False}

	doc = frappe.get_doc(
		{
			"doctype": "Agent Run Feedback",
			"agent": agent,
			"feedback": feedback,
			"comments": comments,
			"agent_message": agent_message,
			"agent_run": run,
		}
	)
	doc.insert()
	return {"name": doc.name, "feedback": doc.feedback, "created": True}


@frappe.whitelist()
def get_my_conversation_feedback(conversation: str) -> dict[str, str]:
	"""Map of agent message id to the caller's saved feedback for one conversation."""
	require_permission(frappe.has_permission("Agent Run Feedback", "read"), "Not permitted to read feedback")
	message_ids = frappe.get_all("Agent Message", filters={"conversation": conversation}, pluck="name")
	if not message_ids:
		return {}
	rows = frappe.get_all(
		"Agent Run Feedback",
		filters={"owner": frappe.session.user, "agent_message": ["in", message_ids]},
		fields=["agent_message", "feedback"],
		order_by="creation asc",
	)
	return {r.agent_message: r.feedback for r in rows if r.agent_message and r.feedback}
