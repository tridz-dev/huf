# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Executors for the Flow ``parallel`` node and ``foreach`` ``mode: parallel`` (T05-PR2).

THREADING MODEL
---------------
By default worker threads run only steps that never touch ``frappe.db``
(:data:`~huf.ai.flow.parallel.safety.THREAD_SAFE_TYPES`); with ``worker_steps`` (off unless
``Agent Settings.flow_parallel_worker_steps_enabled``) they may also run
:data:`~huf.ai.flow.parallel.safety.WORKER_STEP_TYPES`, each in its own connection
(:mod:`~huf.ai.flow.parallel.worker_context`). Each runs over a private copy of the run context. The *orchestrating* thread (the caller of :func:`exec_parallel`) is the only
one that reads or writes the database: it checks for a cancel, writes the node's own result (the engine records the
step), and merges branch outputs into the run context -- always in branch order, never completion order.

A step that is not on the allow-list is refused here again at run time (fail closed), so a graph that got past
publish validation still never reaches ``frappe.db`` from a thread. The scheduler underneath is the one the Procedure
profile uses (:func:`huf.ai.graph.scheduler.run_parallel_branches`), with the same join policies.

CANCELLATION
------------
The scheduler call runs on a helper thread while the orchestrating thread polls ``is_cancelled`` every ``poll_s``
seconds. On a cancel, branches stop between steps; the node returns a paused ``Cancelled`` outcome within
``CANCEL_GRACE_S`` even if a branch is still finishing its current step (its result is discarded).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from typing import Any

from huf.ai.flow.parallel import context as branch_context
from huf.ai.flow.parallel import safety
from huf.ai.graph.executor import GraphContext, Outcome, PauseRequest, RoutingMode
from huf.ai.graph.parallel.helpers import (
	ON_ERROR_CONTINUE,
	ON_ERROR_FAIL,
	ParallelPolicy,
	evaluate_join,
	policy_from_config,
)
from huf.ai.graph.scheduler import (
	DEFAULT_BRANCH_TIMEOUT_S,
	BranchResult,
	ParallelLimitExceeded,
	run_parallel_branches,
)

#: Seconds a cancelled node waits for its branches before returning anyway.
CANCEL_GRACE_S = 5.0
#: Seconds between cancel checks on the orchestrating thread.
CANCEL_POLL_S = 0.5

#: ``run_node(node, branch_context) -> {"status": ..., ...}``: runs one allow-listed step over a branch context.
RunNode = Callable[[Mapping, GraphContext], dict]

_SELF_ROUTED = frozenset({"condition"})
_OFF_MESSAGE = "Parallel steps are turned off. Ask an admin to turn on parallel flows, or use a plain loop."


class _Cancelled(Exception):
	pass


def _ref(node: Mapping) -> str:
	return str(node.get("_label") or node.get("id") or "A step")


def walk_chain(
	chain: list[str],
	by_id: Mapping[str, Mapping],
	ctx: GraphContext,
	run_node: RunNode,
	cancel: threading.Event,
	*,
	worker_steps: bool = False,
) -> tuple[bool, dict, str | None, Any]:
	"""Run one branch / loop body to its end on this (worker) thread.

	Returns ``(ok, outputs_by_node_id, error, last_output)``. Follows each step's own ``next`` (or a condition's chosen
	target), bounded by the chain length plus two; refuses any step that is not allow-listed.
	"""
	outputs: dict = {}
	cursor = chain[0] if chain else None
	max_hops = len(chain) + 2
	hops = 0
	last: Any = None
	while cursor is not None:
		hops += 1
		if hops > max_hops:
			return (
				False,
				outputs,
				"The steps in this branch kept going without ending. Check how they are connected.",
				last,
			)
		if cancel.is_set():
			return False, outputs, "The run was cancelled.", last
		node = by_id.get(cursor)
		reason = safety.unsafe_reason(node, worker_steps=worker_steps)
		if reason:
			return False, outputs, f"This branch {reason}.", last
		try:
			result = run_node(node, ctx)
		except Exception:  # noqa: BLE001 -- a crashing step fails its branch, never the process
			return False, outputs, f"{_ref(node)} could not run.", last
		output = result.get("output", result.get("result"))
		ctx.record_output(cursor, output)
		outputs[cursor] = output
		last = output
		if result.get("status") != "success":
			target = node.get("on_error")
			if not target:
				return False, outputs, str(result.get("error") or f"{_ref(node)} failed."), last
			cursor = target
			continue
		cursor = result.get("next_node_id") if node.get("type") in _SELF_ROUTED else node.get("next")
	return True, outputs, None, last


