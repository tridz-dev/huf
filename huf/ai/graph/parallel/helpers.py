# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Frappe-free policy helpers shared by the Procedure scheduler and the (later) Flow ``parallel`` node.

Join policies (``join``):

* ``all``      every branch must finish; with ``on_branch_error: fail`` (default) one failure fails the node.
* ``any``      the node succeeds as soon as one branch succeeds; the rest are skipped.
* ``first_n``  the node succeeds as soon as ``first_n`` branches succeed; the rest are skipped.

``on_branch_error``:

* ``fail``     (default) the first branch failure fails the node and stops branches not yet started.
* ``continue`` failures are tolerated; the node is judged only by its join quorum. For ``all`` that means every
  branch ran to completion and the node succeeds even when some failed (failures are reported, not raised).

Everything here is pure: no ``frappe`` import, safe on any thread.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

JOIN_ALL = "all"
JOIN_ANY = "any"
JOIN_FIRST_N = "first_n"
JOIN_POLICIES = (JOIN_ALL, JOIN_ANY, JOIN_FIRST_N)

ON_ERROR_FAIL = "fail"
ON_ERROR_CONTINUE = "continue"
ON_ERROR_POLICIES = (ON_ERROR_FAIL, ON_ERROR_CONTINUE)

#: Deepest allowed ``parallel`` inside ``parallel`` (the outer node is depth 1).
MAX_PARALLEL_DEPTH = 2


@dataclass(frozen=True)
class ParallelPolicy:
	join: str = JOIN_ALL
	first_n: int | None = None
	max_concurrency: int | None = None
	on_branch_error: str = ON_ERROR_FAIL

	@property
	def is_default(self) -> bool:
		return (
			self.join == JOIN_ALL and self.max_concurrency is None and self.on_branch_error == ON_ERROR_FAIL
		)


def policy_from_config(config: Mapping[str, Any] | None) -> ParallelPolicy:
	"""Read the policy off a ``parallel`` node's config; absent keys give the legacy behaviour."""
	cfg = config or {}
	return ParallelPolicy(
		join=cfg.get("join") or JOIN_ALL,
		first_n=cfg.get("first_n"),
		max_concurrency=cfg.get("max_concurrency"),
		on_branch_error=cfg.get("on_branch_error") or ON_ERROR_FAIL,
	)


def required_successes(policy: ParallelPolicy, branch_count: int) -> int:
	"""Successful branches needed to satisfy the join."""
	if policy.join == JOIN_ANY:
		return 1
	if policy.join == JOIN_FIRST_N:
		return max(1, min(int(policy.first_n or 1), branch_count))
	return 0 if policy.on_branch_error == ON_ERROR_CONTINUE else branch_count


def should_stop(policy: ParallelPolicy, branch_count: int, ok: int, failed: int) -> bool:
	"""True once the outcome is decided and no further branch needs to start/finish."""
	if failed and policy.on_branch_error == ON_ERROR_FAIL:
		return True
	if policy.join == JOIN_ALL:
		return False
	need = required_successes(policy, branch_count)
	if ok >= need:
		return True
	# Quorum can no longer be reached.
	return branch_count - failed < need


def join_satisfied(policy: ParallelPolicy, branch_count: int, ok: int, failed: int) -> bool:
	if failed and policy.on_branch_error == ON_ERROR_FAIL:
		return False
	return ok >= required_successes(policy, branch_count)


@dataclass(frozen=True)
class JoinVerdict:
	ok: bool
	failure: Any = None
	"""First (lowest index) genuinely failed branch result, or ``None``."""


def evaluate_join(results: Sequence[Any], policy: ParallelPolicy) -> JoinVerdict:
	"""Judge finished ``BranchResult``-like objects (``ok``/``skipped``/``index`` attributes)."""
	ok = sum(1 for r in results if r.ok)
	failed_results = [r for r in results if not r.ok and not getattr(r, "skipped", False)]
	satisfied = join_satisfied(policy, len(results), ok, len(failed_results))
	failure = failed_results[0] if failed_results else None
	return JoinVerdict(ok=satisfied, failure=failure)


def effective_workers(branch_count: int, max_concurrency: int | None) -> int:
	if max_concurrency and max_concurrency > 0:
		return max(1, min(branch_count, max_concurrency))
	return branch_count
