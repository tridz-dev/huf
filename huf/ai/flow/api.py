"""
Whitelisted API endpoints for Huf Flow Engine.

Provides REST-style APIs for:
- Flow Definition management (get, save)
- Flow Run lifecycle (run, get, list, resume, approve, reject)
- Webhook trigger endpoint
- Agent tools (run_flow, get_flow_run, resume_flow_run, approve/reject)
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, now_datetime

from huf.ai.api_support import require_permission
from huf.ai.flow.app_scope.links import flow_link
from huf.ai.flow.runs.access import (
	can_access_run,
	can_list_runs,
	get_user_permitted_runs,
	require_flow_read,
	require_run_access,
	run_reader,
)
from huf.ai.flow.runs.shape import (
	_STEP_TYPE_TITLES,
	data_of_viewer,
	extras_for_detail,
	waiting_for_view,
	waiting_of_viewer,
)
from huf.ai.flow.support.approval_card import api_card, build_card
from huf.ai.flow.support.approvals.decision_rights import approval_decision_rights
from huf.ai.flow.support.node_schemas import _node_config_schema, build_node_schemas  # noqa: F401  (re-exported)
from huf.ai.flow.support.pii import log_flow_error, mask_for_view
from huf.ai.flow.support.redact import definition_for_user
from huf.ai.flow.testrun import normalize_mode, stored_mode

# ---------------------------------------------------------------------------
# Time helpers
#
# Frappe stores and returns datetimes as naive strings in the *site* time zone
# (System Settings -> Time Zone). Browsers cannot know that zone, so everything
# this module sends to the UI is converted to a time-zone-aware UTC ISO string.
# ---------------------------------------------------------------------------

# A Queued/Running Flow Run that has not changed for this long is offered
# "Mark as failed" to System Managers (the worker that owned it is gone).
STALE_RUN_MINUTES = 15
STALE_STATUSES = ("Queued", "Running")


def _utc_iso(value) -> str | None:
	"""Naive site-time-zone datetime (or its string) -> ``2026-10-28T01:45:00Z``. None stays None."""
	if not value:
		return None
	from datetime import timezone

	from frappe.utils import get_datetime, get_system_timezone

	try:
		import zoneinfo

		dt = get_datetime(value)
		if dt.tzinfo is None:
			dt = dt.replace(tzinfo=zoneinfo.ZoneInfo(get_system_timezone()))
		return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
	except Exception:
		return str(value)


def _expire_overdue_approvals(flow_run_id: str | None = None) -> None:
	"""Lazy approval expiry: an approval whose deadline has passed is routed on its timeout edge
	before it is read, so the answer never depends on the scheduler tick alone.

	One run (``flow_run_id``) or every overdue run. The continuation is queued to a worker. A
	failure here must never break the read.
	"""
	try:
		from huf.ai.flow import engine, triggers

		if flow_run_id:
			waiting = frappe.db.get_value("Agent Flow Run", {"name": flow_run_id, "status": "Waiting Approval"}, "waiting")
			if not waiting:
				return
			try:
				data = json.loads(waiting)
			except (TypeError, ValueError):
				return
			if isinstance(data, dict) and engine.approval_expired(data, now_datetime()):
				engine.expire_approval(flow_run_id, enqueue=True)
		else:
			triggers.expire_due_approvals(enqueue=True)
	except Exception:
		log_flow_error(frappe.get_traceback(), "Flow lazy approval expiry")


def _is_stale(status: str | None, modified) -> bool:
	"""True for a Queued/Running run whose last change is older than STALE_RUN_MINUTES."""
	if status not in STALE_STATUSES or not modified:
		return False
	from frappe.utils import get_datetime

	return get_datetime(modified) < add_to_date(now_datetime(), minutes=-STALE_RUN_MINUTES)


def _can_mark_failed() -> bool:
	return "System Manager" in frappe.get_roles(frappe.session.user)



def _node_labels(flow_id: str | None) -> dict:
	"""``{node_id: step title}`` from the flow's saved definition (UI titles live in ``_label``)."""
	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		return {}
	raw = frappe.db.get_value("Flow Definition", flow_id, "definition_json")
	try:
		defn = json.loads(raw) if isinstance(raw, str) else (raw or {})
	except (json.JSONDecodeError, TypeError):
		return {}
	nodes = defn.get("nodes") if isinstance(defn, dict) else None
	if isinstance(nodes, dict):
		nodes = [{"id": k, **(v or {})} for k, v in nodes.items()]
	return {
		n["id"]: (n.get("_label") or _STEP_TYPE_TITLES.get(n.get("type")) or n["id"])
		for n in (nodes or [])
		if isinstance(n, dict) and n.get("id")
	}


def _trigger_event(doc, payload: dict) -> str | None:
	"""Document event (``after_insert``, ``on_submit``...) that started a Doc Event run, read from the flow's data trigger.

	The event is not part of the document payload, so it comes from the data trigger of the flow's definition that
	matches the document type (the definition the run was pinned to when there is one).
	"""
	if doc.trigger_type != "Doc Event":
		return None
	raw = doc.pinned_definition or frappe.db.get_value("Flow Definition", doc.flow_id, "definition_json")
	try:
		defn = json.loads(raw) if isinstance(raw, str) else (raw or {})
	except (json.JSONDecodeError, TypeError):
		return None
	if isinstance(defn, dict) and isinstance(defn.get("graph"), dict):
		defn = defn["graph"]  # a pinned definition wraps the graph with its fingerprint
	nodes = defn.get("nodes") if isinstance(defn, dict) else None
	if isinstance(nodes, dict):
		nodes = [{"id": k, **(v or {})} for k, v in nodes.items()]
	triggers = [
		n.get("config") or {}
		for n in (nodes or [])
		if isinstance(n, dict) and n.get("type") == "trigger.doc-event"
	]
	doctype = payload.get("doctype") if isinstance(payload, dict) else None
	for cfg in triggers:
		if cfg.get("doctype") == doctype and cfg.get("event"):
			return cfg["event"]
	return next((c["event"] for c in triggers if c.get("event")), None)


def _flow_names(flow_ids) -> dict:
	flow_ids = list({f for f in flow_ids if f})
	if not flow_ids:
		return {}
	return {
		r.flow_id: r.flow_name
		for r in frappe.get_all(
			"Flow Definition", filters={"flow_id": ["in", flow_ids]}, fields=["flow_id", "flow_name"]
		)
	}


