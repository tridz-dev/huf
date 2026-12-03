"""Whitelisted trace read API (T03-PR4): ``get_trace``, ``get_trace_by_id``, ``list_traces``.

Read only. Every row is permission-gated individually (see ``assemble.Gate``); rows the caller cannot
read collapse to ``{kind, redacted: true}``. Content columns (prompts, tool args, results) are never
selected, and span attrs are the already-redacted payload written by ``spans``.
"""

from __future__ import annotations

import frappe
from frappe import _

from huf.ai.observability import assemble
from huf.ai.observability.ids import is_valid_trace_id

RUN_DOCTYPES = (assemble.AGENT_RUN, assemble.FLOW_RUN)
MAX_LIST = 200


def _int(value, default: int, lo: int, hi: int) -> int:
	try:
		return max(lo, min(hi, int(value)))
	except (TypeError, ValueError):
		return default


def _require_login():
	if frappe.session.user == "Guest":
		frappe.throw(_("Login required"), frappe.PermissionError)


@frappe.whitelist()
def get_trace(run_name: str, run_doctype: str = "Agent Run", limit=None, offset=0) -> dict:
	"""Trace containing one run. Falls back to a bounded link walk for runs without ``trace_id``."""
	_require_login()
	if run_doctype not in RUN_DOCTYPES:
		frappe.throw(_("Unsupported run type"), frappe.ValidationError)
	row = frappe.db.get_value(run_doctype, run_name, ["name", "trace_id"], as_dict=True)
	if not row:
		frappe.throw(_("Run not found"), frappe.DoesNotExistError)
	gate = assemble.Gate()
	if not gate.can_read(run_doctype, {"name": run_name}):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	page = {
		"offset": _int(offset, 0, 0, assemble.MAX_NODES),
		"limit": None if limit is None else _int(limit, 100, 0, assemble.MAX_NODES),
	}
	focus = (run_doctype, run_name)
	if is_valid_trace_id(row.trace_id):
		items, legacy = assemble.fetch_by_trace_id(row.trace_id), False
	else:
		items, legacy = assemble.fetch_legacy(run_doctype, run_name), True
	return assemble.build_contract(
		items, legacy=legacy, trace_id=row.trace_id or None, gate=gate, focus=focus, **page
	)


@frappe.whitelist()
def get_trace_by_id(trace_id: str, limit=None, offset=0) -> dict:
	"""Trace by id. Raises PermissionError when rows exist but none is readable by the caller."""
	_require_login()
	if not is_valid_trace_id(trace_id):
		frappe.throw(_("Invalid trace id"), frappe.ValidationError)
	items = assemble.fetch_by_trace_id(trace_id)
	if not items:
		frappe.throw(_("Trace not found"), frappe.DoesNotExistError)
	gate = assemble.Gate()
	if not any(gate.can_read(dt, row) for dt, row in items):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	page = {
		"offset": _int(offset, 0, 0, assemble.MAX_NODES),
		"limit": None if limit is None else _int(limit, 100, 0, assemble.MAX_NODES),
	}
	return assemble.build_contract(items, legacy=False, trace_id=trace_id, gate=gate, **page)


@frappe.whitelist()
def list_traces(limit=20, start=0, status: str | None = None) -> dict:
	"""Root runs (no parent) that carry a trace id, newest first, with duration, status and cost."""
	_require_login()
	limit, start = _int(limit, 20, 1, MAX_LIST), _int(start, 0, 0, 100000)
	rows = []
	specs = (
		(
			assemble.AGENT_RUN,
			{"parent_run": ["is", "not set"], "flow_run": ["is", "not set"]},
			["name", "trace_id", "status", "agent", "start_time", "end_time", "cost", "total_tokens"],
			"start_time",
			"end_time",
		),
		(
			assemble.FLOW_RUN,
			{"parent_run": ["is", "not set"]},
			["name", "trace_id", "status", "flow_id", "started_at", "completed_at"],
			"started_at",
			"completed_at",
		),
	)
	for doctype, filters, fields, start_f, end_f in specs:
		filters = {**filters, "trace_id": ["is", "set"]}
		if status:
			filters["status"] = status
		for r in frappe.get_list(
			doctype,
			filters=filters,
			fields=fields,
			order_by=f"{start_f} desc",
			limit_start=0,
			limit=start + limit,
		):
			rows.append(
				{
					"trace_id": r.trace_id,
					"run_doctype": doctype,
					"run_name": r.name,
					"status": r.status,
					"name": r.get("agent") or r.get("flow_id"),
					"started_at": assemble._iso(r.get(start_f)),
					"duration_ms": assemble._ms_between(r.get(start_f), r.get(end_f)),
					"cost": r.get("cost") or 0,
					"total_tokens": r.get("total_tokens") or 0,
				}
			)
	rows.sort(key=lambda r: r["started_at"] or "", reverse=True)
	page = rows[start : start + limit + 1]
	traces = page[:limit]
	# Flow traces: roll up cost and tokens of the agent runs the caller can read (permission-filtered query).
	flow_ids = [t["trace_id"] for t in traces if t["run_doctype"] == assemble.FLOW_RUN]
	if flow_ids:
		totals: dict = {}
		for r in frappe.get_list(
			assemble.AGENT_RUN,
			filters={"trace_id": ["in", flow_ids]},
			fields=["trace_id", "cost", "total_tokens"],
			limit=assemble.MAX_NODES,
		):
			t = totals.setdefault(r.trace_id, [0, 0])
			t[0] += r.cost or 0
			t[1] += r.total_tokens or 0
		for t in traces:
			if t["trace_id"] in totals:
				t["cost"], t["total_tokens"] = totals[t["trace_id"]]
	return {"schema_version": assemble.SCHEMA_VERSION, "traces": traces, "has_more": len(page) > limit}
