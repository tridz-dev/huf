# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""What may run on a worker thread, and the publish-time checks that keep everything else out of a branch.

Execution model (decided in the plan, v1): only steps that never touch ``frappe.db`` run on worker threads. Every
other step type (agent, tool call, docops, knowledge, send, subflow, code, ...) is refused at publish time with a
readable message, and the executor refuses them again at run time (fail closed) even if validation was bypassed.

Step records, node-output bookkeeping and all DB access stay on the orchestrating thread.

Everything here except :func:`parallel_enabled` is pure.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: Step types whose executors only read the run context: safe on a worker thread. A ``condition`` is safe only
#: when its expression reads no app facts (see :func:`unsafe_reason`).
THREAD_SAFE_TYPES = frozenset({"transform", "condition", "validate"})

#: Step types that need the database, a tool or an agent. They may run in a parallel branch ONLY while
#: ``Agent Settings.flow_parallel_worker_steps_enabled`` is on (default off); each then runs on a worker thread with
#: its own connection (see :mod:`huf.ai.flow.parallel.worker_context`). Everything else (``send.message``,
#: ``code.run``, ``flow.call``, ``human.approval``, ``state.*`` ...) stays refused.
WORKER_STEP_TYPES = frozenset({"agent.run", "tool.call", "doc.get", "doc.create", "doc.update"})

DEFAULT_MAX_CONCURRENCY = 4
HARD_MAX_CONCURRENCY = 10

FLAG_FIELD = "flow_parallel_enabled"
WORKER_STEPS_FLAG_FIELD = "flow_parallel_worker_steps_enabled"

FOREACH_MODE_PARALLEL = "parallel"


def parallel_enabled() -> bool:
	"""``Agent Settings.flow_parallel_enabled``, default off. Fails CLOSED on any read error."""
	try:
		import frappe

		return bool(int(frappe.db.get_single_value("Agent Settings", FLAG_FIELD) or 0))
	except Exception:  # noqa: BLE001 -- fail closed on any read error
		return False


def worker_steps_enabled() -> bool:
	"""``Agent Settings.flow_parallel_worker_steps_enabled`` (needs :func:`parallel_enabled` too). Fails CLOSED.

	Read on the orchestrating thread only, never from a worker.
	"""
	try:
		import frappe

		return parallel_enabled() and bool(int(frappe.db.get_single_value("Agent Settings", WORKER_STEPS_FLAG_FIELD) or 0))
	except Exception:  # noqa: BLE001 -- fail closed on any read error
		return False


def clamp_concurrency(value: Any, *, default: int = DEFAULT_MAX_CONCURRENCY) -> int:
	"""A usable ``max_concurrency``: absent or odd values give the default, anything above the hard max is capped."""
	if isinstance(value, bool) or not isinstance(value, int) or value < 1:
		return default
	return min(value, HARD_MAX_CONCURRENCY)


def _uses_facts(node: Mapping) -> bool:
	"""Whether a ``condition`` reads app facts (which call out to apps and the database)."""
	config = node.get("config") or {}
	expression = config.get("expression")
	if not isinstance(expression, str) or not expression:
		return False
	try:
		from huf.ai.flow.support import facts
		from huf.ai.graph.expressions import parse_expression

		return any(facts.names_used(parse_expression(expression)))
	except Exception:  # noqa: BLE001 -- cannot tell: treat as unsafe
		return True


def unsafe_reason(node: Mapping | None, *, worker_steps: bool = False) -> str | None:
	"""Why ``node`` cannot run inside a parallel branch, in plain words; ``None`` when it can.

	``worker_steps`` (from :func:`worker_steps_enabled`) also admits :data:`WORKER_STEP_TYPES`.
	"""
	if not isinstance(node, Mapping):
		return "points at a step that no longer exists"
	ntype = node.get("type")
	label = node.get("id") or ntype
	if ntype not in THREAD_SAFE_TYPES and not (worker_steps and ntype in WORKER_STEP_TYPES):
		return (
			f"step {label!r} ({ntype}) cannot run inside a parallel branch: it reads or writes data, "
			"which is only allowed outside parallel branches. Move it before or after the parallel step"
		)
	if ntype == "condition" and _uses_facts(node):
		return f"step {label!r} checks app facts, which cannot run inside a parallel branch. Move it outside"
	config = node.get("config") if isinstance(node.get("config"), dict) else {}
	if config.get("retry"):
		return (
			f"step {label!r} is set to try again, which a parallel branch cannot do. Remove the retry setting"
		)
	return None


def branch_chains(node: Mapping) -> list[list[str]]:
	"""The chains of step ids a ``parallel`` (``branches``) or parallel ``foreach`` (``body``) runs."""
	config = node.get("config") if isinstance(node.get("config"), dict) else {}
	if node.get("type") == "parallel":
		branches = config.get("branches")
		return (
			[[m for m in b if isinstance(m, str)] for b in branches if isinstance(b, list)]
			if isinstance(branches, list)
			else []
		)
	if is_parallel_foreach(node):
		body = config.get("body")
		return [[m for m in body if isinstance(m, str)]] if isinstance(body, list) else []
	return []


def is_parallel_foreach(node: Mapping) -> bool:
	config = node.get("config") if isinstance(node.get("config"), dict) else {}
	return node.get("type") == "foreach" and config.get("mode") == FOREACH_MODE_PARALLEL


def uses_parallel(nodes: list) -> bool:
	"""Whether any step of the graph is a ``parallel`` step or a parallel loop."""
	return any(
		isinstance(n, Mapping) and (n.get("type") == "parallel" or is_parallel_foreach(n))
		for n in nodes or []
	)


def check_branch_nodes(
	nodes: list, nodes_by_id: Mapping[str, Mapping] | None = None, *, worker_steps: bool | None = None
) -> list[tuple[str, str, str]]:
	"""``[(owner_node_id, field, message)]`` for every parallel branch / parallel loop body that breaks the rules.

	``worker_steps=None`` reads the setting.
	"""
	if worker_steps is None:
		worker_steps = worker_steps_enabled()
	by_id = nodes_by_id or {n["id"]: n for n in nodes if isinstance(n, Mapping) and "id" in n}
	problems: list[tuple[str, str, str]] = []
	for node in nodes:
		if not isinstance(node, Mapping):
			continue
		chains = branch_chains(node)
		cfg = node.get("config") if isinstance(node.get("config"), dict) else {}
		conc = cfg.get("max_concurrency")
		if (node.get("type") == "parallel" or is_parallel_foreach(node)) and conc is not None:
			if isinstance(conc, bool) or not isinstance(conc, int) or conc < 1 or conc > HARD_MAX_CONCURRENCY:
				problems.append(
					(
						node.get("id"),
						"config.max_concurrency",
						f"max_concurrency must be between 1 and {HARD_MAX_CONCURRENCY}",
					)
				)
		for ci, chain in enumerate(chains):
			field = f"config.branches[{ci}]" if node.get("type") == "parallel" else "config.body"
			for member in chain:
				reason = unsafe_reason(by_id.get(member), worker_steps=worker_steps)
				if reason:
					problems.append((node.get("id"), field, reason))
	return problems