@frappe.whitelist()
def get_site_timezone() -> str:
	"""IANA name of the site time zone (System Settings), for rendering naive Frappe datetimes."""
	from huf.ai.flow.app_scope.api_guards import guard_app_meta
	guard_app_meta()
	from frappe.utils import get_system_timezone

	require_permission(frappe.session.user != "Guest", "Login required")
	return get_system_timezone()


# ---------------------------------------------------------------------------
# Flow Definition APIs
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_flow_definition(flow_id: str) -> dict:
	"""A flow: definition_json, version, status. Whoever cannot write the flow gets its webhook secret hidden (``secret: null``, ``secret_hidden: true``)."""
	from huf.ai.flow.app_scope.api_guards import guard_flow
	guard_flow(flow_id, "view")
	if not frappe.has_permission("Flow Definition", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	doc = frappe.get_doc("Flow Definition", flow_id)
	doc.check_permission("read")
	return {
		"flow_id": doc.flow_id,
		"flow_name": doc.flow_name,
		"description": doc.description or "",
		"category": doc.category or "",
		"definition_json": definition_for_user(doc),
		"version": doc.version,
		"schema_version": doc.schema_version,
		"status": doc.status,
	}


@frappe.whitelist(methods=["POST"])
def save_flow_definition(flow_id: str, definition_json: str | dict) -> dict:
	"""
	Save/update a flow definition. A draft may be unfinished; a live flow must be finished. Bumps version.

	Returns: dict with the version number and how many things are left to finish.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_flow, is_app_flow
	guard_flow(flow_id, "edit")
	from huf.ai.flow.app_scope.access import is_privileged
	from huf.ai.flow.app_scope.drafts import save_app_draft

	if not frappe.has_permission("Flow Definition", "write"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	# Normalize to string
	if isinstance(definition_json, dict):
		definition_json = json.dumps(definition_json)

	if frappe.db.exists("Flow Definition", flow_id):
		doc = frappe.get_doc("Flow Definition", flow_id)
		if is_app_flow(flow_id) and not is_privileged():
			# definition_json is permlevel 1: a plain save would silently keep the stored graph
			save_app_draft(doc, definition_json)
		else:
			doc.definition_json = definition_json
			doc.save()
	else:
		defn = json.loads(definition_json)
		doc = frappe.get_doc(
			{
				"doctype": "Flow Definition",
				"flow_id": flow_id,
				"flow_name": defn.get("metadata", {}).get("name", flow_id),
				"definition_json": definition_json,
				"status": "Draft",
			}
		)
		doc.insert()

	from huf.ai.flow.support.router_text import text_ref_warnings_for
	from huf.ai.graph.validation.flow_validation import unfinished_count

	warnings = text_ref_warnings_for(definition_json)
	unfinished = unfinished_count(definition_json)
	return {"flow_id": doc.flow_id, "version": doc.version, "warnings": warnings, "unfinished": unfinished}


@frappe.whitelist()
def get_trigger_doctypes() -> list[dict]:
	"""Document types the current user may pick for a "When a document changes" trigger: ones they can read.

	Returns ``[{name, label, group, module}]`` (``group``: common / yours / apps) ordered for a picker. Child tables, single
	doctypes, Huf's own bookkeeping and the system's plumbing (permissions, tokens, logs) are left out. Read from the
	permission tables, so flow editors who are not System Managers get a list too.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_app_meta
	guard_app_meta()
	require_permission(frappe.has_permission("Flow Definition", "read"), "Not permitted")

	from frappe.permissions import get_doctypes_with_read

	from huf.ai.flow.support.doctype_catalog import build_catalog
	from huf.ai.flow.triggers import HUF_MODULE, RECURSION_SKIP_DOCTYPES

	readable = [d for d in get_doctypes_with_read() if d not in RECURSION_SKIP_DOCTYPES]
	if not readable:
		return []
	rows = frappe.get_all(
		"DocType",
		filters={"name": ("in", readable), "istable": 0, "issingle": 0, "module": ("!=", HUF_MODULE)},
		fields=["name", "module", "custom"],
		limit_page_length=0,
		ignore_permissions=True,
	)
	return build_catalog(rows)


@frappe.whitelist()
def get_trigger_doctype_info(doctype: str) -> dict:
	"""What a Data trigger needs to know about a document type: whether it can be submitted (and so cancelled)."""
	from huf.ai.flow.app_scope.api_guards import guard_app_meta
	guard_app_meta()
	if not doctype or not frappe.db.exists("DocType", doctype):
		frappe.throw(_("Document type {0} was not found").format(doctype), frappe.DoesNotExistError)
	if not frappe.has_permission(doctype, "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return {"doctype": doctype, "is_submittable": bool(frappe.get_meta(doctype).is_submittable)}


def _set_flow_status(flow_id: str, status: str) -> dict:
	"""Switch a Flow Definition between Draft and Active; the write permission is checked on the document."""
	if not frappe.db.exists("Flow Definition", flow_id):
		frappe.throw(_("Flow {0} was not found").format(flow_id), frappe.DoesNotExistError)
	doc = frappe.get_doc("Flow Definition", flow_id)
	if not frappe.has_permission("Flow Definition", "write", doc=doc):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if doc.status != status:
		doc.status = status
		doc.save()
	# Publishing / unpublishing changes which flows document events may start; do not wait for the cache to expire.
	from huf.ai.flow.triggers import clear_trigger_cache

	clear_trigger_cache()
	return {"flow_id": doc.flow_id, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def publish_flow(flow_id: str, note: str | None = None) -> dict:
	"""Publish a flow (status Active): its triggers start firing. Refused with a readable message if the flow is not runnable.

	Every publish adds an immutable Flow Version (optional ``note``) unless the content equals the newest version.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_huf_flow
	guard_huf_flow(flow_id)
	result = _set_flow_status(flow_id, "Active")
	from huf.ai.flow.versions.service import record_publication

	version = record_publication(flow_id, note)
	return {**result, "version_number": version["version_number"], "version_deduped": version["deduped"]}


@frappe.whitelist(methods=["POST"])
def unpublish_flow(flow_id: str) -> dict:
	"""Take a published flow back to Draft: webhook calls are refused and schedule / document-event triggers stop firing.

	Runs already in progress finish; nothing is deleted. Publish again to restore the triggers.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_huf_flow
	guard_huf_flow(flow_id)
	return _set_flow_status(flow_id, "Draft")


# ---------------------------------------------------------------------------
# Flow Run APIs
# ---------------------------------------------------------------------------


@frappe.whitelist()
def run_flow(
	flow_id: str,
	payload: str | dict | None = None,
	mode: str = "real",
) -> dict:
	"""
	Start a new flow run.

	Args:
	    flow_id: Flow ID to run
	    payload: Initial input (JSON string or dict)
	    mode: ``"real"`` (default) or ``"test"``: a test run reads for real but sends and changes nothing

	Returns:
	    dict with flow_run_id, status, current_node_id
	"""
	from huf.ai.flow.app_scope.api_guards import force_dry_run, guard_flow, is_app_flow

	guard_flow(flow_id, "test")
	# An app-owned flow is tested from its app: the app's test role is the grant, and the run is always a dry run.
	app_test = is_app_flow(flow_id)
	if not app_test:
		if not frappe.has_permission("Agent Flow Run", "create"):
			frappe.throw(_("Not permitted"), frappe.PermissionError)
		require_flow_read(flow_id)  # starting a flow needs read on THAT flow

	# Parse payload
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except (json.JSONDecodeError, TypeError):
			payload = {}
	payload = payload or {}
	try:
		mode = normalize_mode(force_dry_run(flow_id, mode))
	except ValueError as exc:
		frappe.throw(_(str(exc)))

	from huf.ai.flow.engine import create_flow_run
	from huf.ai.flow.engine import run_flow as engine_run_flow

	flow_run = create_flow_run(
		flow_id=flow_id,
		payload=payload,
		trigger_type="Manual",
		mode=mode,
		ignore_permissions=app_test,
	)

	# Run synchronously for now; can be enqueued for background execution later
	engine_run_flow(flow_run.name)

	# Reload to get final state
	flow_run.reload()
	return {
		"flow_run_id": flow_run.name,
		"status": flow_run.status,
		"current_node_id": flow_run.current_node_id,
	}


@frappe.whitelist()
def get_flow_run(flow_run_id: str) -> dict:
	"""
	Get flow run status and details.

	Args:
	    flow_run_id: Flow Run name

	Returns:
	    dict with status, current_node_id, context_json, waiting state
	"""
	from huf.ai.flow.app_scope.api_guards import guard_run
	guard_run(flow_run_id, "view")
	require_run_access(flow_run_id, "read")

	_expire_overdue_approvals(flow_run_id)
	doc = frappe.get_doc("Agent Flow Run", flow_run_id)
	ctx = {}
	try:
		ctx = json.loads(doc.context_json) if doc.context_json else {}
	except (json.JSONDecodeError, TypeError):
		pass

	waiting = {}
	try:
		waiting = json.loads(doc.waiting) if doc.waiting else {}
	except (json.JSONDecodeError, TypeError):
		pass

	stale = _is_stale(doc.status, doc.modified)
	can_decide, cannot_decide_reason = approval_decision_rights(doc.status, waiting, doc.flow_definition or doc.flow_id)
	seen = waiting_of_viewer(doc.status, waiting, doc.flow_definition or doc.flow_id)
	return {
		"flow_run_id": doc.name,
		"flow_id": doc.flow_id,
		"flow_name": _flow_names([doc.flow_id]).get(doc.flow_id) or doc.flow_id,
		"flow_version": doc.flow_version,
		"mode": doc.mode,
		"run_mode": doc.run_mode,
		"status": doc.status,
		"trigger_type": doc.trigger_type,
		"current_node_id": doc.current_node_id,
		"hop_count": doc.hop_count,
		"context_json": data_of_viewer(doc.status, waiting, doc.flow_definition or doc.flow_id, mask_for_view(ctx)),
		"waiting": waiting_for_view(seen),
		"node_labels": _node_labels(doc.flow_id),
		"trigger_event": _trigger_event(doc, ctx),
		"last_error": doc.last_error,
		"last_agent_run": doc.last_agent_run,
		"started_at": _utc_iso(doc.started_at),
		"completed_at": _utc_iso(doc.completed_at),
		"stale": stale,
		"can_mark_failed": stale and _can_mark_failed(),
		"stale_after_minutes": STALE_RUN_MINUTES,
		"can_decide": can_decide,
		"cannot_decide_reason": cannot_decide_reason,
		"approval_card": api_card(_flow_names([doc.flow_id]).get(doc.flow_id), seen, doc.flow_id) if doc.status == "Waiting Approval" else None,
		**extras_for_detail(doc, ctx),
	}


def _stop_unsent_messages(doc) -> None:
	"""Record that a person failed this run and withdraw its unsent messages. The caller commits."""
	from huf.ai.channels.outbound import outbox
	from huf.ai.flow.runs.park import _waiting

	waiting = {**_waiting(doc), outbox.FAILED_BY_PERSON: True}
	frappe.db.set_value("Agent Flow Run", doc.name, "waiting", json.dumps(waiting, default=str))
	outbox.withdraw([doc.name], outbox.RUN_FAILED)


@frappe.whitelist(methods=["POST"])
def mark_flow_run_failed(flow_run_id: str) -> dict:
	"""Fail a Flow Run that is stuck in Queued/Running (System Manager only).

	Only a run that has not changed for ``STALE_RUN_MINUTES`` can be failed this way; a run that is
	really progressing, or already finished, is left alone with a clear message.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_run
	guard_run(flow_run_id, "edit")
	if not _can_mark_failed():
		frappe.throw(_("Only a System Manager can mark a run as failed."), frappe.PermissionError)
	if not frappe.db.exists("Agent Flow Run", flow_run_id):
		frappe.throw(_("Flow Run '{0}' not found").format(flow_run_id), frappe.DoesNotExistError)
	require_run_access(flow_run_id, "write", "write")  # on this run and its flow, not just the role

	from huf.ai.flow import engine

	# Same lock a live worker holds while it advances the run: if it is held, the run is not stuck.
	if not engine._acquire_run_lock(flow_run_id):
		frappe.throw(_("This run is being worked on right now, so it cannot be marked as failed."))
	try:
		doc = frappe.get_doc("Agent Flow Run", flow_run_id)
		if doc.status not in STALE_STATUSES:
			frappe.throw(
				_("This run is {0}, so it cannot be marked as failed. Only runs stuck in Queued or Running can.").format(
					doc.status
				)
			)
		if not _is_stale(doc.status, doc.modified):
			frappe.throw(
				_("This run changed less than {0} minutes ago and may still be working. Try again later.").format(
					STALE_RUN_MINUTES
				)
			)

		# Conditional on the run not being finished: a worker that completed it meanwhile wins.
		failed = engine._fail_flow_run(
			doc, _("Marked as failed by {0}: the run was stuck in {1}.").format(frappe.session.user, doc.status)
		)
		if not failed:
			frappe.throw(_("This run has already finished, so it was left as it is."))
		_stop_unsent_messages(doc)
		frappe.db.commit()  # nosemgrep -- the change must be durable before the lock is released
	finally:
		engine._release_run_lock(flow_run_id)
	doc.reload()
	return {"flow_run_id": doc.name, "status": doc.status}


_FLOW_RUN_LIST_FIELDS = [
	"name",
	"flow_id",
	"flow_version",
	"mode",
	"status",
	"current_node_id",
	"hop_count",
	"trigger_type",
	"started_at",
	"completed_at",
	"modified",
	"run_mode",
	"outcome_label",
	"outcome_tone",
	"owner",
	"creation",
	"context_json", "waiting",
]


def _shape_run_rows(rows: list) -> list:
	from huf.ai.flow.runs.shape import shape_list_rows

	return shape_list_rows(rows, _flow_names(r.flow_id for r in rows), _can_mark_failed())


@frappe.whitelist()
def list_flow_runs(flow_id: str | None = None, status: str | None = None, limit: int = 20, run_mode: str | None = None) -> list:
	"""
	List flow runs with optional filters.

	Args:
	    flow_id: Filter by flow_id
	    status: Filter by status
	    limit: Max results (default 20)
	    run_mode: ``"real"`` or ``"test"`` to list only those runs (default: both)

	Returns:
	    list of flow run summaries (times are UTC ISO strings)
	"""
	from huf.ai.flow.app_scope.api_guards import guard_flow_or_huf
	guard_flow_or_huf(flow_id, "view")
	if not can_list_runs():
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	_expire_overdue_approvals()
	filters = {}
	if flow_id:
		filters["flow_id"] = flow_id
	if status:
		filters["status"] = status
	if run_mode:
		filters["run_mode"] = stored_mode(run_mode)

	require_flow_read(flow_id)
	# get_list, not get_all: runs of flows hidden from the caller by User Permissions stay out of the answer.
	runs = run_reader(flow_id)(
		"Agent Flow Run",
		filters=filters,
		fields=_FLOW_RUN_LIST_FIELDS,
		order_by="modified desc",
		limit_page_length=limit,
	)

	return _shape_run_rows(runs)


@frappe.whitelist()
def list_flow_runs_page(
	status: str | None = None,
	flow_id: str | None = None,
	search: str | None = None,
	from_date: str | None = None,
	start: int = 0,
	limit: int = 20,
) -> dict:
	"""Paged Flow Run list across all flows for the Executions page.

	``from_date`` is a UTC ISO string (what a browser sends); it is converted to the site time zone
	before comparing with the stored naive ``started_at``. ``search`` matches flow name or run id.
	Returns ``{"items": [...], "total": n}``.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_flow_or_huf
	guard_flow_or_huf(flow_id, "view")
	if not can_list_runs():
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	_expire_overdue_approvals()
	start, limit = max(int(start or 0), 0), min(max(int(limit or 20), 1), 200)
	filters: list = []
	if status and status != "all":
		filters.append(["status", "=", status])
	if flow_id:
		filters.append(["flow_id", "=", flow_id])
	if from_date:
		from frappe.utils import convert_utc_to_system_timezone, get_datetime

		dt = get_datetime(from_date)
		if dt.tzinfo is not None:
			dt = convert_utc_to_system_timezone(dt).replace(tzinfo=None)
		filters.append(["started_at", ">=", dt])

	or_filters = None
	if search and search.strip():
		term = f"%{search.strip()}%"
		matching = [
			r.flow_id
			for r in frappe.get_all(
				"Flow Definition", filters={"flow_name": ["like", term]}, fields=["flow_id"], limit_page_length=500
			)
		]
		or_filters = [["name", "like", term]]
		if matching:
			or_filters.append(["flow_id", "in", matching])

	require_flow_read(flow_id)
	reader = run_reader(flow_id)
	total = len(reader("Agent Flow Run", filters=filters, or_filters=or_filters, pluck="name", limit_page_length=0))
	rows = reader(
		"Agent Flow Run",
		filters=filters,
		or_filters=or_filters,
		fields=_FLOW_RUN_LIST_FIELDS,
		order_by="started_at desc, creation desc",
		limit_start=start,
		limit_page_length=limit,
	)
	return {"items": _shape_run_rows(rows), "total": total}


@frappe.whitelist()
def get_flow_step_labels(items: str | list) -> list:
	"""Readable "Flow: <name> > <step title>" labels for Agent Runs made by flow steps.

	``items`` is a list of ``{"flow_run": ..., "flow_node_id": ...}``; the result is aligned with it
	(``None`` where the run or flow is unknown).
	"""
	from huf.ai.flow.app_scope.api_guards import guard_app_meta
	guard_app_meta()
	if not can_list_runs():
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if isinstance(items, str):
		items = json.loads(items or "[]")

	run_flow_ids = {}
	for run_name in {i.get("flow_run") for i in items if i.get("flow_run")}:
		if not can_access_run(run_name, "read"):
			continue  # a run the caller may not open gets no label (None), same as an unknown run
		run_flow_ids[run_name] = frappe.db.get_value("Agent Flow Run", run_name, "flow_id")
	names = _flow_names(run_flow_ids.values())
	labels = {fid: _node_labels(fid) for fid in set(run_flow_ids.values()) if fid}

	out = []
	for i in items:
		fid = run_flow_ids.get(i.get("flow_run"))
		if not fid:
			out.append(None)
			continue
		node_id = i.get("flow_node_id")
		step = labels.get(fid, {}).get(node_id) or node_id
		flow = names.get(fid) or fid
		out.append(f"Flow: {flow} > {step}" if step else f"Flow: {flow}")
	return out


# ---------------------------------------------------------------------------
# Resume / Approval APIs
# ---------------------------------------------------------------------------


@frappe.whitelist()
def resume_flow_run(flow_run_id: str, input: str | dict | None = None) -> dict:
	"""
	Resume a flow run that is waiting for user input.

	Args:
	    flow_run_id: Flow Run name
	    input: Optional input to merge into context

	Returns:
	    dict with status and current_node_id
	"""
	from huf.ai.flow.app_scope.api_guards import guard_run
	guard_run(flow_run_id, "approve")
	require_run_access(flow_run_id, "write")

	# Parse input
	if isinstance(input, str):
		try:
			input = json.loads(input)
		except (json.JSONDecodeError, TypeError):
			input = {}

	from huf.ai.flow.engine import resume_flow_run as engine_resume

	engine_resume(flow_run_id, user_input=input)

	doc = frappe.get_doc("Agent Flow Run", flow_run_id)
	return {
		"flow_run_id": doc.name,
		"status": doc.status,
		"current_node_id": doc.current_node_id,
	}


def _decide_flow_run(flow_run_id: str, decision: str, comment: str | None) -> dict:
	"""Shared approve/reject path.

	Authorisation is the engine's approver check (declared role / users; System Manager when none
	is declared) -- Flow Run read/write permission is deliberately not what gates a decision.
	The check runs here first so the caller gets a precise error, and again inside the engine
	before anything is mutated.
	"""
	require_permission(frappe.session.user != "Guest", "Login required")
	if not frappe.db.exists("Agent Flow Run", flow_run_id):
		frappe.throw(_("This run could not be found. It may have been deleted."), frappe.DoesNotExistError)

	from huf.ai.flow import engine

	flow_run = frappe.get_doc("Agent Flow Run", flow_run_id)
	if flow_run.status != "Waiting Approval":
		frappe.throw(_("This run is not waiting for approval any more."))
	engine.verify_approval_permission(flow_run)

	engine.approve_flow_run(flow_run_id, decision=decision, comment=comment)

	doc = frappe.get_doc("Agent Flow Run", flow_run_id)
	if not engine.run_moved_on(doc, flow_run):  # never confirm a decision that changed nothing
		frappe.throw(_(engine.DECISION_NOT_SAVED))
	return {
		"flow_run_id": doc.name,
		"status": doc.status,
		"current_node_id": doc.current_node_id,
	}


@frappe.whitelist(methods=["POST"])
def approve_flow_run(flow_run_id: str, comment: str | None = None) -> dict:
	"""Approve a flow run waiting for approval (caller must be a permitted approver)."""
	from huf.ai.flow.app_scope.api_guards import guard_run
	guard_run(flow_run_id, "approve")
	return _decide_flow_run(flow_run_id, "approved", comment)


@frappe.whitelist(methods=["POST"])
def reject_flow_run(flow_run_id: str, comment: str | None = None) -> dict:
	"""Reject a flow run waiting for approval (caller must be a permitted approver)."""
	from huf.ai.flow.app_scope.api_guards import guard_run
	guard_run(flow_run_id, "approve")
	return _decide_flow_run(flow_run_id, "rejected", comment)


# ---------------------------------------------------------------------------
# Webhook trigger endpoint
# ---------------------------------------------------------------------------


WEBHOOK_SECRET_HEADER = "X-Huf-Secret"
WEBHOOK_FLOW_HEADER = "X-Huf-Flow-Id"


def _request_headers() -> dict:
	request = getattr(frappe, "request", None)
	if not request:
		return {}
	return getattr(request, "headers", {}) or {}


def _request_method() -> str | None:
	"""HTTP method of the current request, or None when not inside an HTTP request."""
	request = getattr(frappe, "request", None)
	method = getattr(request, "method", None) if request else None
	return method.upper() if isinstance(method, str) else None


def _presented_secret() -> str | None:
	"""The webhook secret the caller sent: the ``X-Huf-Secret`` header only.

	A secret in the URL ends up in access logs, browser history and proxies, so ``?secret=`` is not
	accepted at all.
	"""
	return _request_headers().get(WEBHOOK_SECRET_HEADER) or None


def _parse_webhook_payload() -> dict:
	payload = {}
	if not getattr(frappe, "request", None):
		return payload

	try:
		raw = frappe.request.get_data(as_text=True)
		if raw:
			payload = frappe.parse_json(raw)
	except (json.JSONDecodeError, TypeError):
		log_flow_error(frappe.get_traceback(), "Flow Webhook Payload Parse Error")
		payload = {}

	if not payload:
		if frappe.request.form:
			payload = dict(frappe.request.form)
		else:
			exclude = {"cmd", "flow_id", "secret"}
			payload = {k: v for k, v in frappe.local.form_dict.items() if k not in exclude}

	return payload if isinstance(payload, dict) else {"payload": payload}


def _extract_flow_id(explicit_flow_id: str | None = None) -> str | None:
	if explicit_flow_id:
		return explicit_flow_id
	request = getattr(frappe, "request", None)
	if request and getattr(request, "args", None) and request.args.get("flow_id"):
		return request.args.get("flow_id")
	return _request_headers().get(WEBHOOK_FLOW_HEADER) or None


class WebhookDenied(frappe.AuthenticationError):
	"""Rejected webhook call. Frappe answers with the exception's own ``http_status_code`` (401 for a
	plain AuthenticationError, which also advertises an OAuth challenge), so pin it to 403."""

	http_status_code = 403


class WebhookMethodNotAllowed(frappe.PermissionError):
	"""Wrong HTTP method for the webhook trigger: answer 405, not the 403 a PermissionError implies."""

	http_status_code = 405


def _webhook_denied():
	"""Single generic rejection so a caller cannot tell unknown, inactive and wrong-secret flows apart."""
	frappe.throw(_("Webhook request not permitted"), WebhookDenied)


def _verify_webhook_secret(definition_json, secret: str | None):
	"""Verify the presented secret against the flow's ``trigger.webhook`` node(s), then its HTTP method.

	The secret compare is constant time (``hmac.compare_digest`` in ``match_webhook_trigger``) and
	fails closed. Returns ``(node, reason)``; ``node`` is None on rejection.
	"""
	from huf.ai.flow.triggers import match_webhook_trigger, parse_definition

	return match_webhook_trigger(parse_definition(definition_json), secret, _request_method())


def _run_flow_webhook(flow_id: str | None, secret: str | None, payload: dict | None = None) -> dict:
	from huf.ai.flow.triggers import start_flow_run

	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		_webhook_denied()
	status, owner, definition_json = frappe.db.get_value(
		"Flow Definition", flow_id, ["status", "owner", "definition_json"]
	)
	# Disabled / unpublished flows never accept webhooks.
	if status != "Active":
		_webhook_denied()

	node, reason = _verify_webhook_secret(definition_json, secret)
	if node is None:
		if reason == "bad_method":
			frappe.throw(_("Webhook method not allowed"), WebhookMethodNotAllowed)
		_webhook_denied()

	# Execute as the flow owner, never Guest. The secret check above authorises the trigger;
	# resolve_run_identity_and_authorize only resolves who the run executes as.
	from huf.ai.agent.access import TRIGGER_FLOW_WEBHOOK, resolve_run_identity_and_authorize

	identity = resolve_run_identity_and_authorize(None, TRIGGER_FLOW_WEBHOOK, {"owner": owner})

	if payload is None:
		payload = _parse_webhook_payload()

	flow_run = start_flow_run(
		flow_id,
		payload,
		"Webhook",
		trigger_node_id=node["id"],
		user=identity.run_as_user,
		enqueue=True,
		commit_first=True,
	)
	return {"flow_run_id": flow_run.name, "status": flow_run.status}


#: Webhook endpoints are public, so they are throttled per caller address before anything else runs.
#: Over the limit Frappe answers 429 with a generic message, whatever the flow or secret.
WEBHOOK_RATE_LIMIT = 60
WEBHOOK_RATE_WINDOW_SECONDS = 60


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=WEBHOOK_RATE_LIMIT, seconds=WEBHOOK_RATE_WINDOW_SECONDS)
def flow_webhook(flow_id: str | None = None) -> dict:
	"""
	Webhook trigger endpoint for flows.

	The flow is named by ``flow_id`` (argument, ``?flow_id=`` or the ``X-Huf-Flow-Id`` header) and the
	caller authenticates with that flow's ``trigger.webhook`` secret, sent ONLY as the ``X-Huf-Secret``
	header (constant-time compare, fails closed; ``?secret=`` is not accepted). The HTTP method must
	equal the node's configured ``method``. Only Active flows accept webhooks. An unknown flow, an
	inactive flow and a wrong or missing secret all get the same 403. At most 60 calls a minute per
	caller address, then 429.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_public
	guard_public()
	return _run_flow_webhook(_extract_flow_id(flow_id), _presented_secret())


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=WEBHOOK_RATE_LIMIT, seconds=WEBHOOK_RATE_WINDOW_SECONDS)
def flow_webhook_clean(flow_id: str | None = None) -> dict:
	"""
	Webhook receiver for providers that cannot put the flow id in a query string.

	Same rules as :func:`flow_webhook`: the secret comes from the ``X-Huf-Secret`` header only, and
	the flow must be named (argument, ``?flow_id=`` or the ``X-Huf-Flow-Id`` header). A flow is never
	looked up by its secret.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_public
	guard_public()
	return _run_flow_webhook(_extract_flow_id(flow_id), _presented_secret())


# ---------------------------------------------------------------------------
# Node Schema API (for dynamic UI construction)
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_node_schemas(app: str | None = None) -> dict:
	"""
	Return field definitions for every flow node type, generated from the graph IR schema
	(``huf/ai/graph/graph_ir.schema.json``, the source of truth; see docs/flow/FIELD_CONTRACT.md).

	Returns:
	    dict keyed by node type; each value has label, icon, category, description, has_backend,
	    routing ({next, on_error}: whether the node may carry those pointers), config_schema (list of
	    field descriptors: name, label, type, required, options/min/max/default) and json_schema
	    (the raw config JSON schema).
	"""
	from huf.ai.flow.app_scope.api_guards import guard_app_named
	guard_app_named(app)
	require_permission(frappe.has_permission("Flow Definition", "read"), "Not permitted")
	return build_node_schemas()


from huf.ai.flow.listing.tools import list_flow_tools  # noqa: E402,F401  (whitelisted endpoint; lives in listing/ to keep this file small)

# ---------------------------------------------------------------------------
# Agent Tools (for agents to interact with flows)
# ---------------------------------------------------------------------------


@frappe.whitelist()
def handle_run_flow(flow_id: str, payload: str | dict | None = None, **kwargs) -> dict:
	"""
	Agent tool: Start a flow from within an agent.

	Args:
	    flow_id: Flow ID to run
	    payload: Initial payload (dict or JSON string)

	Returns:
	    dict with flow_run_id, status, message
	"""
	from huf.ai.flow.app_scope.api_guards import guard_huf_flow
	guard_huf_flow(flow_id, "test")
	if not frappe.has_permission("Agent Flow Run", "create"):
		return {"error": "Insufficient permissions to start flows"}

	try:
		if isinstance(payload, str):
			try:
				payload = json.loads(payload)
			except (json.JSONDecodeError, TypeError):
				payload = {}

		from huf.ai.flow.engine import create_flow_run
		from huf.ai.flow.engine import run_flow as engine_run_flow

		flow_run = create_flow_run(flow_id=flow_id, payload=payload or {})
		
		# Execute synchronously so Chat agents can receive the result instead of just a queued message
		engine_run_flow(flow_run.name)
		
		flow_run.reload()

		return {
			"success": True,
			"flow_run_id": flow_run.name,
			"status": flow_run.status,
			"current_node_id": flow_run.current_node_id,
		}
	except Exception as e:
		log_flow_error(frappe.get_traceback(), "Run Flow Tool Error")
		return {"success": False, "error": str(e)}


@frappe.whitelist()
def handle_get_flow_run(flow_run_id: str, **kwargs) -> dict:
	"""
	Agent tool: Get flow run status.

	Args:
	    flow_run_id: Flow Run name

	Returns:
	    dict with status, context summary, waiting state
	"""
	from huf.ai.flow.app_scope.api_guards import guard_run
	guard_run(flow_run_id, "view")
	if not can_access_run(flow_run_id, "read"):
		return {"error": "Insufficient permissions to view flow runs"}

	try:
		_expire_overdue_approvals(flow_run_id)
		doc = frappe.get_doc("Agent Flow Run", flow_run_id)
		ctx = {}
		try:
			ctx = json.loads(doc.context_json) if doc.context_json else {}
		except (json.JSONDecodeError, TypeError):
			pass

		waiting = {}
		try:
			waiting = json.loads(doc.waiting) if doc.waiting else {}
		except (json.JSONDecodeError, TypeError):
			pass

		flow = doc.flow_definition or doc.flow_id
		seen_ctx = data_of_viewer(doc.status, waiting, flow, mask_for_view(ctx))
		return {
			"success": True,
			"status": doc.status,
			"current_node_id": doc.current_node_id,
			# Masked before cutting, so a cut value cannot slip past the masker (G4).
			"context_summary": {k: str(v)[:100] for k, v in seen_ctx.items()},
			"waiting": waiting_for_view(waiting_of_viewer(doc.status, waiting, flow)),
		}
	except Exception as e:
		log_flow_error(frappe.get_traceback(), "Get Flow Run Tool Error")
		return {"success": False, "error": str(e)}


@frappe.whitelist()
def handle_resume_flow_run(flow_run_id: str, input: dict | None = None, **kwargs) -> dict:
	"""
	Agent tool: Resume a waiting flow run.

	Args:
	    flow_run_id: Flow Run name
	    input: Optional input to merge

	Returns:
	    dict with updated status
	"""
	from huf.ai.flow.app_scope.api_guards import guard_run
	guard_run(flow_run_id, "approve")
	if not can_access_run(flow_run_id, "write"):
		return {"error": "Insufficient permissions to resume flow runs"}

	try:
		from huf.ai.flow.engine import resume_flow_run as engine_resume

		engine_resume(flow_run_id, user_input=input)
		doc = frappe.get_doc("Agent Flow Run", flow_run_id)

		return {
			"success": True,
			"status": doc.status,
			"current_node_id": doc.current_node_id,
		}
	except Exception as e:
		log_flow_error(frappe.get_traceback(), "Resume Flow Run Tool Error")
		return {"success": False, "error": str(e)}


@frappe.whitelist()
def handle_approve_flow_run(flow_run_id: str, decision: str = "approved", comment: str | None = None, **kwargs) -> dict:
	"""
	Agent tool: Approve or reject a flow run.

	Args:
	    flow_run_id: Flow Run name
	    decision: "approved" or "rejected"
	    comment: Optional comment

	Returns:
	    dict with updated status
	"""
	from huf.ai.flow.app_scope.api_guards import guard_run
	guard_run(flow_run_id, "approve")
	if not can_access_run(flow_run_id, "read"):
		return {"error": "Insufficient permissions to approve flow runs"}

	try:
		from huf.ai.flow.engine import approve_flow_run as engine_approve
		from huf.ai.flow.engine import verify_approval_permission

		doc = frappe.get_doc("Agent Flow Run", flow_run_id)
		verify_approval_permission(doc)

		engine_approve(flow_run_id, decision=decision, comment=comment)
		doc.reload()

		return {
			"success": True,
			"status": doc.status,
			"current_node_id": doc.current_node_id,
		}
	except Exception as e:
		log_flow_error(frappe.get_traceback(), "Approve Flow Run Tool Error")
		return {"success": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Pending Approvals API (for Approval Inbox)
# ---------------------------------------------------------------------------


# The endpoint answers Administrator normally (verified over HTTP). An earlier 403 report came from an
# expired session (Frappe answers Guest with "not whitelisted"), not from the permission check below.
# ---------------------------------------------------------------------------
@frappe.whitelist()
def get_pending_approvals(limit: int = 50, flow_id: str | None = None) -> list:
	"""
	Get list of flow runs waiting for approval that the current user can approve (used by the Approval Inbox).
	Args:
	    limit: Maximum number of results (default 50)
	Returns:
	    list of pending approval items with flow details
	"""
	from huf.ai.flow.app_scope.api_guards import guard_flow_or_huf

	guard_flow_or_huf(flow_id, "approve")
	if not can_list_runs():
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	_expire_overdue_approvals()

	from huf.ai.flow import engine
	from huf.ai.flow.app_scope.access import flow_access

	user = frappe.session.user
	user_roles = set(frappe.get_roles(user))

	# Get all flow runs waiting for approval
	# User Permissions narrow the list, before the limit (``get_all`` ignores them).
	pending_runs = get_user_permitted_runs(
		"Agent Flow Run",
		filters={"status": "Waiting Approval", **({"flow_id": flow_id} if flow_id else {})},
		fields=[
			"name",
			"flow_id",
			"flow_version",
			"current_node_id",
			"status",
			"waiting",
			"started_at",
			"modified",
		],
		order_by="modified desc",
		limit_page_length=limit,
	)

	flow_names = {
		row.flow_id: row.flow_name
		for row in frappe.get_all(
			"Flow Definition",
			filters={"flow_id": ["in", list({r.flow_id for r in pending_runs})]},
			fields=["flow_id", "flow_name"],
		)
	} if pending_runs else {}

	results = []

	for run in pending_runs:
		try:
			waiting = json.loads(run.waiting) if run.waiting else {}
		except (json.JSONDecodeError, TypeError):
			waiting = {}

		# Same fail-closed rule as deciding: only runs the current user may decide are listed.
		if engine.check_approver(waiting, user, user_roles) is not None:
			continue
		# An app-owned flow's approvals are listed only to those the app lets approve it.
		if not flow_access(user, run.flow_id, "approve") and frappe.db.get_value("Flow Definition", run.flow_id, "owner_app"):
			continue

		approver_type = waiting.get("approver_type")
		flow_name = flow_names.get(run.flow_id)
		card = build_card(flow_name if flow_name and flow_name != run.flow_id else None, waiting)
		results.append({
			"flow_run_id": run.name,
			"flow_id": run.flow_id,
			"flow_name": flow_names.get(run.flow_id) or run.flow_id,
			"flow_version": run.flow_version,
			"current_node_id": run.current_node_id,
			"node_id": waiting.get("node_id") or run.current_node_id,
			# The bell prints title/message as they are: a headline, then one sentence with the key facts.
			"title": card["headline"],
			"headline": card["headline"],
			"message": card["sentence"],
			"instructions": card["sentence"],
			"facts": card["facts"],
			"approval_card": api_card(flow_name, waiting, run.flow_id),
			"approver_type": approver_type,
			"approval_type": approver_type,
			"approver_role": waiting.get("approver_role"),
			"approver_users": waiting.get("approver_users") or [],
			"timeout_next": waiting.get("timeout_next"),
			"timeout_ms": waiting.get("timeout_ms"),
			"timeout_at": waiting.get("timeout_at"),
			"started_at": _utc_iso(run.started_at),
			"waiting_since": _utc_iso(run.modified),
			"view_link": flow_link("approval", run.flow_id, run.name),
		})

	return results


from huf.ai.flow.conversion.api import analyze_flow_conversion, convert_flow_to_procedure  # noqa: E402,F401  (whitelisted endpoints; live in conversion/ to keep this file small)
from huf.ai.flow.debug.api import (  # noqa: E402,F401  (whitelisted endpoints; live in debug/ to keep this file small)
	continue_from_breakpoint,
	get_breakpoints,
	get_debug_snapshot,
	get_debug_steps,
	rewind_run,
	set_breakpoint,
)


# ---------------------------------------------------------------------------
# Approver roles
# ---------------------------------------------------------------------------

# Roles Frappe assigns automatically or reserves for the framework: nobody can be asked to
# "hold" them, so offering them as an approver is a trap (All/Guest match everyone or no one).
_AUTOMATIC_ROLES = frozenset({"All", "Guest", "Administrator"})

# Desk-only utility roles shipped by the Frappe framework. They gate Desk features (reports,
# scripts, dashboards, ...) and say nothing about who may approve a business step.
_DESK_ONLY_SYSTEM_ROLES = frozenset(
	{
		"Desk User",
		"Report Manager",
		"Script Manager",
		"Dashboard Manager",
		"Workspace Manager",
		"Prepared Report User",
		"Translator",
		"Inbox User",
		"Newsletter Manager",
		"Knowledge Base Contributor",
		"Knowledge Base Editor",
		"Blogger",
		"Website Manager",
		"Maintenance Manager",
		"Maintenance User",
	}
)

# Huf's own approver-capable roles, in display order. ``Huf Admin`` is backed by System Manager
# (huf.permissions.HUF_ROLE_FRAPPE_ROLE_MAP), so System Manager is what a person actually holds.
_HUF_APPROVER_ROLES = ("System Manager", "Huf Manager", "Huf User", "Huf Viewer")
_HUF_HIDDEN_ROLES = frozenset({"Huf Admin", "Huf Gateway User"})


@frappe.whitelist()
def get_approver_roles() -> list[dict]:
	"""Roles a Flow author may pick for a Human Approval step.

	Huf roles come first, then every other enabled role (custom and app-defined business roles),
	without the automatic roles (All, Guest, Administrator) and the framework's desk-only roles.
	Returns ``[{name, group}]`` with ``group`` ``"Huf"`` or ``"Other"``.
	"""
	# Read is enough: a read-only viewer opening a flow still needs the names to show the saved role.
	from huf.ai.flow.app_scope.api_guards import app_approve_roles, guard_app_meta, is_app_only
	guard_app_meta()
	if not frappe.has_permission("Flow Definition", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	if is_app_only():  # an app user learns only the roles that approve their app's flows
		return [{"name": name, "group": "Other"} for name in sorted(app_approve_roles("view"))
			if frappe.db.exists("Role", {"name": name, "disabled": 0})]

	rows = frappe.get_all("Role", filters={"disabled": 0}, fields=["name"], order_by="name asc", limit_page_length=0)
	available = {row.name for row in rows}
	hidden = _AUTOMATIC_ROLES | _DESK_ONLY_SYSTEM_ROLES | _HUF_HIDDEN_ROLES

	result = [{"name": name, "group": "Huf"} for name in _HUF_APPROVER_ROLES if name in available]
	huf = {item["name"] for item in result}
	result.extend(
		{"name": row.name, "group": "Other"} for row in rows if row.name not in huf and row.name not in hidden
	)
	return result


# ---------------------------------------------------------------------------
# Node-level comments (T05-PR13)
#
# Stored as Frappe ``Comment`` rows on the Flow Definition, tagged with the custom field
# ``node_id`` (created by the T05-PR13 patch). A comment whose node is no longer in the flow
# is still returned, flagged ``orphaned``, so discussion is not silently lost.
# ---------------------------------------------------------------------------

NODE_COMMENT_FIELD = "node_id"
NODE_COMMENT_MAX_LENGTH = 2000
NODE_COMMENT_LIST_LIMIT = 500


def _live_node_ids(flow_id: str) -> set[str]:
	"""Ids of the nodes in the flow's stored definition; empty when the definition is missing or unreadable."""
	raw = frappe.db.get_value("Flow Definition", flow_id, "definition_json")
	try:
		graph = json.loads(raw) if isinstance(raw, str) else (raw or {})
	except ValueError:
		return set()
	nodes = graph.get("nodes") if isinstance(graph, dict) else None
	return {n["id"] for n in nodes or [] if isinstance(n, dict) and n.get("id")}


def _guard_node_comments(flow_id: str | None, action: str) -> None:
	"""Same gate as the flow itself: the flow must exist and the caller must hold ``action`` on it."""
	from huf.ai.flow.app_scope.api_guards import guard_flow

	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		frappe.throw(_("Flow {0} was not found").format(flow_id), frappe.DoesNotExistError)
	guard_flow(flow_id, action)
	require_flow_read(flow_id)


def _shape_node_comment(row: dict, live_nodes: set[str]) -> dict:
	node_id = row.get(NODE_COMMENT_FIELD)
	return {
		"name": row.get("name"),
		"node_id": node_id,
		"content": row.get("content") or "",
		"owner": row.get("owner"),
		"creation": _utc_iso(row.get("creation")),
		"orphaned": node_id not in live_nodes,
	}


@frappe.whitelist()
def list_node_comments(flow_id: str, node_id: str | None = None) -> list[dict]:
	"""Node comments on a flow, oldest first. Optionally only those on ``node_id``. Needs read access to the flow."""
	_guard_node_comments(flow_id, "view")
	filters = {
		"comment_type": "Comment",
		"reference_doctype": "Flow Definition",
		"reference_name": flow_id,
		NODE_COMMENT_FIELD: node_id if node_id else ["is", "set"],
	}
	rows = frappe.get_all(
		"Comment",
		filters=filters,
		fields=["name", "content", "owner", "creation", NODE_COMMENT_FIELD],
		order_by="creation asc",
		limit=NODE_COMMENT_LIST_LIMIT,
	)
	live = _live_node_ids(flow_id)
	return [_shape_node_comment(row, live) for row in rows]


@frappe.whitelist(methods=["POST"])
def add_node_comment(flow_id: str, node_id: str, content: str) -> dict:
	"""Add a comment to a node of a flow. Needs edit access to the flow, or create permission on Comment."""
	from frappe.utils import escape_html

	_guard_node_comments(flow_id, "edit")
	if not (
		frappe.has_permission("Flow Definition", "write", doc=flow_id)
		or frappe.has_permission("Comment", "create")
	):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if not node_id or node_id not in _live_node_ids(flow_id):
		frappe.throw(_("Node {0} is not in this flow").format(node_id), frappe.ValidationError)
	text = (content or "").strip()
	if not text:
		frappe.throw(_("A comment cannot be empty"), frappe.ValidationError)
	if len(text) > NODE_COMMENT_MAX_LENGTH:
		frappe.throw(_("A comment can be at most {0} characters").format(NODE_COMMENT_MAX_LENGTH), frappe.ValidationError)

	doc = frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Comment",
			"reference_doctype": "Flow Definition",
			"reference_name": flow_id,
			"content": escape_html(text),
			NODE_COMMENT_FIELD: node_id,
		}
	)
	doc.insert(ignore_permissions=True)
	return _shape_node_comment(
		{"name": doc.name, "content": doc.content, "owner": doc.owner, "creation": doc.creation, NODE_COMMENT_FIELD: node_id},
		{node_id},
	)
