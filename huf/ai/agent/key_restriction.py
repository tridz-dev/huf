"""The agent list of a restricted API key, carried by every run the key starts.

``huf.api.v1.scopes`` checks the agent a request names. That agent can start others while it runs,
usually on a worker that knows nothing about the key. So the list is stored on the ``Agent Run``
(``runtime_context``, which clients cannot edit), copied to the runs started from it, and checked
by the tools that start another agent.
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe

CONTEXT_KEY = "key_agents"
REQUEST_FLAG = "huf_key_agents"


def refusal(agent: str) -> str:
	return f"This API key is not permitted to use agent '{agent}'."


def agents_of(restriction: dict | None) -> list[str] | None:
	"""The only agents a credential may use, or None when it is not limited to selected agents."""
	if not restriction or restriction.get("mode") != "selected":
		return None
	return list(restriction.get("agents") or [])


@contextmanager
def request_restriction(restriction: dict | None):
	"""Runs created in this block carry the credential's agent list."""
	previous = frappe.flags.get(REQUEST_FLAG)
	frappe.flags[REQUEST_FLAG] = agents_of(restriction)
	try:
		yield
	finally:
		frappe.flags[REQUEST_FLAG] = previous


def _parse(runtime_context) -> dict:
	if isinstance(runtime_context, str) and runtime_context:
		runtime_context = frappe.parse_json(runtime_context)
	return dict(runtime_context) if isinstance(runtime_context, dict) else {}


def allowed_agents(run_id: str | None) -> list[str] | None:
	"""The agents that may be started from this run, or None for no limit."""
	limits = [frappe.flags.get(REQUEST_FLAG)]
	if run_id:
		limits.append(_parse(frappe.db.get_value("Agent Run", run_id, "runtime_context")).get(CONTEXT_KEY))
	limits = [limit for limit in limits if isinstance(limit, list)]
	if not limits:
		return None
	return [agent for agent in limits[0] if all(agent in limit for limit in limits)]


def sub_agent_refusal(run_id: str | None, agent: str) -> str | None:
	"""Why the run may not start ``agent``, or None when it may."""
	allowed = allowed_agents(run_id)
	return refusal(agent) if allowed is not None and agent not in allowed else None


def stamp(run) -> None:
	"""Store the list on a new run: from the request, its parent run or the run executing now."""
	allowed = allowed_agents(run.get("parent_run") or frappe.flags.get("huf_current_agent_run_id"))
	if allowed is not None:
		run.runtime_context = frappe.as_json({**_parse(run.get("runtime_context")), CONTEXT_KEY: allowed})


def keep(run, runtime_context: dict) -> None:
	"""Copy the stored list into a context that is about to replace the run's own."""
	allowed = _parse(run.get("runtime_context")).get(CONTEXT_KEY)
	if allowed is not None:
		runtime_context[CONTEXT_KEY] = allowed
