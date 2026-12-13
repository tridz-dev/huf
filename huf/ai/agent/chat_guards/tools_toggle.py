"""Per-conversation tools on/off (``Agent Conversation.tools_enabled``) and tool-call outcome."""

from __future__ import annotations

import frappe

from huf.ai.agent.chat_guards.regenerate import is_truthy

_FALSE_WORDS = ("0", "false", "no", "off")


def conversation_tools_enabled(conversation_id) -> bool:
	"""Whether tools may be used in this conversation (``Agent Conversation.tools_enabled``).

	A missing conversation or an unset value (rows from before the field existed) means on.
	"""
	if not conversation_id:
		return True
	value = frappe.db.get_value("Agent Conversation", conversation_id, "tools_enabled")
	return value is None or bool(value)


def store_tools_enabled(conv_doc, enabled) -> int:
	"""Persist the flag on ``conv_doc`` (caller already checked ownership and agent access); returns 0/1."""
	value = 1 if is_truthy(enabled) else 0
	conv_doc.db_set("tools_enabled", value)
	return value


def parse_stream_tools_enabled(form_value, body_value, create_new) -> bool:
	"""``tools_enabled`` of an SSE request: only a new conversation can start with tools off.

	Absent or an empty string counts as unset (on). Read raw because ``_get_param`` drops 0.
	"""
	raw = form_value if form_value is not None else body_value
	return not (create_new and raw is not None and str(raw).strip().lower() in _FALSE_WORDS)


def failed_tool_error(result) -> str | None:
	"""Error text when a tool that raised came back as an "Error executing tool ..." string (or an error payload).

	Such a call is recorded as Failed, not Completed. ``None`` for a normal result.
	"""
	from huf.ai.providers.litellm import _tool_result_error_text, _tool_result_failed

	return _tool_result_error_text(result) if _tool_result_failed(result) else None
