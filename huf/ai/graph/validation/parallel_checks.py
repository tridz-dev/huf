# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Publish-time checks for ``parallel`` nodes: join policy, concurrency, nesting depth and shared writes.

Pure functions over the graph dict; no frappe access.
"""

from __future__ import annotations

from huf.ai.graph.parallel.helpers import (
	JOIN_FIRST_N,
	JOIN_POLICIES,
	MAX_PARALLEL_DEPTH,
	ON_ERROR_POLICIES,
)
from huf.ai.graph.validation.result import ValidationError

#: Config keys that name a context variable a step writes. Two branches writing the same name would race.
_WRITE_KEYS = ("variable", "output_variable", "assign_to", "set_variable")


def _err(code: str, node_id, field: str, message: str) -> ValidationError:
	return ValidationError(code, node_id, field, message)


def _branch_ids(node: dict) -> list[list[str]]:
	branches = (node.get("config") or {}).get("branches")
	if not isinstance(branches, list):
		return []
	return [[m for m in b if isinstance(m, str)] for b in branches if isinstance(b, list)]


def _check_policy(node: dict) -> list[ValidationError]:
	nid = node.get("id")
	cfg = node.get("config") or {}
	errors: list[ValidationError] = []
	join = cfg.get("join")
	if join is None:
		errors.append(
			_err("PARALLEL_MISSING_JOIN", nid, "config.join", "parallel node must declare a join policy")
		)
	elif join not in JOIN_POLICIES:
		errors.append(
			_err(
				"PARALLEL_BAD_JOIN",
				nid,
				"config.join",
				f"join must be one of {list(JOIN_POLICIES)}, got {join!r}",
			)
		)
	branch_count = len(_branch_ids(node))
	first_n = cfg.get("first_n")
	if join == JOIN_FIRST_N:
		if not isinstance(first_n, int) or isinstance(first_n, bool) or first_n < 1:
			errors.append(
				_err("PARALLEL_BAD_FIRST_N", nid, "config.first_n", "join 'first_n' needs first_n >= 1")
			)
		elif first_n > branch_count:
			errors.append(
				_err(
					"PARALLEL_BAD_FIRST_N",
					nid,
					"config.first_n",
					f"first_n ({first_n}) exceeds the number of branches ({branch_count})",
				)
			)
	elif first_n is not None:
		errors.append(
			_err("PARALLEL_BAD_FIRST_N", nid, "config.first_n", "first_n is only valid with join 'first_n'")
		)
	policy = cfg.get("on_branch_error")
	if policy is not None and policy not in ON_ERROR_POLICIES:
		errors.append(
			_err(
				"PARALLEL_BAD_ON_ERROR",
				nid,
				"config.on_branch_error",
				f"on_branch_error must be one of {list(ON_ERROR_POLICIES)}, got {policy!r}",
			)
		)
	conc = cfg.get("max_concurrency")
	if conc is not None and (not isinstance(conc, int) or isinstance(conc, bool) or conc < 1):
		errors.append(
			_err("PARALLEL_BAD_CONCURRENCY", nid, "config.max_concurrency", "max_concurrency must be >= 1")
		)
	return errors


def _check_shared_writes(node: dict, nodes_by_id: dict[str, dict]) -> list[ValidationError]:
	nid = node.get("id")
	errors: list[ValidationError] = []
	owner: dict[str, int] = {}
	written: dict[str, int] = {}
	for bi, members in enumerate(_branch_ids(node)):
		for member in members:
			if member in owner and owner[member] != bi:
				errors.append(
					_err(
						"PARALLEL_SHARED_NODE",
						nid,
						f"config.branches[{bi}]",
						f"node {member!r} appears in branches {owner[member]} and {bi}; branches must not share steps",
					)
				)
			owner.setdefault(member, bi)
			member_cfg = (nodes_by_id.get(member) or {}).get("config") or {}
			for key in _WRITE_KEYS:
				var = member_cfg.get(key)
				if not isinstance(var, str) or not var:
					continue
				if var in written and written[var] != bi:
					errors.append(
						_err(
							"PARALLEL_SHARED_WRITE",
							nid,
							f"config.branches[{bi}]",
							f"variable {var!r} is written by branches {written[var]} and {bi}; "
							"branches must not write the same variable",
						)
					)
				written.setdefault(var, bi)
	return errors


def _depth(node_id: str, nodes_by_id: dict[str, dict], seen: frozenset[str] = frozenset()) -> int:
	"""Parallel nesting depth rooted at ``node_id`` (1 for a parallel without nested parallels)."""
	node = nodes_by_id.get(node_id)
	if not node or node.get("type") != "parallel" or node_id in seen:
		return 0
	deepest = 0
	for members in _branch_ids(node):
		for member in members:
			deepest = max(deepest, _depth(member, nodes_by_id, seen | {node_id}))
	return 1 + deepest


def check_parallel_nodes(
	nodes: list[dict], nodes_by_id: dict[str, dict] | None = None
) -> list[ValidationError]:
	"""All parallel-specific publish checks over a graph's ``nodes``."""
	by_id = nodes_by_id or {n["id"]: n for n in nodes if isinstance(n, dict) and "id" in n}
	errors: list[ValidationError] = []
	for node in nodes:
		if not isinstance(node, dict) or node.get("type") != "parallel":
			continue
		errors.extend(_check_policy(node))
		errors.extend(_check_shared_writes(node, by_id))
		depth = _depth(node.get("id"), by_id)
		if depth > MAX_PARALLEL_DEPTH:
			errors.append(
				_err(
					"PARALLEL_TOO_DEEP",
					node.get("id"),
					"config.branches",
					f"parallel nesting depth {depth} exceeds the maximum of {MAX_PARALLEL_DEPTH}",
				)
			)
	return errors


def check_parallel_mode(nodes: list[dict], nodes_by_id: dict[str, dict], profile: str) -> list[ValidationError]:
	"""Flow ``parallel`` branches and ``foreach`` ``mode: parallel`` (T05-PR2): flag on, and only thread-safe steps inside.

	A Procedure's foreach is always sequential; a ``parallel`` node in a Flow is already refused by the node-type
	allow-list while the setting is off.
	"""
	from huf.ai.flow.parallel import safety

	errors: list[ValidationError] = []
	if profile != "flow":
		for node in nodes:
			if isinstance(node, dict) and safety.is_parallel_foreach(node):
				errors.append(
					ValidationError(
						"PARALLEL_BRANCH_UNSAFE", node.get("id"), "config.mode",
						"A loop in a procedure always runs one item at a time. Remove the parallel mode.",
					)
				)
		return errors
	if not safety.uses_parallel(nodes):
		return errors
	if not safety.parallel_enabled():
		return [
			ValidationError(
				"PARALLEL_DISABLED", node.get("id"), "config.mode",
				"Parallel loops are turned off. Ask an admin to turn on parallel flows, or use a plain loop.",
			)
			for node in nodes
			if isinstance(node, dict) and safety.is_parallel_foreach(node)
		]
	return [
		ValidationError("PARALLEL_BRANCH_UNSAFE", owner, field, message[:1].upper() + message[1:] + ".")
		for owner, field, message in safety.check_branch_nodes(nodes, nodes_by_id)
	]
