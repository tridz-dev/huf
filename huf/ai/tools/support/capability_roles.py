# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Outbound tools that a Huf capability opens in place of the ``System Manager`` role they otherwise fail closed to.

An outbound tool with no explicit ``required_roles`` needs System Manager, so a service role could not run a Flow that
sends a message. The ``whatsapp`` tool only replies inside the current conversation, so anyone holding ``channels.reply``
may use it. Explicit ``required_roles`` are never widened, and no other outbound tool is listed.
"""

from __future__ import annotations

CAPABILITY_FOR_TOOL = {"whatsapp": "channels.reply"}


def opens_tool(tool_doc, user: str | None) -> bool:
	"""True when ``user`` holds the capability that opens this tool (and the tool names no roles of its own)."""
	if not user or user == "Guest" or (getattr(tool_doc, "required_roles", None) or "").strip():
		return False
	capability = CAPABILITY_FOR_TOOL.get(getattr(tool_doc, "name", None) or "")
	if not capability:
		return False
	from huf.permissions import has_capability

	return has_capability(user, capability)