def _run_scheduler(
	branch_fns: list[Callable[[], BranchResult]],
	*,
	policy: ParallelPolicy,
	max_parallel_calls: int,
	timeout_s: float,
	is_cancelled: Callable[[], bool],
	cancel: threading.Event,
	poll_s: float,
	grace_s: float,
) -> tuple[list[BranchResult] | None, BaseException | None, bool]:
	"""``(results, error, cancelled)``; polls for a cancel on the calling (orchestrating) thread."""
	box: dict = {}

	def target() -> None:
		try:
			box["results"] = run_parallel_branches(
				branch_fns, max_parallel_calls=max_parallel_calls, timeout_s=timeout_s, policy=policy
			)
		except BaseException as exc:  # noqa: BLE001 -- handed back to the orchestrating thread
			box["error"] = exc

	runner = threading.Thread(target=target, name="huf-flow-parallel", daemon=True)
	runner.start()
	cancelled = False
	while runner.is_alive():
		runner.join(poll_s)
		if not runner.is_alive():
			break
		if not cancelled and is_cancelled():
			cancelled = True
			cancel.set()
			runner.join(grace_s)
			break
	return box.get("results"), box.get("error"), cancelled


_SIBLING_CANCELLED = "branch cancelled (sibling branch failed)"


def _genuine_failure(results: list[BranchResult]) -> BranchResult | None:
	"""The lowest-index branch that really failed (not one the scheduler cancelled because a sibling failed)."""
	for r in results:
		if not r.ok and not r.skipped and r.error != _SIBLING_CANCELLED:
			return r
	return None


def _cancelled_outcome() -> Outcome:
	return Outcome.paused(PauseRequest(kind="user", status_label="Cancelled"))


def exec_parallel(
	flow_run: Any,
	node: dict,
	config: dict,
	ctx: GraphContext,
	*,
	by_id: Mapping[str, Mapping],
	run_node: RunNode,
	is_cancelled: Callable[[], bool] = lambda: False,
	enabled: Callable[[], bool] = safety.parallel_enabled,
	limits: Mapping | None = None,
	worker_steps: bool = False,
	poll_s: float = CANCEL_POLL_S,
	grace_s: float = CANCEL_GRACE_S,
) -> dict | Outcome:
	"""Run ``config.branches`` at once and join them (``config.join``, ``first_n``, ``on_branch_error``).

	Output: the list of each branch's last step output, in branch order (``None`` for a branch that failed or was not
	needed); ``branches`` carries one record per branch. Every branch step's output is also recorded on the run context
	under its own step id, in branch order.
	"""
	if not enabled():
		return {"status": "failed", "error": _OFF_MESSAGE}
	branches = [
		[m for m in b if isinstance(m, str)] for b in (config.get("branches") or []) if isinstance(b, list)
	]
	if not branches:
		return {"status": "success", "result": [], "output": [], "branches": []}

	bad = [
		reason
		for chain in branches
		for m in chain
		if (reason := safety.unsafe_reason(by_id.get(m), worker_steps=worker_steps))
	]
	if bad:  # fail closed: validation should have refused this
		return {"status": "failed", "error": f"This parallel step {bad[0]}."}

	policy_cfg = policy_from_config(config)
	policy = ParallelPolicy(
		join=policy_cfg.join,
		first_n=policy_cfg.first_n,
		max_concurrency=safety.clamp_concurrency(config.get("max_concurrency")),
		on_branch_error=policy_cfg.on_branch_error,
	)
	max_calls = config.get("max_parallel_calls") or (limits or {}).get("max_parallel_calls") or len(branches)
	timeout_s = (config["timeout_ms"] / 1000.0) if config.get("timeout_ms") else DEFAULT_BRANCH_TIMEOUT_S
	cancel = threading.Event()

	def make(index: int, chain: list[str]) -> Callable[[], BranchResult]:
		def run() -> BranchResult:
			private = branch_context.fork_context(ctx)
			ok, outputs, error, last = walk_chain(
				chain, by_id, private, run_node, cancel, worker_steps=worker_steps
			)
			return BranchResult(
				index=index, ok=ok, node_outputs=outputs, error=error, visits=[("last", last)]
			)

		return run

	fns = [make(i, chain) for i, chain in enumerate(branches)]
	try:
		results, error, cancelled = _run_scheduler(
			fns,
			policy=policy,
			max_parallel_calls=max_calls,
			timeout_s=timeout_s,
			is_cancelled=is_cancelled,
			cancel=cancel,
			poll_s=poll_s,
			grace_s=grace_s,
		)
	finally:
		cancel.set()  # no branch keeps starting steps once the node is done
	if cancelled:
		flow_run.status = "Cancelled"
		return _cancelled_outcome()
	if isinstance(error, ParallelLimitExceeded):
		return {
			"status": "failed",
			"error": f"This parallel step has {len(branches)} branches, but the flow allows {max_calls} at once. Raise the limit or remove branches.",
		}
	if error is not None or results is None:
		return {"status": "failed", "error": "This parallel step could not run its branches."}

	verdict = evaluate_join(results, policy)
	records, lasts = [], []
	for r in results:
		last = dict(r.visits or []).get("last") if r.ok else None
		lasts.append(last)
		state = "success" if r.ok else ("skipped" if r.skipped else "failed")
		records.append({"index": r.index, "status": state, "error": None if r.ok or r.skipped else r.error})
	branch_context.merge_outputs(ctx, [r.node_outputs for r in results if r.ok])
	ctx.record_output(node.get("id"), lasts)
	if not verdict.ok:
		failure = _genuine_failure(results) or verdict.failure
		why = (
			("timed out" if failure.timed_out else failure.error)
			if failure is not None
			else f"the {policy.join} rule was not met"
		)
		return {
			"status": "failed",
			"error": f"{_ref(node)} failed in branch {(failure.index + 1) if failure else '?'}: {why}",
			"branches": records,
			"output": lasts,
		}
	return {"status": "success", "result": lasts, "output": lasts, "branches": records}


