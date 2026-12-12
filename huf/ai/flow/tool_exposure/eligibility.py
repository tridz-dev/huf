"""Which flows may be exposed to an agent as a tool, and why not. Pure functions: no database access."""

from __future__ import annotations

import re

#: A step of these types can stop to wait for a person or a timer, so the calling agent could never get an answer.
INTERACTIVE_TYPES = frozenset({"human.approval", "wait", "handoff", "agent.run"})
TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,48}$")


def is_interactive(node_type: str) -> bool:
	return node_type in INTERACTIVE_TYPES or str(node_type or "").startswith("human.")


def ineligibility_reasons(flow: dict, graph: dict | None, has_version: bool, owner_app: str | None = None) -> list[str]:
	"""Readable reasons a flow cannot be a tool (empty list = eligible)."""
	reasons: list[str] = []
	if owner_app:
		reasons.append("App-owned flows are run by their app and cannot be exposed as agent tools.")
	if flow.get("status") != "Active":
		reasons.append("The flow must be published (status Active).")
	elif not has_version:
		reasons.append("The flow has no published version yet; publish it again to record one.")
	if not isinstance(graph, dict):
		return [*reasons, "The flow definition is not valid."]
	nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]
	entry = graph.get("entry")
	entries = [entry] if isinstance(entry, str) else [e for e in (entry or []) if isinstance(e, str)]
	types = {n.get("id"): n.get("type") for n in nodes}
	if not entries or any(str(types.get(e) or "") == "trigger.unset" for e in entries):
		reasons.append("The flow needs a configured starting step.")
	schema = (graph.get("contract") or {}).get("input_schema")
	props = schema.get("properties") if isinstance(schema, dict) else None
	if not isinstance(schema, dict) or schema.get("type") != "object" or not isinstance(props, dict) or not props:
		reasons.append("The flow needs a typed input schema (an object with at least one property) so the agent knows what to send.")
	bad = sorted({str(n.get("type")) for n in nodes if is_interactive(str(n.get("type") or ""))})
	if bad:
		reasons.append("The flow has steps that wait for a person or hand over the conversation: " + ", ".join(bad) + ".")
	if not any(n.get("type") == "output" for n in nodes):
		reasons.append("The flow needs an output step so the agent gets a result back.")
	return reasons


def tool_name_problem(name: str | None) -> str | None:
	if name and not TOOL_NAME_RE.match(name):
		return "The tool name may only use letters, digits, underscore and dash (at most 48 characters)."
	return None
