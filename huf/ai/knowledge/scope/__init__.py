"""Per-message knowledge scope: ``#[Source name]`` mentions in the user's message.

When the chat composer's ``#`` picker adds ``#[Refund Policy]`` to a message, the answer may
only come from that source. The run's prompt (Agent Run.prompt) is the single source of truth,
so the restriction applies to both the knowledge_search tool and Mandatory injection without
threading a parameter through the run entry points. A mention can only narrow what the agent
already has; it never grants access to a source the agent is not linked to.
"""

import re

import frappe

MENTION_RE = re.compile(r"#\[([^\[\]\n]{1,140})\]")
MAX_MENTIONS = 10


def parse_mentions(text: str | None) -> list[str]:
	"""Source names mentioned in ``text`` as ``#[Name]``, de-duplicated, in order."""
	seen: list[str] = []
	for name in MENTION_RE.findall(text or ""):
		name = name.strip()
		if name and name not in seen:
			seen.append(name)
		if len(seen) >= MAX_MENTIONS:
			break
	return seen


def current_run_scope() -> list[str]:
	"""Mentioned sources for the run in progress; empty means no restriction. Never raises."""
	run_id = getattr(frappe.flags, "huf_current_agent_run_id", None)
	if not run_id:
		return []
	try:
		return parse_mentions(frappe.db.get_value("Agent Run", run_id, "prompt"))
	except Exception:  # noqa: BLE001
		return []


def apply_scope(sources: list[str], scope: list[str] | None = None) -> list[str]:
	"""Narrow ``sources`` to the mentioned ones. No mention leaves them unchanged."""
	scope = current_run_scope() if scope is None else scope
	if not scope:
		return sources
	return [s for s in sources if s in scope]
