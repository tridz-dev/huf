"""Fast "is this graph schema-valid?" answer for the schema stage (Q-46: config plan/apply speed).

The full check validates every node against the ``oneOf`` union of all step types (35 for a flow), so a 60-step flow
costs about 0.4 s per pass, and a plan plus an apply run the pass several times per flow. Every branch of the union
is discriminated by a ``type`` const, so a node is valid against the union exactly when it is valid against its own
type's definition. This module checks that, with validators built once per process, and answers only True or False:
on False (or anything it cannot decide, such as a step type an installed app registered) the caller runs the full
check, which alone produces the error messages. So a valid graph gets the same result faster, and an invalid one the
same errors as before.

One config apply checks the same flow graph several times (the re-plan, the draft and publish modes, the Flow record's
own validation and the publish preflight). The answer depends only on the graph, so it is kept for the rest of the
request (on ``frappe.local``), keyed by a hash of the graph's ``repr``: a changed graph is a new key and is checked
again, and nothing outlives the request or job.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache

from jsonschema import Draft202012Validator

_SCHEMA_REF: dict = {}
_MEMO_ATTR = "huf_graph_schema_valid"
_MEMO_MAX = 128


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


def _request_memo() -> dict | None:
	"""This request's answers, or None outside a Frappe request/job (then nothing is kept)."""
	try:
		import frappe

		local = frappe.local
		memo = getattr(local, _MEMO_ATTR, None)
		if memo is None or len(memo) >= _MEMO_MAX:
			memo = {}
			setattr(local, _MEMO_ATTR, memo)
		return memo
	except Exception:
		return None


def valid(graph, profile: str, schema: dict, node_defs: dict[str, str], def_name: str) -> bool:
	"""True only when ``graph`` certainly passes the full schema check of ``profile``."""
	if _SCHEMA_REF.get("schema") is not schema:
		_SCHEMA_REF["schema"] = schema
		_shell.cache_clear()
		_node.cache_clear()
		memo = _request_memo()
		if memo is not None:
			memo.clear()
	memo = _request_memo()
	if memo is None:
		return _valid(graph, node_defs, def_name)
	key = (def_name, hashlib.sha256(repr(graph).encode()).hexdigest())
	if key not in memo:
		memo[key] = _valid(graph, node_defs, def_name)
	return memo[key]


def _valid(graph, node_defs: dict[str, str], def_name: str) -> bool:
	if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
		return False
	for node in graph["nodes"]:
		if not isinstance(node, dict) or node.get("type") not in node_defs:
			return False  # an app's step type or a broken node: the full check decides
	if not _shell(def_name).is_valid(graph):
		return False
	return all(_node(node_defs[node["type"]]).is_valid(node) for node in graph["nodes"])
