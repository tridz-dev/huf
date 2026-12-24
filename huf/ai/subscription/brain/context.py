"""Instructions and knowledge sent with a connector turn."""

from __future__ import annotations

from contextlib import contextmanager

import frappe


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

	parts = [resolve_prompt(agent_doc) or ""]
	parts.append(get_skill_instructions(agent_doc.agent_name) or "")
	parts += [p["body"] for p in get_skill_prompts(agent_doc.agent_name) or [] if p.get("usage") == "System"]
	return "\n\n".join(p.strip() for p in parts if p and p.strip())


def build_knowledge(agent_doc, prompt: str) -> str:
	"""Text of the agent's mandatory knowledge sources that the current user may read."""
	from huf.ai.knowledge.context_builder import build_knowledge_context

	context = build_knowledge_context(
		agent_name=agent_doc.name,
		user_query=prompt,
		max_tokens=agent_doc.get("max_knowledge_tokens") or 4000,
		agent_doc=agent_doc,
	)
	return (context.get("context_text") or "").strip()
