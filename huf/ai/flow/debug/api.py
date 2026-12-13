"""Whitelisted endpoints of the test-run debugger. Re-exported from ``huf.ai.flow.api``.

Every endpoint needs: the feature on, a test run, flow read access, ``guard_huf_flow(flow, "test")``. Reading a
snapshot, continuing and rewinding also need the run to belong to the caller.
"""

from __future__ import annotations

import frappe
from frappe import _

from huf.ai.flow.debug import breakpoints, enabled, inspector, overrides, runtime


def _owned_test_run(flow_run_id: str) -> dict:
	from huf.ai.flow.app_scope.api_guards import guard_huf_flow
	from huf.ai.flow.runs.access import require_flow_read
	from huf.ai.flow.testrun import STORED_TEST

	if not enabled():
		frappe.throw(_("The debugger is turned off."), frappe.PermissionError)
	if not flow_run_id or not frappe.db.exists("Agent Flow Run", flow_run_id):
		frappe.throw(_("Run not found"), frappe.DoesNotExistError)
	run = frappe.db.get_value("Agent Flow Run", flow_run_id, ["flow_id", "run_mode", "owner", "status"], as_dict=True)
	require_flow_read(run.flow_id)
	guard_huf_flow(run.flow_id, "test")
	if run.run_mode != STORED_TEST:
		frappe.throw(_("Only test runs can be debugged."), frappe.PermissionError)
	if run.owner != frappe.session.user:
		frappe.throw(_("You can only debug your own test runs."), frappe.PermissionError)
	return run


def _flow_guard(flow_id: str) -> None:
	from huf.ai.flow.app_scope.api_guards import guard_huf_flow
	from huf.ai.flow.runs.access import require_flow_read

	if not enabled():
		frappe.throw(_("The debugger is turned off."), frappe.PermissionError)
	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		frappe.throw(_("Flow not found"), frappe.DoesNotExistError)
	require_flow_read(flow_id)
	guard_huf_flow(flow_id, "test")


@frappe.whitelist()
def get_debug_steps(flow_run_id: str) -> list:
	"""The steps of a test run that have a snapshot (no variable values)."""
	_owned_test_run(flow_run_id)
	return inspector.list_steps(flow_run_id)


@frappe.whitelist()
def get_debug_snapshot(flow_run_id: str, node_id: str, seq: int | None = None) -> dict:
	"""The redacted variables a test run had before ``node_id`` ran."""
	_owned_test_run(flow_run_id)
	return inspector.view(flow_run_id, node_id, seq)


@frappe.whitelist()
def get_breakpoints(flow_id: str) -> list:
	_flow_guard(flow_id)
	return breakpoints.get(flow_id)


@frappe.whitelist(methods=["POST"])
def set_breakpoint(flow_id: str, node_id: str, enable: int | str = 1) -> list:
	"""Mark or unmark a step for the caller's own test runs."""
	_flow_guard(flow_id)
	return breakpoints.set_one(flow_id, node_id, str(enable).lower() not in ("0", "false", ""))


def _stopped_at_breakpoint(flow_run_id: str) -> bool:
	import json

	try:
		waiting = json.loads(frappe.db.get_value("Agent Flow Run", flow_run_id, "waiting") or "{}")
	except (TypeError, ValueError):
		return False
	return isinstance(waiting, dict) and waiting.get("reason") == runtime.BREAKPOINT_REASON


@frappe.whitelist(methods=["POST"])
def continue_from_breakpoint(flow_run_id: str) -> dict:
	run = _owned_test_run(flow_run_id)
	if run.status != "Waiting Timer" or not _stopped_at_breakpoint(flow_run_id):
		frappe.throw(_("This run is not stopped at a breakpoint."))
	return {"continued": bool(runtime.continue_run(flow_run_id))}


@frappe.whitelist(methods=["POST"])
def rewind_run(flow_run_id: str, node_id: str) -> dict:
	"""Replay a test run from ``node_id`` with the variables it had there. Test runs never send or change anything."""
	_owned_test_run(flow_run_id)
	runtime.rewind(flow_run_id, node_id)
	return {"rewound_to": node_id}


@frappe.whitelist(methods=["POST"])
def fork_run_with_overrides(flow_run_id: str, node_id: str, overrides_json: str | dict | None = None, seq: int | None = None) -> dict:
	"""Start a new test run at ``node_id`` of a finished test run with edited variables or pinned (mock) step outputs.

	The source run is never changed, and a run that is still going cannot be forked.
	"""
	_owned_test_run(flow_run_id)
	return overrides.fork(flow_run_id, node_id, overrides_json, seq)
