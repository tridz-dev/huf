"""Gates every chat entry point shares."""

from __future__ import annotations

import frappe
from frappe import _

from huf.ai.agent.access import assert_agent_access, assert_agent_allows_chat


def assert_chat_enabled_for(agent_name: str, check_access=assert_agent_access):
	"""Enforce ``Agent.allow_chat`` on the REST chat entry points (parity with the SSE path)."""
	try:
		agent_doc = frappe.get_doc("Agent", agent_name)
	except frappe.DoesNotExistError:
		frappe.throw(_("Agent not found or access denied."), frappe.PermissionError)
	# Access first, so an unauthorized caller cannot probe which agents are chat-enabled.
	check_access(agent_doc, user=frappe.session.user)
	assert_agent_allows_chat(agent_doc)


def assert_conversation_agent(conv, agent: str):
	"""An existing conversation may only be used with the agent it belongs to."""
	if conv and conv.agent and conv.agent != agent:
		frappe.throw(_("This conversation belongs to a different agent."), frappe.PermissionError)


def staged_upload_error(agent: str, file_id, check_access=assert_agent_access) -> dict | None:
	"""Every path (staged file or inline bytes) needs access to the agent and an agent that accepts uploads.

	The inline path re-checks this in ``_validate_web_file_upload``; the staged path would otherwise skip it.
	"""
	agent_doc = frappe.get_doc("Agent", agent)
	check_access(agent_doc, user=frappe.session.user)
	if file_id and not agent_doc.get("allow_file_upload"):
		return {"success": False, "error": _("File uploads are disabled for this agent.")}
	return None
