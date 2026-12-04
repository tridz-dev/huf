"""Flow-level trigger checks that the schema cannot see: a trigger that starts nothing.

A flow may have several triggers (the engine starts a run from the trigger that fired), but each one must lead
to a step. A trigger with no outgoing connection starts a run that does nothing, so the flow would look finished
while that trigger never runs anything.
"""

from __future__ import annotations

from frappe import _

UNSET_TRIGGER_TYPE = "trigger.unset"


def unconnected_trigger_issues(nodes: list[dict], make_issue) -> list:
	"""One issue per real trigger step whose ``next`` is empty. ``make_issue(node_id, field, code, message)`` builds each."""
	from huf.ai.graph.error_copy import step_title

	triggers = [
		n for n in nodes
		if isinstance(n, dict) and str(n.get("type", "")).startswith("trigger.") and n.get("type") != UNSET_TRIGGER_TYPE
	]
	others = [n for n in nodes if isinstance(n, dict) and n not in triggers]
	issues = []
	for node in triggers:
		if node.get("next"):
			continue
		if others:
			message = _("{0} is not connected to any step, so it would start nothing. Connect it to the first step or remove it.").format(step_title(node))
		else:
			message = _("{0} has no steps after it. Add a step and connect it.").format(step_title(node))
		issues.append(make_issue(node.get("id"), "next", "TRIGGER_NOT_CONNECTED", message))
	return issues
