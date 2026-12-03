"""The engine's two calls into the debugger. Everything here is a no-op for a real run."""

from __future__ import annotations

import frappe

from huf.ai.flow.debug import breakpoints, inspector

BREAKPOINT_REASON = "breakpoint"


def before_step(flow_run, node: dict, context_text: str, persist):
	"""Snapshot the context and stop at a breakpoint. Returns an ``Outcome`` when the run parked, else None.

	``persist`` saves the run context first (a parked run is later resumed from the stored context).
	"""
	if not inspector.is_debuggable(flow_run):
		return None
	from huf.ai.flow.runs import park

	node_id = node.get("id")
	waiting = park.is_reentry(flow_run, node)
	if waiting and waiting.get("reason") == BREAKPOINT_REASON:
		# resumed from the stop: run the step now, and let it see a run that never parked here
		flow_run.db_set("waiting", None)
		flow_run.waiting = None
		return None
	inspector.record_step(flow_run, node_id, context_text)
	if breakpoints.is_set(flow_run, node_id):
		persist()
		return park.park_run(flow_run, node, park.ParkRequest(reason=BREAKPOINT_REASON, resume_at=None))
	return None


def continue_run(flow_run_name: str) -> bool:
	from huf.ai.flow.runs import park

	return park.wake_run(flow_run_name, BREAKPOINT_REASON)


def rewind(flow_run_name: str, node_id: str) -> None:
	"""Restart a finished or waiting test run at ``node_id`` with the variables it had before that step."""
	from huf.ai.flow import engine

	raw = inspector.raw_context(flow_run_name, node_id)
	if raw is None:
		frappe.throw(frappe._("This step cannot be replayed. Its snapshot expired or was too large to keep."))
	if not engine._acquire_run_lock(flow_run_name):
		frappe.throw(frappe._("This run is being updated right now. Refresh to see where it stands."))
	try:
		flow_run = frappe.get_doc("Agent Flow Run", flow_run_name)
		moved = engine._transition_run(
			flow_run,
			{
				"status": "Running",
				"current_node_id": node_id,
				"context_json": raw,
				"waiting": None,
				"resume_at": None,
				"last_error": "",
				"completed_at": None,
			},
			from_statuses=("Success", "Failed", *engine.WAITING_STATUSES),
		)
		if not moved:
			frappe.throw(frappe._("A run that is still going cannot be rewound."))
		frappe.db.commit()  # nosemgrep  the claim must be durable before the lock goes
	finally:
		engine._release_run_lock(flow_run_name)
	frappe.enqueue("huf.ai.flow.engine.run_flow", queue="short", flow_run_name=flow_run_name)
