"""Run-scoped draft Agent doc.

A Try-panel run carries unsaved editor edits (knowledge, MCP servers, skills, ...) applied onto an
in-memory Agent doc. Loaders that used to re-read the saved Agent by name call ``agent_doc_for`` so
they see the draft while the run is active. The saved Agent is never modified.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager

import frappe

_DRAFT_AGENT: contextvars.ContextVar = contextvars.ContextVar("huf_draft_agent_doc", default=None)


@contextmanager
def draft_agent_context(agent_doc):
	"""Make ``agent_doc`` the draft for its agent name until the block exits."""
	token = _DRAFT_AGENT.set(agent_doc)
	try:
		yield agent_doc
	finally:
		_DRAFT_AGENT.reset(token)


def current_draft_agent(agent_name: str):
	"""The active draft only when it belongs to ``agent_name``. A falsy name matches nothing, so a
	sub-agent or handoff lookup can never pick up another agent's draft by accident."""
	doc = _DRAFT_AGENT.get()
	if doc is None or not agent_name:
		return None
	if agent_name not in (doc.name, doc.get("agent_name")):
		return None
	return doc


def agent_doc_for(agent_name: str):
	"""The draft Agent doc while a draft run is active for this agent, else the saved Agent."""
	return current_draft_agent(agent_name) or frappe.get_doc("Agent", agent_name)


def agent_rows(agent_name: str, fieldname: str) -> list:
	"""Child rows of ``fieldname``: the draft's when a draft run is active, else the saved rows."""
	draft = current_draft_agent(agent_name)
	if draft is not None:
		return list(draft.get(fieldname) or [])
	return frappe.get_all(
		"Agent " + {"agent_knowledge": "Knowledge", "agent_skill": "Skill", "agent_mcp_server": "MCP Server"}[fieldname],
		filters={"parent": agent_name, "parenttype": "Agent", "parentfield": fieldname},
		fields=["*"],
		order_by="idx asc",
	)
