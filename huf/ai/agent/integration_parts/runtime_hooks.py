"""Run-time hooks: idempotency stamp, trace ids, runtime-pool routing, run attempts and pool sweeps.

Moved out of ``huf.ai.agent.integration`` unchanged; that module re-exports these names. Its globals (``frappe`` ...)
are reached through a function-level ``from huf.ai.agent import integration`` so patches on it still apply.
"""

# Sentinel: a queued run left Queued because its pool is at capacity.
_POOL_DEFERRED = object()


def _idempotency_stamp(agent_run, tool_call_id):
	"""Ledger fields (T01-PR4) recorded by the replay guard before this row existed."""
	try:
		from huf.ai.runtime.idempotency import take_pending

		return take_pending(agent_run, tool_call_id)
	except Exception:
		return {}


def _trace_ids_for_new_run(parent_run_id=None) -> dict:
	"""Trace ids for a new Agent Run: current span, else the parent run's row, else a new root trace."""
	from huf.ai.observability import propagation

	return propagation.child_ids("Agent Run", parent_run_id)


def _tool_trace_fields(is_mcp_tool) -> dict:
	from huf.ai.observability import propagation

	return propagation.tool_call_fields("mcp_call" if is_mcp_tool else "tool_call")


def _pool_for_agent(agent_name):
	"""Runtime Pool for an agent (T01-PR3); None keeps today's queue routing."""
	if not agent_name:
		return None
	from huf.ai.runtime.pools import resolve_pool

	return resolve_pool(agent_name)


def _begin_run_attempt(run_id, pool) -> bool:
	"""Start a leased attempt (T01-PR4) when ``huf_run_leases`` is on; False keeps today's path."""
	from huf.ai.agent import integration

	try:
		from huf.ai.runtime import idempotency, leases

		if not leases.enabled():
			return False
		idempotency.reset_attempt(run_id)
		return leases.begin_attempt(run_id, pool) > 0
	except Exception as exc:  # leasing is additive: never block the run on it
		integration.frappe.logger("huf").warning(f"Run attempt/lease start failed for {run_id}: {exc!s}")
		return False


def _sweep_runtime_pools():
	"""Self-heal pool admission state (drop expired/finished runs) and wake waiters."""
	from huf.ai.agent import integration

	try:
		from huf.ai.runtime.admission import sweep
		from huf.ai.runtime.pools import wake_waiting

		for pool_name in integration.frappe.get_all("Runtime Pool", filters={"disabled": 0}, pluck="name"):
			sweep(pool_name)
			wake_waiting(pool_name)
	except Exception as exc:  # advisory: must never block run recovery
		integration.frappe.logger("huf").debug(f"Runtime pool sweep failed: {exc!s}")
