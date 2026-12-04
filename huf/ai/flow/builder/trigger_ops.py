"""The ``set_trigger`` operation that creates a trigger step, for the patch engine and ``create_flow_draft``.

``{"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 9 * * *"}}`` (``type`` may be used instead of
``kind``) adds the trigger step, makes it a start of the flow, replaces the unset placeholder a new draft starts
with (the placeholder's ``next`` carries over) and checks the schedule. The older forms ``{node_id}`` and
``{node_ids}`` still only choose among existing trigger steps.

``patch`` imports this module and this module imports ``patch`` inside the function, so there is no import cycle.
"""

from __future__ import annotations

import copy

from huf.ai.flow.builder import trigger_catalog as catalog


def creates_trigger(op: dict) -> bool:
	return bool(op.get("kind") or op.get("type"))


def schedule_problem(node_type: str, config: dict) -> str | None:
	"""A plain sentence when a schedule trigger's cron or time zone is wrong; None otherwise (a missing or null cron is 'unfinished')."""
	if node_type != catalog.TRIGGER_KINDS["schedule"]["type"]:
		return None
	from huf.ai.flow.support.schedule_rules import cron_problem, time_zone_problem

	cron = cron_problem(config.get("cron")) if config.get("cron") is not None else None
	return cron or time_zone_problem(config.get("time_zone"))


def apply_new_trigger(graph: dict, op: dict, schemas: dict) -> dict:
	"""Add the trigger step ``op`` names to ``graph`` (in place) and return the applied-op record."""
	from huf.ai.flow.builder import patch

	raw = op.get("kind") or op.get("type")
	node_type = catalog.resolve_trigger_type(raw)
	if not node_type or node_type not in schemas:
		raise patch.PatchError("UNKNOWN_TRIGGER", catalog.unknown_trigger_message(raw))
	taken = patch._ids(graph)
	node_id = patch._check_id(op["id"], taken) if op.get("id") is not None else patch.generate_node_id(node_type, taken)
	config = patch._check_config(schemas, node_type, op.get("config") or {}, node_id)
	problem = schedule_problem(node_type, config)
	if problem:
		raise patch.PatchError("INVALID_SCHEDULE", problem, node_id)
	node = {"id": node_id, "type": node_type, "config": copy.deepcopy(config)}
	if op.get("label"):
		node["_label"] = str(op["label"])[:120]
	carried = None
	kept = []
	for existing in patch._nodes(graph):
		if isinstance(existing, dict) and existing.get("type") == catalog.UNSET_TYPE:
			carried = carried or existing.get("next")
			node["_position"] = node.get("_position") or existing.get("_position")
			continue
		kept.append(existing)
	if not node.get("_position"):
		node.pop("_position", None)
	if carried:
		node["next"] = carried
	kept.append(node)
	graph["nodes"] = kept
	others = [e for e in patch._entry_list(graph) if any(isinstance(n, dict) and n.get("id") == e for n in kept)]
	patch._set_entry(graph, [node_id] + others)
	return {"op": "set_trigger", "node_ids": [node_id], "type": node_type}


def trigger_op(trigger) -> dict:
	"""The ``set_trigger`` op for ``create_flow_draft(trigger=...)``: ``{kind, config?, id?}``, a JSON string of it, or just a kind name."""
	import json

	from huf.ai.flow.builder.patch import PatchError

	if isinstance(trigger, str):
		text = trigger.strip()
		try:
			trigger = json.loads(text) if text.startswith("{") else {"kind": text}
		except ValueError:
			raise PatchError("INVALID_TRIGGER", "'trigger' must be an object like {\"kind\": \"schedule\", \"config\": {...}}.")
	if not isinstance(trigger, dict) or not (trigger.get("kind") or trigger.get("type")):
		raise PatchError("INVALID_TRIGGER", "'trigger' needs a 'kind'. " + catalog.unknown_trigger_message(None))
	op = {"op": "set_trigger", "kind": trigger.get("kind") or trigger.get("type")}
	for key in ("config", "id", "label"):
		if trigger.get(key) is not None:
			op[key] = trigger[key]
	return op


def wire_first_step(graph: dict, trigger_id: str | None) -> None:
	"""Point the new trigger at the first step of the flow when nothing else connects it (in place)."""
	nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]
	trigger = next((n for n in nodes if n.get("id") == trigger_id), None)
	if not trigger or trigger.get("next"):
		return
	first = next((n for n in nodes if not str(n.get("type", "")).startswith("trigger.")), None)
	if first:
		trigger["next"] = first["id"]


ALIAS = "trigger"


def alias_target(nodes: list, entries: list, node_id) -> dict | None:
	"""The flow's trigger step when ``node_id`` is the alias ``trigger`` (and no step has that id); else None."""
	if node_id != ALIAS:
		return None
	triggers = [n for n in nodes if isinstance(n, dict) and str(n.get("type", "")).startswith("trigger.")]
	return next((n for n in triggers if n.get("id") in entries), triggers[0] if triggers else None)


def not_found_message(nodes: list, node_id) -> str:
	"""``Step 'x' does not exist`` plus the real step ids, so the model can correct itself."""
	real = [n["id"] for n in nodes if isinstance(n, dict) and n.get("id")]
	return f"Step '{node_id}' does not exist. Did you mean one of: {', '.join(real) or 'none (the flow has no steps)'}?"
