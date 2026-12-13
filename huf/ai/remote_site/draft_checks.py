"""Draft-test checks for managed remote-site servers."""

from __future__ import annotations

import frappe

from huf.ai.remote_site import binding as remote_binding


def throw_if_bad_key(agent_doc, server_name: str) -> None:
	"""Say why a managed server is unavailable when its credential needs attention (instead of "not found")."""
	text = remote_binding.bad_key_message_for(agent_doc, server_name)
	if text:
		frappe.throw(text, frappe.ValidationError)
