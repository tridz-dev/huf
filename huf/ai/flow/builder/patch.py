"""Pure draft-graph patch engine for the Hub flow builder (T06-PR2a).

The model never regenerates a whole flow. It sends a short list of small operations and this module applies
them to a copy of the stored graph. Nothing here touches the database or the session: the node-type
descriptors (``build_node_schemas()``) are passed in, so the module is testable without a site.

Operations (each a dict with an ``op`` key):

* ``add_node``           ``{type, id?, config?, label?, next?}`` (``id`` defaults to ``<type>_<n>``)
* ``update_node_config`` ``{node_id, config}`` (shallow merge; a value of ``null`` removes the key)
* ``remove_node``        ``{node_id}`` (every pointer to it is cleared; the entry node cannot be removed)
* ``connect``            ``{from, to, port?}`` (``port``: ``next`` by default, ``error``, or a config field that
  holds a step id, e.g. ``on_true``; a field that holds a list of step ids gets the target appended)
* ``disconnect``         ``{from, port?, to?}``
* ``set_trigger``        ``{node_id}`` or ``{node_ids: [...]}``: the steps that start the flow
* ``rename``             ``{node_id, new_id}`` (every pointer follows)
* ``move``               ``{node_id, x, y}``

The whole patch is atomic: the first failing operation raises :class:`PatchError` and the caller keeps its
original graph (the input is never mutated). Declarative only: secrets, pre-approved tool calls and code
bodies cannot be set here; an administrator finishes those in the canvas.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

MAX_OPS = 50
NODE_ID_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
NODE_ID_MAX = 64

#: Step types the Hub may not create or edit at all (code bodies are admin-only).
FORBIDDEN_TYPES = frozenset({"code.run"})
#: Config fields the Hub may never set, per step type (``*`` = every type).
FORBIDDEN_FIELDS = {
	"*": frozenset({"approved"}),
	"trigger.webhook": frozenset({"secret", "secret_hidden"}),
}
#: Keys on a step the engine knows about; anything else on ``add_node`` is rejected.
_PORT_NEXT = "next"
_PORT_ERROR = "error"


class PatchError(ValueError):
	"""One operation could not be applied. ``code`` is stable, ``message`` is a plain sentence."""

	def __init__(self, code: str, message: str, node_id: str | None = None, op_index: int | None = None):
		super().__init__(message)
		self.code = code
		self.node_id = node_id
		self.message = message
		self.op_index = op_index

	def as_dict(self) -> dict:
		return {"code": self.code, "node_id": self.node_id, "message": self.message, "op_index": self.op_index}


# ---------------------------------------------------------------------------
# Schema helpers
# ---------------------------------------------------------------------------


def _is_node_id_ref(prop: Any) -> bool:
	return isinstance(prop, dict) and str(prop.get("$ref", "")).endswith("/NodeId")


def _is_node_id_list(prop: Any) -> bool:
	return isinstance(prop, dict) and prop.get("type") == "array" and _is_node_id_ref(prop.get("items"))


def _config_props(schemas: dict, node_type: str) -> dict:
	descriptor = schemas.get(node_type) or {}
	return ((descriptor.get("json_schema") or {}).get("properties")) or {}


def _allows_extra_config(schemas: dict, node_type: str) -> bool:
	return (schemas.get(node_type) or {}).get("json_schema", {}).get("additionalProperties") is not False


def node_id_ports(schemas: dict, node_type: str) -> dict[str, str]:
	"""``{config field: "scalar" | "list"}`` for every field of ``node_type`` that points at another step."""
	ports = {}
	for name, prop in _config_props(schemas, node_type).items():
		if _is_node_id_ref(prop):
			ports[name] = "scalar"
		elif _is_node_id_list(prop):
			ports[name] = "list"
	return ports


def _forbidden_fields(node_type: str) -> frozenset:
	return FORBIDDEN_FIELDS["*"] | FORBIDDEN_FIELDS.get(node_type, frozenset())


# ---------------------------------------------------------------------------
# Graph helpers
# ---------------------------------------------------------------------------


def _nodes(graph: dict) -> list[dict]:
	nodes = graph.get("nodes")
	if not isinstance(nodes, list):
		raise PatchError("INVALID_GRAPH", "The flow has no list of steps.")
	return nodes


def _find(graph: dict, node_id: Any, *, field: str = "node_id") -> dict:
	if not isinstance(node_id, str) or not node_id:
		raise PatchError("MISSING_FIELD", f"'{field}' is required.", None)
	for node in _nodes(graph):
		if isinstance(node, dict) and node.get("id") == node_id:
			return node
	raise PatchError("NODE_NOT_FOUND", f"Step '{node_id}' does not exist.", node_id)


def _ids(graph: dict) -> set[str]:
	return {n.get("id") for n in _nodes(graph) if isinstance(n, dict)}


def _check_id(value: Any, taken: set[str]) -> str:
	if not isinstance(value, str) or not NODE_ID_RE.match(value) or len(value) > NODE_ID_MAX:
		raise PatchError(
			"INVALID_NODE_ID",
			f"Step id {value!r} must start with a letter or underscore, use only letters, digits and "
			f"underscores, and be at most {NODE_ID_MAX} characters.",
			value if isinstance(value, str) else None,
		)
	if value in taken:
		raise PatchError("NODE_ID_EXISTS", f"A step with id '{value}' already exists.", value)
	return value


def generate_node_id(node_type: str, taken: set[str]) -> str:
	"""``<type>_<n>`` with the smallest free ``n`` (``tool_call_1``, ``tool_call_2`` ...): stable and readable."""
	stem = re.sub(r"[^a-zA-Z0-9]+", "_", node_type).strip("_").lower() or "step"
	if not re.match(r"[a-zA-Z_]", stem[0]):
		stem = f"s_{stem}"
	stem = stem[: NODE_ID_MAX - 6]
	number = 1
	while f"{stem}_{number}" in taken:
		number += 1
	return f"{stem}_{number}"


def _entry_list(graph: dict) -> list[str]:
	entry = graph.get("entry")
	if isinstance(entry, list):
		return list(entry)
	return [entry] if entry else []


def _set_entry(graph: dict, ids: list[str]) -> None:
	graph["entry"] = ids[0] if len(ids) == 1 else list(ids)


def _check_config(schemas: dict, node_type: str, config: Any, node_id: str | None) -> dict:
	if not isinstance(config, dict):
		raise PatchError("INVALID_CONFIG", "'config' must be an object.", node_id)
	props = _config_props(schemas, node_type)
	blocked = _forbidden_fields(node_type)
	for key in config:
		if key in blocked:
			raise PatchError(
				"FORBIDDEN_FIELD",
				f"'{key}' on a {node_type} step cannot be set by the builder. An administrator sets it in the canvas.",
				node_id,
			)
		if key not in props and not _allows_extra_config(schemas, node_type):
			raise PatchError(
				"UNKNOWN_CONFIG_KEY",
				f"'{key}' is not a setting of a {node_type} step. Known settings: {', '.join(sorted(props)) or 'none'}.",
				node_id,
			)
	return config


def _check_type(schemas: dict, node_type: Any) -> str:
	if node_type in FORBIDDEN_TYPES:
		raise PatchError(
			"FORBIDDEN_TYPE",
			f"'{node_type}' steps cannot be created or edited by the builder. An administrator adds them in the canvas.",
		)
	if not isinstance(node_type, str) or node_type not in schemas:
		raise PatchError("UNKNOWN_TYPE", f"Unknown step type: {node_type!r}.")
	return node_type


def _scrub(value: Any, node_id: str, id_keys: set[str]) -> Any:
	"""A copy of ``value`` with every pointer to ``node_id`` removed (dict keys in ``id_keys``, list items, ``node_id``)."""
	if isinstance(value, dict):
		out = {}
		for key, item in value.items():
			if item == node_id and (key in id_keys or key == "node_id"):
				continue
			out[key] = _scrub(item, node_id, id_keys)
		return out
	if isinstance(value, list):
		kept = []
		for item in value:
			if item == node_id:
				continue
			if isinstance(item, dict) and item.get("node_id") == node_id:
				continue
			kept.append(_scrub(item, node_id, id_keys))
		return kept
	return value


def _rewrite(value: Any, old: str, new: str, id_keys: set[str]) -> Any:
	if isinstance(value, dict):
		return {
			key: (new if item == old and (key in id_keys or key == "node_id") else _rewrite(item, old, new, id_keys))
			for key, item in value.items()
		}
	if isinstance(value, list):
		return [new if item == old else _rewrite(item, old, new, id_keys) for item in value]
	return value


def _all_id_keys(schemas: dict) -> set[str]:
	keys = {"next", "on_error"}
	for node_type in schemas:
		keys.update(node_id_ports(schemas, node_type))
	return keys


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------


def _op_add_node(graph, op, schemas):
	node_type = _check_type(schemas, op.get("type"))
	taken = _ids(graph)
	node_id = _check_id(op["id"], taken) if op.get("id") is not None else generate_node_id(node_type, taken)
	config = _check_config(schemas, node_type, op.get("config") or {}, node_id)
	node = {"id": node_id, "type": node_type, "config": copy.deepcopy(config)}
	if op.get("label"):
		node["_label"] = str(op["label"])[:120]
	_nodes(graph).append(node)
	if op.get("next"):
		_connect(graph, node_id, op["next"], _PORT_NEXT, schemas)
	return {"op": "add_node", "node_id": node_id, "type": node_type}


def _op_update_node_config(graph, op, schemas):
	node = _find(graph, op.get("node_id"))
	if node.get("type") in FORBIDDEN_TYPES:
		raise PatchError("FORBIDDEN_TYPE", f"'{node.get('type')}' steps cannot be edited by the builder.", node["id"])
	changes = _check_config(schemas, node.get("type"), op.get("config"), node["id"])
	config = node.setdefault("config", {})
	if not isinstance(config, dict):
		config = node["config"] = {}
	for key, value in changes.items():
		if value is None:
			config.pop(key, None)
		else:
			config[key] = copy.deepcopy(value)
	return {"op": "update_node_config", "node_id": node["id"], "keys": sorted(changes)}


def _op_remove_node(graph, op, schemas):
	node = _find(graph, op.get("node_id"))
	node_id = node["id"]
	entries = _entry_list(graph)
	if node_id in entries:
		raise PatchError(
			"CANNOT_REMOVE_ENTRY",
			f"'{node_id}' starts the flow. Use set_trigger to choose another start first.",
			node_id,
		)
	id_keys = _all_id_keys(schemas)
	graph["nodes"] = [
		_scrub(n, node_id, id_keys) for n in _nodes(graph) if isinstance(n, dict) and n.get("id") != node_id
	]
	handler = graph.get("error_handler")
	if isinstance(handler, dict) and handler.get("next") == node_id:
		graph.pop("error_handler")
	return {"op": "remove_node", "node_id": node_id}


def _resolve_port(schemas, node, port):
	"""``("next"|"error"|"scalar"|"list", port)`` after checking the step really has that port."""
	port = port or _PORT_NEXT
	node_type = node.get("type")
	if port == _PORT_NEXT:
		if not (schemas.get(node_type) or {}).get("routing", {}).get("next", True):
			raise PatchError(
				"PORT_NOT_ALLOWED",
				f"A {node_type} step has no single 'next'; use one of its own ports: "
				f"{', '.join(sorted(node_id_ports(schemas, node_type))) or 'none'}.",
				node["id"],
			)
		return _PORT_NEXT
	if port in (_PORT_ERROR, "on_error"):
		return _PORT_ERROR
	kind = node_id_ports(schemas, node_type).get(port)
	if not kind:
		raise PatchError(
			"UNKNOWN_PORT",
			f"A {node_type} step has no port '{port}'. Ports: next, error"
			+ "".join(f", {p}" for p in sorted(node_id_ports(schemas, node_type)))
			+ ".",
			node["id"],
		)
	return kind


def _connect(graph, source_id, target_id, port, schemas):
	source = _find(graph, source_id, field="from")
	target = _find(graph, target_id, field="to")
	if source["id"] == target["id"]:
		raise PatchError("SELF_LOOP", "A step cannot connect to itself.", source["id"])
	kind = _resolve_port(schemas, source, port)
	if kind == _PORT_NEXT:
		source["next"] = target["id"]
	elif kind == _PORT_ERROR:
		source["on_error"] = target["id"]
	elif kind == "scalar":
		source.setdefault("config", {})[port] = target["id"]
	else:
		items = source.setdefault("config", {}).setdefault(port, [])
		if target["id"] not in items:
			items.append(target["id"])
	return source, target


def _op_connect(graph, op, schemas):
	source, target = _connect(graph, op.get("from"), op.get("to"), op.get("port"), schemas)
	return {"op": "connect", "from": source["id"], "to": target["id"], "port": op.get("port") or _PORT_NEXT}


def _op_disconnect(graph, op, schemas):
	source = _find(graph, op.get("from"), field="from")
	kind = _resolve_port(schemas, source, op.get("port"))
	port = op.get("port") or _PORT_NEXT
	target = op.get("to")
	if kind == _PORT_NEXT:
		source.pop("next", None)
	elif kind == _PORT_ERROR:
		source.pop("on_error", None)
	elif kind == "scalar":
		(source.get("config") or {}).pop(port, None)
	else:
		items = (source.get("config") or {}).get(port) or []
		source["config"][port] = [i for i in items if target is not None and i != target] if target else []
	return {"op": "disconnect", "from": source["id"], "port": port}


def _op_set_trigger(graph, op, schemas):
	raw = op.get("node_ids") if op.get("node_ids") is not None else [op.get("node_id")]
	if not isinstance(raw, list) or not raw:
		raise PatchError("MISSING_FIELD", "'node_id' (or 'node_ids') is required.")
	chosen = []
	for node_id in raw:
		node = _find(graph, node_id)
		if not str(node.get("type", "")).startswith("trigger."):
			raise PatchError("NOT_A_TRIGGER", f"'{node['id']}' is a {node.get('type')} step, not a trigger.", node["id"])
		if node["id"] not in chosen:
			chosen.append(node["id"])
	_set_entry(graph, chosen)
	return {"op": "set_trigger", "node_ids": chosen}


def _op_rename(graph, op, schemas):
	node = _find(graph, op.get("node_id"))
	old = node["id"]
	new = _check_id(op.get("new_id"), _ids(graph))
	id_keys = _all_id_keys(schemas)
	graph["nodes"] = [_rewrite(n, old, new, id_keys) if isinstance(n, dict) else n for n in _nodes(graph)]
	for n in graph["nodes"]:
		if n.get("id") == old:
			n["id"] = new
	entries = _entry_list(graph)
	if entries:
		_set_entry(graph, [new if e == old else e for e in entries])
	handler = graph.get("error_handler")
	if isinstance(handler, dict) and handler.get("next") == old:
		handler["next"] = new
	return {"op": "rename", "node_id": old, "new_id": new}


def _op_move(graph, op, schemas):
	node = _find(graph, op.get("node_id"))
	x, y = op.get("x"), op.get("y")
	if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
		raise PatchError("INVALID_POSITION", "'x' and 'y' must be numbers.", node["id"])
	node["_position"] = {"x": x, "y": y}
	return {"op": "move", "node_id": node["id"]}


_OPS = {
	"add_node": _op_add_node,
	"update_node_config": _op_update_node_config,
	"remove_node": _op_remove_node,
	"connect": _op_connect,
	"disconnect": _op_disconnect,
	"set_trigger": _op_set_trigger,
	"rename": _op_rename,
	"move": _op_move,
}
OP_NAMES = tuple(_OPS)


def coerce_ops(ops: Any) -> Any:
	"""Accept what a model really sends: a list, a JSON string of a list, or a list of JSON-string items.

	Anything that cannot be decoded raises :class:`PatchError` ``INVALID_OP`` with the item index.
	"""
	if isinstance(ops, str):
		try:
			ops = json.loads(ops)
		except ValueError:
			raise PatchError("INVALID_OP", "'ops' must be a list of operation objects (or a JSON-encoded list).") from None
		if isinstance(ops, dict):
			ops = [ops]
	if not isinstance(ops, (list, tuple)):
		return ops
	out = []
	for index, item in enumerate(ops):
		if isinstance(item, str):
			try:
				item = json.loads(item)
			except ValueError:
				exc = PatchError("INVALID_OP", f"Operation {index} is a string that is not valid JSON; send an object like {{\"op\": \"add_node\", ...}}.")
				exc.op_index = index
				raise exc from None
		out.append(item)
	return out


def apply_ops(graph: dict, ops: list, schemas: dict) -> tuple[dict, list[dict]]:
	"""Apply ``ops`` to a deep copy of ``graph``; return ``(new_graph, applied)``.

	``schemas`` is ``build_node_schemas()``. Raises :class:`PatchError` (with the failing op's index) on the first
	problem; the caller's ``graph`` is never modified, so a failed patch changes nothing.
	"""
	ops = coerce_ops(ops)
	if not isinstance(ops, list) or not ops:
		raise PatchError("NO_OPS", "Send at least one operation.")
	if len(ops) > MAX_OPS:
		raise PatchError("TOO_MANY_OPS", f"At most {MAX_OPS} operations per call; got {len(ops)}.")
	if not isinstance(graph, dict):
		raise PatchError("INVALID_GRAPH", "The flow definition is not an object.")
	work = copy.deepcopy(graph)
	applied = []
	for index, op in enumerate(ops):
		try:
			if not isinstance(op, dict):
				raise PatchError("INVALID_OP", "Each operation must be an object with an 'op' key.")
			handler = _OPS.get(op.get("op"))
			if not handler:
				raise PatchError("UNKNOWN_OP", f"Unknown operation {op.get('op')!r}. Use one of: {', '.join(OP_NAMES)}.")
			applied.append(handler(work, op, schemas))
		except PatchError as exc:
			exc.op_index = index
			raise
	return work, applied


def summarize(graph: dict) -> dict:
	"""Compact view of a graph for a preview: step list, edges and the entry."""
	nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]
	id_keys = {"on_true", "on_false", "fallback_next", "default", "approve_next", "reject_next", "timeout_next"}
	edges = []
	for node in nodes:
		if node.get("next"):
			edges.append({"from": node["id"], "to": node["next"], "port": "next"})
		if node.get("on_error"):
			edges.append({"from": node["id"], "to": node["on_error"], "port": "error"})
		for key, value in (node.get("config") or {}).items():
			if key in id_keys and isinstance(value, str) and value:
				edges.append({"from": node["id"], "to": value, "port": key})
			elif key == "body" and isinstance(value, list):
				edges.extend({"from": node["id"], "to": v, "port": key} for v in value if isinstance(v, str))
	return {
		"entry": graph.get("entry"),
		"nodes": [{"id": n.get("id"), "type": n.get("type"), "label": n.get("_label", "")} for n in nodes],
		"edges": edges,
	}


def new_graph(limits: dict, label: str = "Choose what starts this flow") -> dict:
	"""A minimal valid empty graph: one unset trigger, matching what the canvas creates for a new flow."""
	return {
		"schema_version": "1.0.0",
		"profile": "flow",
		"fingerprint": "0" * 64,
		"entry": "empty_trigger",
		"nodes": [
			{
				"id": "empty_trigger",
				"type": "trigger.unset",
				"config": {},
				"next": None,
				"_position": {"x": 250, "y": 100},
				"_label": label,
				"_icon": "CircleDashed",
			}
		],
		"contract": {
			"input_schema": {"type": "object"},
			"output_schema": {"type": "object"},
			"applies_when": [],
			"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
			"limits": dict(limits),
		},
	}
