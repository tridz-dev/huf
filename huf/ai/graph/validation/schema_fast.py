"""Fast "is this graph schema-valid?" answer for the schema stage (Q-46: config plan/apply speed).

The full check validates every node against the ``oneOf`` union of all step types (35 for a flow), so a 60-step flow
costs about 0.4 s per pass, and a plan plus an apply run the pass several times per flow. Every branch of the union
is discriminated by a ``type`` const, so a node is valid against the union exactly when it is valid against its own
type's definition. This module checks that, with validators built once per process, and answers only True or False:
on False (or anything it cannot decide, such as a step type an installed app registered) the caller runs the full
check, which alone produces the error messages. So a valid graph gets the same result faster, and an invalid one the
same errors as before.
"""

from __future__ import annotations

from functools import lru_cache

from jsonschema import Draft202012Validator

_SCHEMA_REF: dict = {}


@lru_cache(maxsize=None)
def _shell(def_name: str) -> Draft202012Validator:
	"""The graph definition with its node list left open (the nodes are checked one by one)."""
	defs = _SCHEMA_REF["schema"]["$defs"]
	shell = dict(defs[def_name])
	props = dict(shell.get("properties") or {})
	nodes = dict(props.get("nodes") or {})
	nodes["items"] = {"type": "object"}
	props["nodes"] = nodes
	shell["properties"] = props
	return Draft202012Validator({"$defs": defs, **shell})


@lru_cache(maxsize=None)
def _node(def_name: str) -> Draft202012Validator:
	return Draft202012Validator({"$defs": _SCHEMA_REF["schema"]["$defs"], "$ref": f"#/$defs/{def_name}"})


def valid(graph, profile: str, schema: dict, node_defs: dict[str, str], def_name: str) -> bool:
	"""True only when ``graph`` certainly passes the full schema check of ``profile``."""
	if _SCHEMA_REF.get("schema") is not schema:
		_SCHEMA_REF["schema"] = schema
		_shell.cache_clear()
		_node.cache_clear()
	if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
		return False
	for node in graph["nodes"]:
		if not isinstance(node, dict) or node.get("type") not in node_defs:
			return False  # an app's step type or a broken node: the full check decides
	if not _shell(def_name).is_valid(graph):
		return False
	return all(_node(node_defs[node["type"]]).is_valid(node) for node in graph["nodes"])
