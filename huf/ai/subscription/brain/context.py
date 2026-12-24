"""Instructions and knowledge sent with a connector turn."""

from __future__ import annotations

from contextlib import contextmanager

import frappe

NOT_ENABLED_MESSAGE = (
	"This agent is not enabled for connected computers. "
	"Someone who can edit the agent has to turn on \"Allow on connected computers\"."
)
NO_ACCESS_MESSAGE = "You do not have access to this agent, so it was not sent to your computer."


class ContextRefused(Exception):
	"""The agent's content may not leave the site; the message is safe to show the user."""


def _require_allowed(agent_doc) -> None:
	"""Check the current user's access and the agent's switch on the saved agent, not on ``agent_doc``.

	``agent_doc`` may hold unsaved edits, or have been loaded before access was taken away.
	"""
	from huf.ai.agent.access import check_agent_access

	saved = frappe.get_doc("Agent", agent_doc.name)
	if not check_agent_access(saved, frappe.session.user):
		raise ContextRefused(NO_ACCESS_MESSAGE)
	if not saved.get("allow_connected_computers"):
		raise ContextRefused(NOT_ENABLED_MESSAGE)


@contextmanager
def acting_as(user: str):
	"""Build context with the run owner's permissions, even in a recovery job run by another user."""
	previous = frappe.session.user
	if previous == user:
		yield
		return
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(previous)


def build_instructions(agent_doc) -> str:
	"""The agent's prompt plus the instructions of its attached skills."""
	from huf.ai.prompt_resolver import resolve_prompt
	from huf.ai.skills.loader import get_skill_instructions, get_skill_prompts

	_require_allowed(agent_doc)
	parts = [resolve_prompt(agent_doc) or ""]
	parts.append(get_skill_instructions(agent_doc.agent_name) or "")
	parts += [p["body"] for p in get_skill_prompts(agent_doc.agent_name) or [] if p.get("usage") == "System"]
	return "\n\n".join(p.strip() for p in parts if p and p.strip())


def build_knowledge(agent_doc, prompt: str) -> str:
	"""Text of the agent's mandatory knowledge sources that the current user may read."""
	from huf.ai.knowledge.context_builder import build_knowledge_context

	_require_allowed(agent_doc)
	context = build_knowledge_context(
		agent_name=agent_doc.name,
		user_query=prompt,
		max_tokens=agent_doc.get("max_knowledge_tokens") or 4000,
		agent_doc=agent_doc,
	)
	return (context.get("context_text") or "").strip()