def exec_parallel_foreach(
	flow_run: Any,
	node: dict,
	config: dict,
	ctx: GraphContext,
	items: list,
	*,
	by_id: Mapping[str, Mapping],
	run_node: RunNode,
	is_cancelled: Callable[[], bool] = lambda: False,
	enabled: Callable[[], bool] = safety.parallel_enabled,
	worker_steps: bool = False,
	poll_s: float = CANCEL_POLL_S,
	grace_s: float = CANCEL_GRACE_S,
) -> dict | Outcome:
	"""``foreach`` with ``mode: parallel``: one private context per item, ``collect`` kept in item order.

	``items`` has already been resolved and capped by the caller. ``on_item_error: skip`` drops a failed item (as the
	sequential loop does); ``fail`` stops starting new items and fails the node.
	"""
	if not enabled():
		return {"status": "failed", "error": _OFF_MESSAGE}
	body = [m for m in (config.get("body") or []) if isinstance(m, str)]
	bad = [reason for m in body if (reason := safety.unsafe_reason(by_id.get(m), worker_steps=worker_steps))]
	if bad:
		return {"status": "failed", "error": f"This loop {bad[0]}."}
	if not items:
		return {"status": "success", "result": [], "output": [], "skipped": []}

	item_var = config.get("item_var") or "item"
	index_var = config.get("index_var") or "index"
	collect_ref = config.get("collect")
	skip = config.get("on_item_error", "fail") == "skip"
	policy = ParallelPolicy(
		max_concurrency=safety.clamp_concurrency(config.get("max_concurrency")),
		on_branch_error=ON_ERROR_CONTINUE if skip else ON_ERROR_FAIL,
	)
	cancel = threading.Event()

	def make(index: int, item: Any) -> Callable[[], BranchResult]:
		def run() -> BranchResult:
			private = branch_context.fork_context(ctx)
			private.loop_vars = ctx.loop_vars | {item_var, index_var}
			private.push_foreach(item, index)
			private.data[item_var] = item
			private.data[index_var] = index
			ok, outputs, error, _last = walk_chain(
				body, by_id, private, run_node, cancel, worker_steps=worker_steps
			)
			collected = private.resolve(collect_ref) if ok and collect_ref is not None else None
			return BranchResult(
				index=index, ok=ok, node_outputs=outputs, error=error, visits=[("collect", collected)]
			)

		return run

	fns = [make(i, item) for i, item in enumerate(items)]
	try:
		results, error, cancelled = _run_scheduler(
			fns,
			policy=policy,
			max_parallel_calls=len(fns),
			timeout_s=float(config.get("timeout_ms") or 0) / 1000.0 or DEFAULT_BRANCH_TIMEOUT_S,
			is_cancelled=is_cancelled,
			cancel=cancel,
			poll_s=poll_s,
			grace_s=grace_s,
		)
	finally:
		cancel.set()
	if cancelled:
		flow_run.status = "Cancelled"
		return _cancelled_outcome()
	if error is not None or results is None:
		return {"status": "failed", "error": f"{_ref(node)} could not run its items."}

	collected, skipped, last_ok = [], [], None
	for r in results:
		if r.ok:
			collected.append(dict(r.visits).get("collect"))
			last_ok = r
		elif skip or r.skipped:
			skipped.append({"index": r.index, "error": r.error})
	if not skip:
		failure = _genuine_failure(results)
		if failure is not None:
			return {
				"status": "failed",
				"error": f"{_ref(node)} stopped at item {failure.index + 1}: {failure.error}",
			}
	if last_ok is not None:  # the same outputs a sequential loop leaves behind: the last item's
		branch_context.merge_outputs(ctx, [last_ok.node_outputs])
	return {"status": "success", "result": collected, "output": collected, "skipped": skipped}
